"""``llmop`` command line (also ``python -m llmop``).

    llmop init                     create config.yaml and set the admin password
    llmop serve [--tunnel|--no-tunnel] [--open]
                                   run everything: admin page + local API (always),
                                   public API + tunnel (switchable at runtime)
    llmop set-password             change the admin password
    llmop hash-password            print a password hash for config.yaml
    llmop check                    validate config.yaml and test the LLM backends
    llmop keys | create-key | set-key | revoke-key
                                   manage API keys (same as the admin page)
    llmop usage                    usage per key (window, 24 h, 7 days) and cooldowns
    llmop tunnel on|off|status     switch the tunnel of the running node
    llmop tunnel rotate-api        new secret API path (--change-host: new host too)
    llmop tunnel show-api          print the current public API link
    llmop audit exposure|canary    nothing reachable that should not be; no plaintext in data/logs
    llmop gateway run | init       aliases of serve | init
    llmop decryptor init|run|...   the decryptor (old name: llmop worker); llmop serve has one built in

The global ``--config PATH`` (default: ``$LLMOP_CONFIG`` or ``config.yaml``) may be
given before or after the command. ``$LLMOP_DATA_DIR`` overrides
``server.data_dir`` (the Docker image sets it to ``/data``).

Console output is plain ASCII on purpose: Windows consoles may not be UTF-8.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import ipaddress
import logging
import os
import secrets
import shutil
import socket
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

import yaml

from . import __version__, configedit
from .config import (
    BACKEND_TYPES,
    DEFAULT_URLS,
    PLACEHOLDER_PREFIX,
    Config,
    ConfigError,
    load_config,
)
from .security import hash_password
from .tunnel import WINGET_HINT, conflicting_config_files, find_cloudflared

ENV_CONFIG = "LLMOP_CONFIG"
ENV_DATA_DIR = "LLMOP_DATA_DIR"
ENV_ADMIN_PASSWORD = "LLMOP_ADMIN_PASSWORD"
ENV_IN_CONTAINER = "LLMOP_IN_CONTAINER"
MIN_PASSWORD_LEN = 8
DB_NAME = "llmop.sqlite3"
LOG_LEVELS = ("critical", "error", "warning", "info", "debug", "trace")
TUNNEL_REQUEST_KV = "tunnel_request"  # "on" / "off": asks the running node to switch


class CliError(Exception):
    """A problem to show the operator (no traceback). ``code`` is the exit code."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.message = message
        self.code = code


# ---------------------------------------------------------------- output helpers
def _out(text: str = "") -> None:
    print(text, flush=True)


def _err(text: str) -> None:
    print(f"[X] {text}", file=sys.stderr, flush=True)


def _warn(text: str) -> None:
    print(f"[!] {text}", file=sys.stderr, flush=True)


def _safe_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass


def _fmt_ts(ts: float | None) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _fmt_int(n: int | None) -> str:
    return f"{int(n or 0):,}"


def _fmt_limit(n: int) -> str:
    return "unlimited" if not n else f"{n:,}"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    cols = [headers] + rows
    widths = [max(len(str(r[i])) for r in cols) for i in range(len(headers))]
    lines = ["  ".join(str(h).ljust(w) for h, w in zip(headers, widths)).rstrip()]
    lines.append("  ".join("-" * w for w in widths))
    for r in rows:
        lines.append("  ".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip())
    return "\n".join(lines)


# ---------------------------------------------------------------- config helpers
def _config_path(args) -> Path:
    return Path(os.path.expanduser(str(args.config)))


def _load(args) -> Config:
    path = _config_path(args)
    if not path.exists():
        raise CliError(
            f"{path} not found. Create it with:  llmop init\n"
            "    (Windows: double-click scripts\\windows\\Setup.bat)",
            2,
        )
    try:
        cfg = load_config(path)
    except yaml.YAMLError as exc:
        raise CliError(f"{path} is not valid YAML:\n{exc}", 2) from exc
    except (ConfigError, ValueError, TypeError) as exc:  # e.g. tokens_per_day: lots
        raise CliError(f"{path}: {exc}", 2) from exc
    data_dir = os.environ.get(ENV_DATA_DIR, "").strip()
    if data_dir:
        cfg.server.data_dir = data_dir
    return cfg


def preflight(cfg: Config) -> tuple[list[str], list[str]]:
    """Problems that stop ``serve`` (errors) and ones it only mentions (warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    pw = cfg.admin.password_hash
    in_container = os.environ.get(ENV_IN_CONTAINER) == "1"
    how = ("docker compose run --rm --no-deps llmop set-password" if in_container
           else "llmop set-password   (or: llmop init --force)")
    if not pw or pw.startswith(PLACEHOLDER_PREFIX):
        errors.append(f"there is no admin password yet. Set one first:\n    {how}")
    elif not pw.startswith("scrypt$"):
        warnings.append("admin.password_hash does not look like an llmop hash; the admin "
                        f"page cannot be used (run: {how})")
    if not cfg.backends:
        warnings.append("config.yaml has no backends; there is no LLM to talk to")
    warnings.extend(cfg.warnings)
    return errors, warnings


def is_loopback_host(host: str) -> bool:
    h = (host or "").strip().strip("[]")
    if h.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def connect_host(host: str) -> str:
    """Address to *connect* to for a listen address (0.0.0.0 -> 127.0.0.1)."""
    h = (host or "").strip().strip("[]")
    return "127.0.0.1" if h in ("", "0.0.0.0", "::", "*") else h


def local_base_url(host: str, port: int) -> str:
    """URL to reach the server from this machine (the tunnel connects here)."""
    h = connect_host(host)
    if ":" in h:
        h = f"[{h}]"
    return f"http://{h}:{port}"


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _open_store(cfg: Config, *, create: bool = False):
    from .store import Store

    path = cfg.data_path / DB_NAME
    if not create and not path.exists():
        return None
    return Store(path)


# ---------------------------------------------------------------- passwords
def _check_password(pw: str) -> str:
    if len(pw) < MIN_PASSWORD_LEN:
        raise CliError(f"the password must be at least {MIN_PASSWORD_LEN} characters", 2)
    return pw


def ask_new_password(given: str | None, label: str, env_var: str | None = None) -> str:
    """``given`` (from --password) > ``$env_var`` > interactive prompt (typed twice)."""
    if given is None and env_var:
        given = os.environ.get(env_var) or None
    if given is not None:
        return _check_password(given)
    for _ in range(3):
        try:
            pw = getpass.getpass(f"New password for {label} (input is hidden): ")
            if len(pw) < MIN_PASSWORD_LEN:
                _err(f"too short: use at least {MIN_PASSWORD_LEN} characters")
                continue
            again = getpass.getpass("Type it again: ")
        except EOFError as exc:
            raise CliError("no password given (use --password, or run this in a terminal)", 2) from exc
        if pw != again:
            _err("the two passwords are different; try again")
            continue
        return pw
    raise CliError("no password was set", 1)


def generate_password() -> str:
    return secrets.token_urlsafe(12)


def _password_for(args, label: str, env_var: str | None = None) -> tuple[str, bool]:
    if getattr(args, "generate", False):
        return generate_password(), True
    return ask_new_password(getattr(args, "password", None), label, env_var), False


# ---------------------------------------------------------------- lazy hooks (mocked in tests)
def _run_node(cfg: Config, **kwargs) -> int:
    from .node import run_node

    return asyncio.run(run_node(cfg, **kwargs))


def _backend_health(cfg: Config) -> list[dict]:
    """Same call as ``asyncio.run(state.router.health())`` without opening the database."""
    from .backends import BackendRouter
    from .config import ConfigHolder

    async def run() -> list[dict]:
        router = BackendRouter(ConfigHolder(cfg))
        try:
            return await asyncio.wait_for(router.health(), timeout=60)
        finally:
            await router.aclose()

    return asyncio.run(run())


def _example_text() -> str:
    try:
        from importlib import resources

        return (resources.files("llmop") / "examples" / "config.example.yaml").read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError, OSError) as exc:
        repo = Path(__file__).resolve().parents[2] / "config.example.yaml"
        if repo.exists():
            return repo.read_text(encoding="utf-8")
        raise CliError("the example config is missing from this installation", 2) from exc


def _secure_installed() -> bool:
    try:
        import llmop.worker.keystore  # noqa: F401  (needs the secure extra)
    except ImportError:
        return False
    return True


def _setup_decryptor(config_path: Path) -> str | None:
    """The built-in decryptor's keys and config.json (backends follow config.yaml).
    Existing files are kept (an old untouched default follows config.yaml anyway).
    Returns the fingerprint (key_id), or None when it could not be done."""
    from . import paths, terms
    from .worker.config import FOLLOW_GATEWAY, default_config
    from .worker.keystore import init_keys

    try:
        home = paths.home(terms.LEGACY_NAME)
        store, _ = init_keys(home / "keys.json")
        cfg_file = home / "config.json"
        if not cfg_file.exists():
            paths.write_json(cfg_file, default_config(FOLLOW_GATEWAY), secret=True)
        return store.current_key().key_id
    except Exception as exc:  # never fail init for the optional decryptor
        _warn(f"the built-in decryptor was not set up ({type(exc).__name__}: {exc}); later: "
              "llmop decryptor init")
        return None


# ---------------------------------------------------------------- commands
def cmd_init(args) -> int:
    path = _config_path(args)
    if path.exists() and not args.force:
        raise CliError(f"{path} already exists; nothing was changed.\n"
                       "    To start over use:  llmop init --force   (the old file is kept as .bak)\n"
                       "    To change the admin password:  llmop set-password", 1)
    text = _example_text()
    _out(f"Creating {path}")
    password = ask_new_password(args.admin_password, "the admin page", ENV_ADMIN_PASSWORD)
    changes: dict = {("admin", "password_hash"): hash_password(password)}
    if getattr(args, "model", None):
        model = args.model.strip()
        if not model or any(c in model for c in "\r\n"):
            raise CliError("--model must be a model name, e.g. qwen3.5:9b", 2)
        changes[("model",)] = model
    decryptor = not getattr(args, "no_decryptor", False) and _secure_installed()
    if decryptor:
        # encrypted keys work on this computer without another program or a token
        changes[("roles",)] = ["gateway", "decryptor"]
    text, kept = configedit.set_values(text, changes)
    if args.backend_type or args.backend_url:
        btype = (args.backend_type or "ollama").lower()
        text, kept2 = configedit.set_llm_backend(text, btype,
                                                 args.backend_url or DEFAULT_URLS[btype])
        kept = kept and kept2
    configedit._validate_text(text, path)
    if path.exists():
        backup = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup)
        _out(f"    old file saved as {backup}")
    configedit._save_edit(path, text, kept)
    cfg = load_config(path)
    backend = cfg.backends[0] if cfg.backends else None
    _out(f"[OK] created {path}")
    _out("     admin page login: the password you just typed")
    if backend:
        _out(f"     LLM backend: {backend.type} at {backend.base_url}")
    fingerprint = _setup_decryptor(path) if decryptor else None
    if fingerprint:
        _out("     decryptor  : built in (encrypted keys work on this computer; it uses the same")
        _out("                  LLM backend as config.yaml; no extra program, no registration token)")
        _out(f"     fingerprint: {fingerprint}   (give it to users of encrypted keys, also on the admin page)")
    elif not getattr(args, "no_decryptor", False) and not decryptor:
        _out('     decryptor  : off (needs: pip install "localllm-outsider-provider[secure]"); plain keys work')
    _out("")
    _out("Next steps:")
    _out("  1. Make sure your LLM server runs (Ollama: 11434; LM Studio: the port LM Studio shows,")
    _out("     default 1234, may differ - pass it with --backend-url).  Test: llmop check")
    _out("  2. Start everything:   llmop serve --open   (Windows: Start.bat)")
    _out(f"     Admin page: http://127.0.0.1:{cfg.listeners.local}/  - create API keys there,")
    _out("     switch the public tunnel on/off there (or start with: llmop serve --tunnel)")
    return 0


def cmd_hash_password(args) -> int:
    pw = ask_new_password(args.password, "the admin page")
    _out(hash_password(pw))
    print("Paste this into config.yaml as:  admin: { password_hash: \"<the line above>\" }",
          file=sys.stderr, flush=True)
    return 0


def cmd_set_password(args) -> int:
    path = _config_path(args)
    if not path.exists():
        raise CliError(f"{path} not found. Create it first with:  llmop init", 2)
    password, generated = _password_for(args, "the admin page", ENV_ADMIN_PASSWORD)
    cfg = configedit.save_values(path, {("admin", "password_hash"): hash_password(password)})
    _out("[OK] new admin password set")
    if generated:
        _out(f"     password: {password}   (shown only once)")
    data_dir = os.environ.get(ENV_DATA_DIR, "").strip()
    if data_dir:
        cfg.server.data_dir = data_dir
    store = _open_store(cfg)
    if store is not None:
        try:
            n = store.delete_user_sessions("admin")
        finally:
            store.close()
        if n:
            _out(f"     logged out {n} admin session(s)")
    return 0


def cmd_serve(args) -> int:
    """The node: both listeners, the tunnel switch, the decryptor (see llmop.node)."""
    cfg = _load(args)
    errors, warnings = preflight(cfg)
    for w in warnings:
        _warn(w)
    if errors:
        for e in errors:
            _err(e)
        _err("not starting.")
        return 2
    level = args.log_level or "info"
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.DEBUG if level == "trace" else level.upper(),
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.open and "gateway" in cfg.roles:
        timer = threading.Timer(2.0, webbrowser.open,
                                args=(f"http://127.0.0.1:{cfg.listeners.local}/",))
        timer.daemon = True
        timer.start()
    code = _run_node(cfg, tunnels=args.tunnel, worker=getattr(args, "worker", None),
                     log_level=level)
    _out("llmop stopped.")
    return int(code or 0)


def cmd_tunnel(args) -> int:
    action = args.action
    if action == "rotate-api":
        return cmd_rotate_api(args)
    if action == "show-api":
        return cmd_show_api(args)
    cfg = _load(args)
    store = _open_store(cfg, create=True)
    try:
        if action in ("on", "off"):
            store.kv_set("tunnel_enabled", "1" if action == "on" else "0")
            store.kv_set(TUNNEL_REQUEST_KV, action)
            deadline = time.monotonic() + args.wait
            while time.monotonic() < deadline:
                got = store.kv_get(TUNNEL_REQUEST_KV)
                if not got or not got[0]:
                    break
                time.sleep(0.5)
            got = store.kv_get(TUNNEL_REQUEST_KV)
            if got and got[0]:
                store.kv_set(TUNNEL_REQUEST_KV, "")
                _out(f"[OK] tunnel {action} saved; no running node answered, so it applies at "
                     "the next start (llmop serve).")
            else:
                _out(f"[OK] the running node switched the tunnel {action}.")
            return 0
        got = store.kv_get("api_tunnel_url")
        remembered = store.kv_get("tunnel_enabled")
        _out(f"tunnel at start : {'on' if remembered and remembered[0] == '1' else 'off' if remembered and remembered[0] == '0' else ('on' if cfg.tunnel.enabled else 'off') + ' (config.yaml)'}")
        _out(f"tunnel URL      : {got[0] if got and got[0] else '(not running)'}")
        exe = find_cloudflared(cfg.tunnel.cloudflared)
        _out(f"cloudflared     : {exe or 'NOT FOUND - ' + WINGET_HINT}")
    finally:
        store.close()
    return 0


def _api_link_for(cfg: Config):
    from .apilink import ApiLink, api_base_url

    store = _open_store(cfg, create=True)
    if store is None:
        raise CliError(f"cannot open the database in {cfg.data_path}", 2)
    link = ApiLink(store, cfg.data_path, base_url=lambda: api_base_url(cfg, None, store))
    return store, link


def cmd_show_api(args) -> int:
    cfg = _load(args)
    store, link = _api_link_for(cfg)
    try:
        url = link.current_url()
        _out(f"API link : {url}/v1")
        _out(f"Encrypted: {url}/e2e/v1")
        if url.startswith("http://127.0.0.1"):
            _out("(the tunnel is not running: this is the public listener on this computer)")
        _out("Keep it private: anyone with the link can try API keys against it.")
    finally:
        store.close()
    return 0


def cmd_rotate_api(args) -> int:
    """New secret path now (works with or without a running node: the node picks the
    change up within a second). ``--change-host`` also asks the running node to
    replace its tunnel (new host name)."""
    from .apilink import host_change_pending, request_host_change

    cfg = _load(args)
    store, link = _api_link_for(cfg)
    try:
        if args.change_host:
            request_host_change(store)
            _out("asking the running node for a new tunnel ...")
            deadline = time.monotonic() + args.wait
            while host_change_pending(store) and time.monotonic() < deadline:
                time.sleep(0.5)
            if host_change_pending(store):
                store.kv_set("api_tunnel_restart", "")
                _warn("no running node answered (llmop serve); only the secret path changes now. "
                      "A quick tunnel gets a new host name at the next start anyway.")
        result = link.rotate_path(args.reason or "llmop tunnel rotate-api", args.grace,
                                  change_host=bool(args.change_host))
        url = link.current_url()
        _out("[OK] new API link:")
        _out(f"     {url}/v1        (plain)")
        _out(f"     {url}/e2e/v1    (encrypted)")
        if result.get("grace_until"):
            _out(f"     the old link keeps working for {args.grace:g} more seconds")
        else:
            _out("     the old link stopped working. API keys are unchanged.")
        from .apilink import REMOTE_WORKER_REMINDER, worker_ws_url

        _out(f"     remote workers: gateway_url = {worker_ws_url(url)}")
        _out(f"REMINDER: {REMOTE_WORKER_REMINDER}")
    finally:
        store.close()
    return 0


def cmd_check(args) -> int:
    cfg = _load(args)
    problems = 0
    _out(f"[OK] config     {cfg.path}")
    _out(f"     admin page http://127.0.0.1:{cfg.listeners.local}/   (local API: /v1)")
    _out(f"     public API http://127.0.0.1:{cfg.listeners.public}/<secret>/v1   (the tunnel points here)")
    _out(f"     data       {cfg.data_path}")
    errors, warnings = preflight(cfg)
    for e in errors:
        _err(e)
    for w in warnings:
        _warn(w)
    problems += len(errors) + len(warnings)

    _out("")
    _out(f"Tiers (window {cfg.limits.window_hours:g} h, default {cfg.limits.default_tier}):")
    rows = [[name, _fmt_limit(t.input_tokens_per_window), _fmt_limit(t.output_tokens_per_window),
             _fmt_limit(t.requests_per_minute), _fmt_limit(t.max_concurrent), str(t.priority)]
            for name, t in cfg.limits.tiers.items()]
    _out(_table(["tier", "input/window", "output/window", "req/min", "concurrent", "priority"],
                rows))
    store = _open_store(cfg)
    if store is not None:
        try:
            n = len(store.list_api_keys())
        finally:
            store.close()
        _out(f"API keys: {n} (llmop keys)")

    _out("")
    t = cfg.tunnel
    exe = find_cloudflared(t.cloudflared)
    _out(f"Tunnel: enabled at start={t.enabled} mode={t.mode}  cloudflared: {exe or 'NOT FOUND'}")
    if exe is None:
        msg = f"cloudflared is not installed (needed for a public URL): {WINGET_HINT}"
        if t.enabled:
            _warn(msg)
            problems += 1
        else:
            _out(f"     {msg}")
    if t.mode == "named" and not t.token:
        _warn("tunnel.mode is named but tunnel.token is empty")
        problems += 1
    if t.mode != "named":
        for f in conflicting_config_files():
            _warn(f"{f} exists; quick tunnels will not start while it is there")
            problems += 1

    _out("")
    _out("Backends:")
    try:
        health = _backend_health(cfg)
    except Exception as exc:  # the backends package may be missing or broken
        _warn(f"could not test the backends ({type(exc).__name__}: {exc})")
        for b in cfg.backends:
            _out(f"  {b.name:<12} {b.type:<9} {b.base_url}")
        return 1
    for h in health:
        models = h.get("models")
        names = [str(m) for m in models] if isinstance(models, (list, tuple)) else []
        count = h.get("model_count", len(names) if names else models)
        if h.get("reachable"):
            latency = f"  {h['latency_ms']} ms" if isinstance(h.get("latency_ms"), int) else ""
            _out(f"  [OK] {h.get('name')} ({h.get('type')}) {h.get('base_url', '')}  "
                 f"models: {count}{latency}")
            if names:
                more = f" ... (+{int(count) - 5})" if isinstance(count, int) and count > 5 else ""
                _out(f"       {', '.join(names[:5])}{more}")
            if count == 0:
                _warn(f"{h.get('name')} has no models yet (Ollama: ollama pull <model>)")
                problems += 1
        else:
            problems += 1
            _out(f"  [X]  {h.get('name')} ({h.get('type')}) {h.get('base_url', '')}  "
                 f"NOT reachable: {h.get('error') or 'unknown error'}")
    if not health:
        _out("  (none)")
    _out("")
    _out("All good." if not problems else f"{problems} thing(s) need attention (see above).")
    return 0 if not problems else 1


def _key_rows(cfg: Config, store, keys) -> list[list[str]]:
    from .quota import QuotaManager

    quota = QuotaManager(store, lambda: cfg)
    rows = []
    for k in keys:
        st = quota.status(k) if k.revoked_at is None else None
        cd = (st or {}).get("cooldown") or {}
        rows.append([k.id, k.name or "-", k.display, cfg.tier_name(k.tier) +
                     ("*" if k.limits else ""), k.encryption, k.state,
                     f"{cd['reason']} {cd['retry_after']}s" if cd.get("active") else "-",
                     _fmt_ts(k.last_used_at)])
    return rows


def cmd_usage(args) -> int:
    from .quota import QuotaManager

    cfg = _load(args)
    store = _open_store(cfg)
    if store is None:
        _out(f"No usage recorded yet ({cfg.data_path / DB_NAME} does not exist).")
        return 0
    try:
        quota = QuotaManager(store, lambda: cfg)
        now = time.time()
        keys = store.list_api_keys(include_revoked=True)
        names = {k.id: k for k in keys}
        win = store.usage_by_key(None, now - cfg.limits.window_seconds)
        day = store.usage_by_key(None, now - 86400)
        week = store.usage_by_key(None, now - max(1, args.days) * 86400)
        ids = [i for i in dict.fromkeys([*win, *day, *week, *[k.id for k in keys
                                                               if k.revoked_at is None]])]
        rows = []
        for kid in ids:
            k = names.get(kid)
            label = "(local, no key)" if kid is None else (k.name if k else kid) or kid
            w, d, m = win.get(kid) or {}, day.get(kid) or {}, week.get(kid) or {}
            cd = "-"
            if k is not None and k.revoked_at is None:
                st = quota.status(k)
                lim = st["limits"]
                c = st["cooldown"]
                cd = f"{c['reason']} {c['retry_after']}s" if c["active"] else "-"
                win_in = f"{_fmt_int(w.get('input'))} / {_fmt_limit(lim['input_tokens_per_window'])}"
            else:
                win_in = _fmt_int(w.get("input"))
            rows.append([label, win_in, _fmt_int(w.get("output")), _fmt_int(d.get("requests")),
                         _fmt_int(d.get("input")), _fmt_int(m.get("requests")),
                         _fmt_int(m.get("total")), cd])
        _out(f"Usage per key (window = last {cfg.limits.window_hours:g} h):")
        _out(_table(["key", "window input / limit", "window output", "24h req", "24h input",
                     f"{args.days}d req", f"{args.days}d tokens", "cooldown"], rows))
    finally:
        store.close()
    return 0


def cmd_keys(args) -> int:
    cfg = _load(args)
    store = _open_store(cfg)
    if store is None:
        _out("No API keys yet.")
        return 0
    try:
        keys = store.list_api_keys(include_revoked=args.all)
        if not keys:
            _out("No API keys. Create one:  llmop create-key NAME")
            return 0
        _out(_table(["id", "name", "key", "tier", "encryption", "state", "cooldown",
                     "last used"], _key_rows(cfg, store, keys)))
        _out("(* = custom limits)")
    finally:
        store.close()
    return 0


def _key_options(cfg: Config, args) -> dict:
    out: dict = {}
    if getattr(args, "name", None) is not None and args.command == "set-key":
        out["name"] = args.name.strip()[:60]
    if args.note is not None:
        out["note"] = args.note
    if args.tier is not None:
        if args.tier not in cfg.limits.tiers:
            raise CliError(f"--tier must be one of {', '.join(cfg.limits.tiers)}", 2)
        out["tier"] = args.tier
    if args.encryption is not None:
        out["encryption"] = args.encryption
    if args.sig_key is not None:
        out["sig_public_key"] = args.sig_key.strip() or None
    if getattr(args, "models", None) is not None:
        from .config import ConfigError
        from .quota import clean_models

        try:
            out["models"] = clean_models(args.models)
        except ConfigError as exc:
            raise CliError(f"--models: {exc}", 2) from None
    return out


def _models_text(rec) -> str:
    return ", ".join(rec.models) if rec.models else "all"


def cmd_create_key(args) -> int:
    cfg = _load(args)
    store = _open_store(cfg, create=True)
    try:
        opts = _key_options(cfg, args)
        if opts.get("encryption") == "required" and not opts.get("sig_public_key"):
            raise CliError("--encryption required needs --sig-key (the user's signing public "
                           "key from: llmop client prepare)", 2)
        secret, rec = store.create_api_key("admin", args.name, None, **opts)
    finally:
        store.close()
    _out(f"[OK] created {rec.id} ({rec.name}), tier {cfg.tier_name(rec.tier)}, "
         f"models {_models_text(rec)}")
    _out(f"     API key: {secret}")
    _out("     (shown only once - send it to the user privately)")
    return 0


def cmd_set_key(args) -> int:
    cfg = _load(args)
    store = _open_store(cfg)
    if store is None:
        raise CliError("there are no API keys yet", 1)
    try:
        opts = _key_options(cfg, args)
        if args.enable:
            opts["disabled"] = False
        if args.disable:
            opts["disabled"] = True
        if args.default_tier:
            opts["tier"] = None
        if args.reset_usage:
            opts["usage_reset_at"] = time.time()
        rec = store.get_api_key(args.key_id)
        if rec is None or rec.revoked_at is not None:
            raise CliError(f"no active API key with id '{args.key_id}' (see: llmop keys)", 1)
        rec = store.update_api_key(args.key_id, opts) if opts else rec
    finally:
        store.close()
    _out(f"[OK] {rec.id} ({rec.name}): tier {cfg.tier_name(rec.tier)}, {rec.state}, "
         f"encryption {rec.encryption}, models {_models_text(rec)}")
    return 0


def cmd_revoke_key(args) -> int:
    cfg = _load(args)
    store = _open_store(cfg)
    if store is None:
        raise CliError("there are no API keys yet", 1)
    try:
        ok = store.revoke_api_key(args.key_id)
    finally:
        store.close()
    if not ok:
        raise CliError(f"no active API key with id '{args.key_id}' (see: llmop keys)", 1)
    _out(f"[OK] revoked {args.key_id}; it stops working immediately")
    return 0


def _audit_http():
    import httpx

    from .audit import HTTP_TIMEOUT

    # trust_env=False: loopback checks must never be sent through a proxy / VPN client.
    return httpx.Client(timeout=HTTP_TIMEOUT, follow_redirects=False, trust_env=False)


def cmd_audit(args) -> int:
    """``llmop audit exposure|canary`` (see llmop.audit). Exit 0 = no FAIL line."""
    from . import audit

    cfg = _load(args)
    store = _open_store(cfg)
    try:
        with _audit_http() as http:
            if args.action == "canary":
                if store is None:
                    raise CliError(f"no database in {cfg.data_path} yet: start llmop serve first", 2)
                report = audit.canary(cfg, store, http=http, scan=[Path(p) for p in args.scan],
                                      fingerprint=args.fingerprint or "", timeout=args.timeout)
            else:
                report = audit.exposure(cfg, store, http=http, public=args.public,
                                        with_key=args.with_key)
    finally:
        if store is not None:
            store.close()
    _out(report.to_json() if args.json else report.render())
    return 0 if report.ok else 1


# ---------------------------------------------------------------- parser
EPILOG = """\
first time:
  llmop init                     create config.yaml (asks for the admin password)
  llmop check                    is everything configured / is the LLM reachable?
  llmop serve --open             start; the admin page opens (keys, tunnel switch, usage)
"""


def build_parser() -> argparse.ArgumentParser:
    default_config = os.environ.get(ENV_CONFIG) or "config.yaml"
    # --config is accepted before *and* after the command
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", "-c", default=argparse.SUPPRESS, metavar="PATH",
                        help="config file (default: $LLMOP_CONFIG or config.yaml)")

    p = argparse.ArgumentParser(
        prog="llmop",
        description="Share your local LLM (Ollama, LM Studio, vLLM, ...) through an "
                    "OpenAI-compatible API with API keys and per-key limits.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--config", "-c", default=default_config, metavar="PATH",
                   help="config file (default: $LLMOP_CONFIG or config.yaml)")
    p.add_argument("--version", action="version", version=f"llmop {__version__}")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    def add(name: str, func, help_: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, parents=[common], help=help_, description=help_)
        sp.set_defaults(func=func)
        return sp

    sp = add("init", cmd_init, "create config.yaml from the example and set the admin password")
    sp.add_argument("--force", action="store_true", help="overwrite an existing config (keeps a .bak)")
    sp.add_argument("--admin-password", metavar="PW",
                    help=f"admin password (default: ${ENV_ADMIN_PASSWORD}, else ask)")
    sp.add_argument("--backend-type", choices=BACKEND_TYPES, help="type of your LLM server (default ollama)")
    sp.add_argument("--backend-url", metavar="URL", help="URL of your LLM server, e.g. http://127.0.0.1:11434")
    sp.add_argument("--model", metavar="NAME", help="the one model every request uses, e.g. qwen3.5:9b")
    sp.add_argument("--no-decryptor", action="store_true",
                    help="do not set up the built-in decryptor (only plain keys on this computer)")

    sp = add("hash-password", cmd_hash_password, "print a password hash to paste into config.yaml")
    sp.add_argument("--password", metavar="PW", help="the password (default: ask, hidden)")

    sp = add("set-password", cmd_set_password, "change the admin password in config.yaml")
    sp.add_argument("username", nargs="?", help=argparse.SUPPRESS)  # v0.2: "admin"
    sp.add_argument("--password", metavar="PW", help="the password (default: ask, hidden)")
    sp.add_argument("--generate", action="store_true", help="generate a random password and print it")

    sp = add("serve", cmd_serve, "run everything: admin page + local API, public API, tunnel "
             "switch and the built-in decryptor")
    sp.add_argument("--tunnel", action=argparse.BooleanOptionalAction, default=None,
                    help="start with the tunnel on (--tunnel) or off (--no-tunnel); default: "
                         "as the admin page last left it, else tunnel.enabled")
    sp.add_argument("--decryptor", "--worker", dest="worker", action=argparse.BooleanOptionalAction,
                    default=None, help="run the built-in decryptor (encrypted keys) in this "
                    "process (default: roles has decryptor; --worker is the old name)")
    sp.add_argument("--open", action="store_true", help="open the admin page in the browser")
    sp.add_argument("--log-level", choices=LOG_LEVELS, default="info")

    sp = add("tunnel", cmd_tunnel, "switch the tunnel of the running node (on / off), show it "
             "(status), new secret API path (rotate-api), print the API link (show-api)")
    sp.add_argument("action", nargs="?", default="status",
                    choices=("on", "off", "status", "rotate-api", "show-api"))
    sp.add_argument("--change-host", action="store_true",
                    help="rotate-api: also restart the tunnel for a new host name")
    sp.add_argument("--grace", type=float, default=0.0, metavar="SECONDS",
                    help="rotate-api: the old link keeps working this long (default 0)")
    sp.add_argument("--reason", default="", metavar="TEXT", help="rotate-api: noted in the audit log")
    sp.add_argument("--wait", type=float, default=15.0, metavar="SECONDS", help=argparse.SUPPRESS)

    add("check", cmd_check, "validate config.yaml, list accounts, test the LLM backends")

    sp = add("usage", cmd_usage, "usage per key and current cooldowns")
    sp.add_argument("--days", type=int, default=7)

    sp = add("keys", cmd_keys, "list API keys (never shows the secret part)")
    sp.add_argument("--all", action="store_true", help="include revoked keys")

    def key_flags(sp) -> None:
        sp.add_argument("--tier", metavar="NAME", help="tier (see llmop check); default: the "
                        "default tier")
        sp.add_argument("--note", metavar="TEXT")
        sp.add_argument("--encryption", choices=("optional", "required"))
        sp.add_argument("--sig-key", metavar="B64", help="the user's signing public key "
                        "(encrypted mode)")
        sp.add_argument("--models", metavar="A,B", help="comma-separated models this key "
                        "may use; empty (\"\") = all models (the default)")

    sp = add("create-key", cmd_create_key, "create an API key (prints it once)")
    sp.add_argument("name")
    key_flags(sp)

    sp = add("set-key", cmd_set_key, "change an API key's settings")
    sp.add_argument("key_id", metavar="ID")
    sp.add_argument("--name", metavar="TEXT")
    key_flags(sp)
    sp.add_argument("--default-tier", action="store_true", help="use the default tier")
    sp.add_argument("--enable", action="store_true")
    sp.add_argument("--disable", action="store_true")
    sp.add_argument("--reset-usage", action="store_true",
                    help="forget the usage in the current window (ends a cooldown)")

    sp = add("revoke-key", cmd_revoke_key, "revoke an API key by its id (see: llmop keys)")
    sp.add_argument("key_id", metavar="ID")

    sp = add("audit", cmd_audit, "check that nothing is reachable that should not be "
             "(exposure) and that conversations never land in data or logs (canary)")
    sp.add_argument("action", choices=("exposure", "canary"),
                    help="exposure: ports, tunnels, probes without credentials; "
                         "canary: send one encrypted test request and search data/logs for it")
    sp.add_argument("--public", action="store_true",
                    help="exposure: also probe through the tunnel URLs (needs internet)")
    sp.add_argument("--with-key", action="store_true",
                    help="exposure: create a temporary encryption-only key, test it, revoke it")
    sp.add_argument("--scan", action="append", default=[], metavar="PATH",
                    help="canary: also search this log file / folder (repeatable)")
    sp.add_argument("--fingerprint", metavar="KEY_ID",
                    help="canary: decryptor key_id (fingerprint) to encrypt for (default: this "
                         "computer's decryptor)")
    sp.add_argument("--timeout", type=float, default=120.0, metavar="SECONDS",
                    help="canary: how long to wait for the answer (default 120)")
    sp.add_argument("--json", action="store_true", help="print the result as JSON")
    return p


def _exit_code(exc: SystemExit) -> int:
    if exc.code is None:
        return 0
    if isinstance(exc.code, int):
        return exc.code
    print(exc.code, file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    _safe_console()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # --help / --version / usage errors
        return _exit_code(exc)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return 1
    try:
        return int(func(args) or 0)
    except CliError as exc:
        _err(exc.message)
        return exc.code
    except ConfigError as exc:
        _err(f"config problem: {exc}")
        return 2
    except yaml.YAMLError as exc:
        _err(f"the config file is not valid YAML: {exc}")
        return 2
    except KeyboardInterrupt:
        _out("")
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
