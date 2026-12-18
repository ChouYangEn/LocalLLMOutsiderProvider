"""The decryptor (formerly "worker") seen from the node: config alignment, the built-in
decryptor's lifecycle and the warnings people need to see.

* :func:`gateway_backends` maps config.yaml's backends to the decryptor's format
  (``backends: "gateway"`` in its config.json = follow config.yaml). The decryptor's
  loopback-only rule still applies: other backends are skipped with a reason.
* :func:`load_for_node` reads the decryptor's config.json for the built-in decryptor:
  ``"gateway"`` follows config.yaml; the untouched old default (Ollama on 11434) also
  follows config.yaml when config.yaml points somewhere else.
* :class:`DecryptorControl` runs the built-in decryptor inside ``llmop serve`` and
  restarts it when config.yaml, its config.json or its keys change (no restart of
  ``llmop serve`` needed).
* :func:`diagnose` turns the state into warnings with a fix, for the console and the
  admin page.

Nothing here changes the protocol: the built-in decryptor is the same code as
``llmop decryptor run`` and talks to the gateway over the loopback WebSocket.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from . import terms

log = logging.getLogger("llmop.decryptor")

SECURE_HINT = 'pip install "localllm-outsider-provider[secure]"'
NO_DECRYPTOR_GRACE = 30.0  # seconds after start before "no decryptor online" is reported
STATE_LABELS = ("off", "starting", "running", "no_keys", "bad_config", "no_secure", "no_gateway")


# --------------------------------------------------------------------------- config alignment
def _kind(backend_type: str) -> str:
    return "ollama" if backend_type == "ollama" else "openai"


def gateway_backends(cfg: Any) -> tuple[list[dict], list[str]]:
    """config.yaml's backends in the decryptor's format, and the reasons for the ones
    that cannot be used (the decryptor only talks to http:// on a loopback address)."""
    from .worker.config import ConfigError, check_backend_url

    out: list[dict] = []
    skipped: list[str] = []
    for b in getattr(cfg, "backends", None) or []:
        url = b.root_url
        try:
            url = check_backend_url(url)
        except ConfigError:
            skipped.append(f"{b.name} ({url})")
            continue
        entry = {"kind": _kind(b.type), "base_url": url}
        if entry["kind"] == "openai" and b.api_key:
            entry["api_key"] = b.api_key
        if entry["kind"] == "ollama":  # same context / keep_alive as the gateway's requests
            if b.context_size > 0:
                entry["num_ctx"] = int(b.context_size)
            if b.keep_alive is not None:
                entry["keep_alive"] = b.keep_alive
        if not any(e["kind"] == entry["kind"] and e["base_url"] == url for e in out):
            out.append(entry)
    return out, skipped


def _pairs(backends) -> list[tuple[str, str]]:
    out = []
    for b in backends or []:
        kind = b.get("kind") if isinstance(b, dict) else getattr(b, "kind", None)
        url = b.get("base_url") if isinstance(b, dict) else getattr(b, "base_url", None)
        out.append((str(kind), str(url or "").rstrip("/")))
    return out


def same_backends(a, b) -> bool:
    return _pairs(a) == _pairs(b)


def load_for_node(path: Path, cfg: Any):
    """The built-in decryptor's WorkerConfig (backend_source tells where the backends
    came from). Raises ``llmop.worker.config.ConfigError``."""
    from .worker.config import FOLLOW_GATEWAY, is_legacy_default, parse_config, read_raw

    raw = read_raw(path)
    follow, _ = gateway_backends(cfg)
    backends = raw.get("backends")
    if backends != FOLLOW_GATEWAY and is_legacy_default(backends) and follow \
            and not same_backends(backends, follow):
        # The old `llmop worker init` always wrote Ollama on 11434; nobody chose it.
        return parse_config({**raw, "backends": FOLLOW_GATEWAY}, follow, source="gateway_default")
    return parse_config(raw, follow)


def find_config_yaml(given: str | None = None) -> Path | None:
    """config.yaml for a decryptor on this computer: ``given`` > $LLMOP_CONFIG >
    ./config.yaml. None when there is none."""
    import os

    for candidate in (given, os.environ.get("LLMOP_CONFIG"), "config.yaml"):
        if candidate:
            p = Path(os.path.expanduser(candidate))
            if p.is_file():
                return p
            if candidate == given:
                return None
    return None


def follow_from_file(path: Path | None) -> list[dict] | None:
    """Mapped backends of the config.yaml at ``path`` (None when it cannot be read)."""
    if path is None:
        return None
    try:
        from .config import load_config

        follow, _ = gateway_backends(load_config(path))
    except Exception:  # missing server extra, broken file: nothing to follow
        return None
    return follow


def set_follow_gateway(path: Path) -> dict:
    """Rewrite the decryptor's config.json so its backends follow config.yaml. Other
    fields are kept. Returns the new raw config."""
    from . import paths
    from .worker.config import FOLLOW_GATEWAY, default_config, read_raw

    raw = read_raw(path) if path.exists() else default_config()
    raw["backends"] = FOLLOW_GATEWAY
    paths.write_json(path, raw, secret=True)
    return raw


def describe_backends(backends) -> str:
    return ", ".join(f"{kind} {url}" for kind, url in _pairs(backends)) or "(none)"


# --------------------------------------------------------------------------- diagnosis
def _same_model(a: str, b: str) -> bool:
    return a == b or a.removesuffix(":latest") == b.removesuffix(":latest")


def diagnose(*, secure: bool, built_in: dict, online: list[dict], cfg: Any,
             encrypted_keys: int, started_at: float | None = None,
             now: float | None = None) -> list[dict]:
    """Problems of the encrypted route, worst first. Each: ``level`` (crit / warn),
    ``code``, ``title`` and ``detail`` (Chinese, admin page), ``console`` (English, one
    line), ``action`` (an admin-page button: enable / follow_gateway / restart, or None)."""
    now = time.time() if now is None else now
    out: list[dict] = []
    name, zh = terms.DECRYPTOR, terms.DECRYPTOR_ZH
    follow, skipped = gateway_backends(cfg)
    state = built_in.get("state", "off")

    def add(level, code, title, detail, console, action=None):
        out.append({"level": level, "code": code, "title": title, "detail": detail,
                    "console": console, "action": action})

    if not secure:
        if encrypted_keys or built_in.get("enabled"):
            add("crit", "no_secure", "這台伺服器沒有裝加密套件",
                f"「必須加密」的 key 都連不上。安裝：{SECURE_HINT}（免安裝版已內含）。",
                f"the encrypted route needs the secure extra: {SECURE_HINT}")
        return out

    if built_in.get("enabled") and state in ("no_keys", "bad_config", "no_gateway"):
        add("crit", "built_in_" + state, f"內建的{zh}沒有啟動",
            built_in.get("problem") or "", f"the built-in {name} did not start: "
            f"{built_in.get('console') or built_in.get('problem') or state}",
            "enable" if state in ("no_keys", "bad_config") else None)

    if not online:
        waited = started_at is None or now - started_at >= NO_DECRYPTOR_GRACE
        if encrypted_keys and waited and state not in ("no_keys", "bad_config", "no_gateway"):
            if built_in.get("enabled"):
                detail = (f"內建的{zh}已經開啟，但還沒連上。剛啟動請等幾秒；一直這樣請看啟動視窗的訊息，"
                          "或按「重新啟動解密端」。")
                action = "restart"
            else:
                detail = (f"有 {encrypted_keys} 把「必須加密」的 key，但沒有任何{zh}上線，這些 key 現在都連不上"
                          f"（用戶端會看到 fingerprint_mismatch 或 model_unavailable）。同一台電腦：按「開啟內建的{zh}」。"
                          f"模型在別台電腦：在那台執行 llmop {terms.DECRYPTOR_COMMAND} run。")
                action = "enable"
            add("crit", "no_decryptor", f"加密 key 現在連不上：沒有{zh}上線", detail,
                f"{encrypted_keys} encryption-only key(s) but no {name} is online; they cannot be "
                "used until one connects", action)
        return out

    configured = (getattr(cfg, "model", "") or "").strip()
    for d in online:
        models = d.get("models") or []
        label = "內建的" + zh if d.get("built_in") else f"{zh}「{d.get('name')}」"
        if not models:
            if d.get("built_in"):
                asked = describe_backends(built_in.get("backends"))
                differs = built_in.get("backend_source") == "own" and follow \
                    and not same_backends(built_in.get("backends"), follow)
                detail = (f"它去問 {asked}，沒有拿到任何模型，所以加密路線一個模型都沒有（用戶端 add 會 "
                          "fingerprint_mismatch）。")
                if differs:
                    detail += f"閘道用的是 {describe_backends(follow)}：按「改成沿用閘道的後端」。"
                    action = "follow_gateway"
                else:
                    detail += "請確認模型軟體開著、模型已載入；它每 60 秒會自動再問一次。"
                    action = None
            else:
                detail = (f"這台{zh}在它自己的電腦上沒有找到任何模型。請到那台電腦確認模型軟體開著，"
                          f"以及它的 config.json 的 backends 指到正確的埠號。")
                action = None
            add("crit", "zero_models", f"{label}上線了，但公布 0 個模型", detail,
                f"{name} '{d.get('name')}' is online but announces 0 models: encrypted requests "
                "will fail (fingerprint_mismatch). Check its backends.", action)
        elif configured and not any(_same_model(m, configured) for m in models):
            add("warn", "model_missing", f"{label}沒有 config.yaml 指定的模型",
                f"config.yaml 的 model 是「{configured}」，{label}公布的是：{', '.join(models[:5])}。"
                "加密路線只列 model 指定的那一個，所以用戶端會看到 0 個模型。把模型名稱改成一致。",
                f"config.yaml model '{configured}' is not among the models of {name} "
                f"'{d.get('name')}'; the encrypted route lists none", None)

    if built_in.get("enabled") and built_in.get("backend_source") == "own" and follow \
            and not same_backends(built_in.get("backends"), follow) \
            and not any(p["code"] == "zero_models" for p in out):
        add("warn", "backend_differs", f"內建的{zh}和閘道接的是不同的模型軟體",
            f"閘道：{describe_backends(follow)}；{zh}：{describe_backends(built_in.get('backends'))}。"
            "通常應該一樣（同一台電腦）。按「改成沿用閘道的後端」，或確定這是刻意的就不用管。",
            f"the built-in {name} uses {describe_backends(built_in.get('backends'))} but "
            f"config.yaml uses {describe_backends(follow)}", "follow_gateway")
    if built_in.get("backend_source") in ("gateway", "gateway_default") and skipped:
        add("warn", "backend_skipped", f"有閘道後端{zh}不能沿用",
            f"{', '.join(skipped)} 不在這台電腦的迴圈位址（http://127.0.0.1…），{zh}依安全規則不連它。",
            f"the {name} does not follow non-loopback backend(s): {', '.join(skipped)}")
    return out


# --------------------------------------------------------------------------- built-in decryptor
class DecryptorControl:
    """The decryptor inside ``llmop serve`` (when ``roles`` has it, or ``--decryptor``).

    :meth:`sync` (called at start and every second by the node) starts, stops or restarts
    it when config.yaml (roles, backends), its config.json or its keys changed.
    :meth:`status` is what the admin page shows. ``forced``: True / False from the
    command line (``--decryptor`` / ``--no-decryptor``), None = follow ``roles``."""

    def __init__(self, state: Any, *, local_port: Callable[[], int], gateway: bool = True,
                 forced: bool | None = None, out: Callable[[str], None] | None = None) -> None:
        self.state = state
        self.local_port = local_port
        self.gateway = gateway
        self.forced = forced
        self.out = out or (lambda _t: None)
        self.task: asyncio.Task | None = None
        self.started_at: float | None = None
        self._seen: tuple | None = None
        self._running_key: tuple | None = None
        self._started_once = False
        self._restart = False
        self._said: set[str] = set()
        self._key_said: str | None = None
        self.info: dict = {"enabled": False, "state": "off", "problem": None, "console": None,
                           "backend_source": None, "backends": [], "config_path": None,
                           "key_id": None, "public_key": None, "worker_id": None,
                           "started_at": None, "restarts": 0}

    # ------------------------------------------------------------ helpers
    def home(self) -> Path:
        from . import paths

        return paths.home(terms.LEGACY_NAME)  # the folder keeps its old name

    def wanted(self, cfg: Any) -> bool:
        if self.forced is not None:
            return self.forced
        return terms.ROLE in (getattr(cfg, "roles", None) or [])

    @staticmethod
    def _mtime(path: Path) -> float | None:
        try:
            return path.stat().st_mtime
        except OSError:
            return None

    def request_restart(self) -> None:
        self._restart = True

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    def _say_once(self, key: str, text: str) -> None:
        if key not in self._said:
            self._said.add(key)
            self.out(text)

    # ------------------------------------------------------------ lifecycle
    def sync(self, *, force: bool = False) -> None:
        """Bring the built-in decryptor in line with the config (cheap when nothing
        changed: one stat per file and an identity check of the config object)."""
        cfg = self.state.config
        try:
            home = self.home()
        except OSError as exc:
            self._set_problem("bad_config", f"無法建立 {terms.DECRYPTOR_ZH}資料夾：{exc}",
                              f"cannot create the {terms.DECRYPTOR} folder ({exc})")
            return
        seen = (id(cfg), self._mtime(home / "config.json"), self._mtime(home / "keys.json"),
                self.wanted(cfg))
        if not force and not self._restart and seen == self._seen \
                and (self.running or self.info["state"] != "running"):
            return
        restart, self._restart = self._restart, False
        self._seen = seen
        self.info["config_path"] = str(home / "config.json")
        if not self.wanted(cfg):
            if self.running:
                self._stop_task()
                self.out(f"  {terms.DECRYPTOR.capitalize()} : built-in {terms.DECRYPTOR} stopped "
                         "(roles no longer has it)")
            self.info.update(enabled=False, state="off", problem=None, console=None)
            return
        self.info["enabled"] = True
        built = self._build(cfg, home)
        if built is None:
            self._stop_task()
            return
        wcfg, keys, key = built
        if self.running and key == self._running_key and not restart:
            return
        again = self._started_once
        self._stop_task()
        reg_token = None
        from .worker.keystore import load_state

        if load_state(home / "state.json") is None:
            # first start on this computer: register ourselves (no token for people to copy)
            _, reg_token = self.state.store.create_worker(terms.BUILT_IN_NAME)
        self._start(wcfg, keys, home, reg_token)
        self._running_key = key
        self._started_once = True
        if again:
            self.info["restarts"] += 1
            self.out(f"  {terms.DECRYPTOR.capitalize()} : built-in {terms.DECRYPTOR} reloaded "
                     f"({describe_backends(wcfg.backends)})")

    def _set_problem(self, state: str, problem: str, console: str) -> None:
        self.info.update(state=state, problem=problem, console=console)
        self._say_once(f"{state}:{console}", f"WARNING: the built-in {terms.DECRYPTOR} is not "
                       f"running: {console}")

    def _build(self, cfg: Any, home: Path):
        zh, cmd = terms.DECRYPTOR_ZH, terms.DECRYPTOR_COMMAND
        try:
            from .worker.config import ConfigError
            from .worker.keystore import KeyStoreError, load_keys, load_state
            from .worker.link import serve  # noqa: F401  (checks the secure extra)
        except ImportError:
            self._set_problem("no_secure", f"沒有安裝加密套件：{SECURE_HINT}",
                              f"the secure extra is missing: {SECURE_HINT}")
            return None
        if not self.gateway:
            self._set_problem("no_gateway", f"roles 有{zh}但沒有 gateway；連到別台閘道請用 llmop {cmd} run",
                              f"roles has the {terms.DECRYPTOR} without 'gateway'; against a remote "
                              f"gateway run:  llmop {cmd} run")
            return None
        keys = None
        try:
            keys = load_keys(home / "keys.json")
        except (KeyStoreError, OSError, ValueError) as exc:
            self._set_problem("bad_config", f"金鑰檔讀不出來：{exc}",
                              f"its keys file cannot be read ({type(exc).__name__})")
            return None
        if keys is None:
            self._set_problem("no_keys", f"還沒有{zh}金鑰。按「開啟內建的{zh}」，或執行一次 llmop {cmd} init。",
                              f"no keys yet; run once:  llmop {cmd} init")
            return None
        try:
            wcfg = load_for_node(home / "config.json", cfg)
        except ConfigError as exc:
            self._set_problem("bad_config", f"設定檔有問題：{exc}",
                              f"its config.json has a problem; run:  llmop {cmd} init --follow-gateway")
            return None
        wcfg = replace(wcfg, gateway_url=f"ws://127.0.0.1:{self.local_port()}/worker/ws")
        state = load_state(home / "state.json")
        current = keys.current_key()
        self.info.update(state="starting", problem=None, console=None,
                         backend_source=wcfg.backend_source,
                         backends=[{"kind": b.kind, "base_url": b.base_url} for b in wcfg.backends],
                         key_id=current.key_id, public_key=current.public_key,
                         worker_id=state.worker_id if state is not None else None)
        if wcfg.backend_source == "gateway_default":
            self._say_once("gateway_default", f"  {terms.DECRYPTOR.capitalize()} : its config.json "
                           "still has the old default (Ollama on 11434); following config.yaml's "
                           f"backend instead ({describe_backends(wcfg.backends)})")
        if self._key_said != current.key_id:
            self._key_said = current.key_id
            self.out(f"  Fingerprint: {current.key_id}   ({terms.DECRYPTOR} key; users of "
                     "encrypted keys pin it)")
        key = (tuple(_pairs(wcfg.backends)), tuple(b.api_key for b in wcfg.backends),
               tuple((b.num_ctx, b.keep_alive) for b in wcfg.backends),
               tuple(k.key_id for k in keys.ordered()), wcfg.max_concurrency,
               tuple(sorted(wcfg.expose_models)), wcfg.request_timeout,
               tuple(sorted(wcfg.pinned_clients)))
        return wcfg, keys, key

    def _start(self, wcfg: Any, keys: Any, home: Path, reg_token: str | None) -> None:
        from .worker.link import LinkStopped, serve

        async def run() -> None:
            try:
                await serve(wcfg, keys, home, reg_token)
            except LinkStopped as exc:
                log.warning("decryptor stopped: %s", exc)
                self.info.update(state="bad_config", problem=str(exc), console=str(exc))
                self.out(f"WARNING: the built-in {terms.DECRYPTOR} stopped: {exc}")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # never restart in a tight loop: wait for a change
                log.exception("decryptor crashed")
                self.info.update(state="bad_config", problem=type(exc).__name__,
                                 console=type(exc).__name__)
                self.out(f"WARNING: the built-in {terms.DECRYPTOR} stopped ({type(exc).__name__}); "
                         "it starts again when its config or config.yaml changes, or from the "
                         "admin page")

        self.task = asyncio.get_running_loop().create_task(run(), name="llmop-decryptor")
        self.started_at = time.time()
        self.info.update(state="running", started_at=self.started_at)

    def _stop_task(self) -> None:
        task, self.task = self.task, None
        self._running_key = None
        if task is not None and not task.done():
            task.cancel()

    async def stop(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001 - cancelled / stopped
                pass

    async def restart(self) -> dict:
        """Restart now (admin page button); returns :meth:`status`."""
        self.request_restart()
        self.sync(force=True)
        return self.status()

    # ------------------------------------------------------------ reading
    def worker_id(self) -> str | None:
        wid = self.info.get("worker_id")
        if wid:
            return wid
        try:
            from .worker.keystore import load_state

            st = load_state(self.home() / "state.json")
        except Exception:
            return None
        if st is not None:
            self.info["worker_id"] = st.worker_id
            return st.worker_id
        return None

    def status(self) -> dict:
        return dict(self.info, running=self.running)


def online_decryptors(state: Any, built_in_id: str | None = None) -> list[dict]:
    """The decryptors connected to this gateway right now."""
    hub = getattr(state, "hub", None)
    out = []
    for conn in list(getattr(hub, "workers", {}).values()) if hub is not None else []:
        out.append({"worker_id": conn.worker_id, "name": conn.name, "models": list(conn.models),
                    "key_ids": list(conn.keys), "local": conn.gate_hash is None,
                    "built_in": built_in_id is not None and conn.worker_id == built_in_id})
    return out


def encrypted_key_count(store: Any) -> int:
    try:
        return sum(1 for k in store.list_api_keys() if getattr(k, "encryption", "") == "required"
                   and getattr(k, "revoked_at", None) is None)
    except Exception:
        return 0


def secure_available(state: Any) -> bool:
    return getattr(state, "secure_router", None) is not None


def summary(state: Any) -> dict:
    """``/admin/api/status`` → ``decryptor``: the built-in decryptor, the connected ones
    and the problems (see :func:`diagnose`)."""
    ctl = getattr(state, "decryptor", None)
    built_in_id = ctl.worker_id() if ctl is not None else None
    built_in = ctl.status() if ctl is not None else {"enabled": False, "state": "off"}
    online = online_decryptors(state, built_in_id)
    cfg = state.config
    if ctl is None:
        built_in["enabled"] = terms.ROLE in (getattr(cfg, "roles", None) or [])
    keys = encrypted_key_count(state.store)
    problems = diagnose(secure=secure_available(state), built_in=built_in, online=online, cfg=cfg,
                        encrypted_keys=keys, started_at=getattr(state, "started_at", None))
    follow, skipped = gateway_backends(cfg)
    return {"name": terms.DECRYPTOR, "name_zh": terms.DECRYPTOR_ZH,
            "available": secure_available(state), "built_in": built_in, "online": online,
            "encrypted_keys": keys, "gateway_backends": follow, "problems": problems}


def dump(obj: Any) -> str:  # pragma: no cover - debugging helper
    return json.dumps(obj, ensure_ascii=False, indent=2)
