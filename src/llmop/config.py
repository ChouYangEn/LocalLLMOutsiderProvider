"""Configuration: one YAML file (default ``config.yaml``).

v0.4 ("single admin" MVP): one admin (the machine owner) manages everything. The file
holds the admin password hash, the LLM backend(s), the single model, the queue, the
ports, the tunnel and the key tiers. API keys and their per-key settings live in the
database (managed from the admin page / ``llmop keys``).

The file is re-read automatically when its mtime changes (see :class:`ConfigHolder`).
Secrets may be written as ``env:NAME`` to read them from an environment variable.

Keys of older versions (``accounts``, ``tiers`` with vip3/.../guest, ``usage``,
``default_quota``, ``local_account``, ``tunnels``) are still accepted so an old
``config.yaml`` keeps loading: they are ignored (a warning lists them in
``Config.warnings``), except that the password of the first admin account becomes
the admin password and ``tunnels.api`` becomes ``tunnel``.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

import yaml

BACKEND_TYPES = ("ollama", "vllm", "lmstudio", "llamacpp", "openai")
DEFAULT_URLS = {
    "ollama": "http://127.0.0.1:11434",
    "vllm": "http://127.0.0.1:8000",
    "lmstudio": "http://127.0.0.1:1234",
    "llamacpp": "http://127.0.0.1:8080",
    "openai": "http://127.0.0.1:8000",
}
NODE_ROLES = ("gateway", "worker", "client")
#: other names accepted in ``roles`` (llmop.terms: the decryptor used to be "worker")
ROLE_ALIASES = {"decryptor": "worker"}
LISTENER_NAMES = ("local", "public")
LEGACY_KEYS = ("accounts", "default_quota", "usage", "local_account", "tunnels")
ADMIN_USER = "admin"
PLACEHOLDER_PREFIX = "REPLACE_ME"


class ConfigError(ValueError):
    """Raised for an invalid configuration file; the message is shown to the operator."""


def resolve_secret(value: str | None) -> str:
    if not value:
        return ""
    value = str(value)
    if value.startswith("env:"):
        return os.environ.get(value[4:], "")
    return value


def model_allowed(model_id: str, patterns: list[str]) -> bool:
    """``*`` matches everything; ``prefix*`` matches by prefix; otherwise exact
    (``:latest`` is ignored on both sides, Ollama style)."""
    norm = model_id.removesuffix(":latest")
    for pat in patterns:
        if pat == "*":
            return True
        if pat.endswith("*") and model_id.startswith(pat[:-1]):
            return True
        if pat.removesuffix(":latest") == norm:
            return True
    return False


@dataclass
class Backend:
    name: str
    type: str
    base_url: str
    api_key: str = ""
    models: list[str] = field(default_factory=lambda: ["*"])
    timeout: float = 600.0  # idle (no progress) timeout in seconds
    connect_timeout: float = 10.0
    max_concurrency: int = 4  # simultaneous requests sent to this backend
    # Ollama only: the context window (tokens), sent as options.num_ctx with every chat
    # request. 0 = leave it to Ollama (OLLAMA_CONTEXT_LENGTH, else its default: 4096 on
    # GPUs under 24 GB), which silently drops the start of longer prompts. The KV cache
    # (VRAM) grows with it, times OLLAMA_NUM_PARALLEL.
    context_size: int = 0
    # Ollama only: how long Ollama keeps the model loaded after a request: "30m", "2h",
    # seconds as a number, -1 = forever, 0 = unload at once. None = Ollama's default (5m).
    keep_alive: str | int | None = None
    # Ollama only: chat through the native /api/chat (context_size / keep_alive only
    # work there). false = Ollama's OpenAI-compatible /v1, as before 0.4.0a5.
    native_chat: bool = True
    # Extra JSON merged into every upstream request body (e.g. {"keep_alive": "30m"}).
    extra_body: dict = field(default_factory=dict)

    @property
    def root_url(self) -> str:
        """Base URL without a trailing ``/`` or ``/v1`` (users often paste ``.../v1``)."""
        url = self.base_url.rstrip("/")
        if url.endswith("/v1"):
            url = url[:-3]
        return url


@dataclass
class ServerSettings:
    host: str = "127.0.0.1"
    port: int = 8780  # legacy (v0.1 single listener); unused
    data_dir: str = "./data"
    public_url: str = ""  # legacy; the tunnel's fixed URL is tunnel.public_url
    session_minutes: int = 720
    # Trust X-Forwarded-For / CF-Connecting-IP only when the TCP peer is one of these.
    trusted_proxies: list[str] = field(default_factory=lambda: ["127.0.0.1", "::1"])
    cookie_secure: str = "auto"  # auto | always | never
    title: str = "Local LLM Outsider Provider"
    sse_keepalive: float = 15.0
    access_log: bool = True
    # Let the public API stream (``stream: true``). Off by default: quick tunnels do
    # not support SSE well; the local /v1 always streams.
    public_stream: bool = False
    # The local /v1 (127.0.0.1 only) accepts requests without an API key; they run as
    # the admin, unlimited. With an API key the key's limits apply, exactly as on the
    # public API. False = the local /v1 also requires a key.
    local_keyless: bool = True


@dataclass
class TunnelSettings:
    enabled: bool = False  # start the tunnel with the node (the admin page can toggle it)
    mode: str = "quick"  # quick | named | off
    cloudflared: str = "cloudflared"
    token: str = ""  # mode=named: the tunnel token (env:NAME recommended)
    extra_args: list[str] = field(default_factory=list)
    public_url: str = ""  # mode=named: this tunnel's own https URL


@dataclass
class TierLimits:
    """One tier's limits (also the shape of a key's custom limits). ``0`` = unlimited.

    Token and request-count limits count over a rolling window of
    ``limits.window_hours`` (default 5 h). Input (prompt) and output (completion)
    tokens are limited separately: agent requests are input-heavy (~100K prompt
    tokens, ~1-2K output), and on a local GPU reading a prompt is far cheaper than
    generating tokens."""

    requests_per_minute: int = 0
    max_concurrent: int = 0  # requests of this key running at once (0 = queue.slots)
    input_tokens_per_window: int = 0
    output_tokens_per_window: int = 0
    requests_per_window: int = 0
    max_output_tokens: int = 0  # cap on max_tokens of one request
    priority: int = 3  # queue order: 1 is served first (1..5)

    @classmethod
    def keys(cls) -> tuple[str, ...]:
        return tuple(f.name for f in fields(cls))

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.keys()}


def default_tiers() -> dict[str, TierLimits]:
    """Defaults sized for AI-agent use (Claude Code / Cline style): one request is
    ~100K input tokens, a busy session sends 30-100 requests per hour. Reasoning in
    docs/ADMIN_API.md ("Limits and cooldown")."""
    return {
        "light": TierLimits(requests_per_minute=10, max_concurrent=1,
                            input_tokens_per_window=2_000_000,
                            output_tokens_per_window=200_000, priority=4),
        "standard": TierLimits(requests_per_minute=30, max_concurrent=2,
                               input_tokens_per_window=8_000_000,
                               output_tokens_per_window=600_000, priority=3),
        "vip": TierLimits(requests_per_minute=60, max_concurrent=4,
                          input_tokens_per_window=30_000_000,
                          output_tokens_per_window=2_000_000, priority=2),
        "unlimited": TierLimits(priority=1),
    }


@dataclass
class LimitSettings:
    window_hours: float = 5.0
    default_tier: str = "standard"
    tiers: dict[str, TierLimits] = field(default_factory=default_tiers)

    @property
    def window_seconds(self) -> int:
        return int(self.window_hours * 3600)


@dataclass
class QueueSettings:
    slots: int = 6  # must match the backend's parallel slots and context
    max_length: int = 30
    max_per_account: int = 4  # waiting requests per key
    max_wait_seconds: dict[str, float] = field(
        default_factory=lambda: {"public": 300.0, "local": 600.0})
    fair_share_every: int = 6


@dataclass
class Listeners:
    """Both bound to 127.0.0.1. ``local``: admin page + local /v1. ``public``: the API
    the tunnel points at (``/<secret>/v1``); it has no admin routes at all."""

    local: int = 8781
    public: int = 8782


@dataclass
class AdminSettings:
    password_hash: str = ""


@dataclass
class Config:
    server: ServerSettings
    backends: list[Backend]
    tunnel: TunnelSettings
    model_aliases: dict[str, str]
    path: Path | None = None
    roles: list[str] = field(default_factory=lambda: ["gateway"])
    model: str = ""  # the single model every request is sent to ("" = not set)
    admin: AdminSettings = field(default_factory=AdminSettings)
    limits: LimitSettings = field(default_factory=LimitSettings)
    queue: QueueSettings = field(default_factory=QueueSettings)
    listeners: Listeners = field(default_factory=Listeners)
    warnings: list[str] = field(default_factory=list)

    @property
    def data_path(self) -> Path:
        p = Path(self.server.data_dir)
        if not p.is_absolute() and self.path is not None:
            p = self.path.parent / p
        return p

    def backend(self, name: str) -> Backend | None:
        return next((b for b in self.backends if b.name == name), None)

    def tier(self, name: str | None) -> TierLimits:
        """The tier ``name`` (unknown / None = the default tier)."""
        tiers = self.limits.tiers
        if name and name in tiers:
            return tiers[name]
        return tiers.get(self.limits.default_tier) or TierLimits()

    def tier_name(self, name: str | None) -> str:
        """``name`` if it is a tier, else the default tier's name."""
        return name if name and name in self.limits.tiers else self.limits.default_tier


def _as_list(value: Any, what: str) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        raise ConfigError(f"{what} must be a list")
    return value


def _mapping(value: Any, what: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{what} must be a mapping")
    return dict(value)


def _check_keys(data: dict, allowed, what: str) -> None:
    unknown = set(data) - set(allowed)
    if unknown:
        raise ConfigError(f"unknown {what} keys: {sorted(map(str, unknown))}")


def _int(value: Any, what: str, minimum: int = 0) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"{what} must be a whole number, got {value!r}")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{what} must be a whole number, got {value!r}") from None
    if number != value and not (isinstance(value, str) and str(number) == value.strip()):
        raise ConfigError(f"{what} must be a whole number, got {value!r}")
    if number < minimum:
        raise ConfigError(f"{what} must be at least {minimum}, got {number}")
    return number


def _float(value: Any, what: str, low: float, high: float | None = None) -> float:
    if isinstance(value, bool):
        raise ConfigError(f"{what} must be a number, got {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{what} must be a number, got {value!r}") from None
    if number != number or number < low or (high is not None and number > high):
        bound = f"between {low} and {high}" if high is not None else f"at least {low}"
        raise ConfigError(f"{what} must be {bound}, got {value!r}")
    return number


# Go duration as Ollama parses it ("30m", "1h30m", "-1s", "90s") or plain seconds.
_DURATION = re.compile(r"-?(\d+(\.\d+)?(ns|us|µs|ms|s|m|h))+")


def _keep_alive(value: Any, what: str) -> str | int | None:
    """Ollama ``keep_alive``: None, whole seconds (-1 = forever) or a duration string."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ConfigError(f"{what} must be a duration like 30m or 2h, or seconds; got {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value) or value < -1:
            raise ConfigError(f"{what} must be whole seconds (-1 = forever), got {value!r}")
        return int(value)
    text = str(value).strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if not _DURATION.fullmatch(text):
        raise ConfigError(f"{what} must be a duration like 30m or 2h, or seconds; got {value!r}")
    return text


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{what} must be true or false, got {value!r}")
    return value


def _choice(value: Any, choices: tuple, what: str) -> str:
    text = str(value).lower() if value is not None else ""
    if text not in choices:
        raise ConfigError(f"{what} must be one of {' | '.join(choices)}, got {value!r}")
    return text


def _parse_roles(value: Any) -> list[str]:
    if value is None:
        return ["gateway"]
    roles = [ROLE_ALIASES.get(str(r).lower(), r) if isinstance(r, str) else r
             for r in _as_list(value, "roles")]
    roles = [_choice(r, NODE_ROLES, "roles") for r in roles]
    if not roles:
        raise ConfigError(f"roles must list at least one of {NODE_ROLES}")
    if len(roles) != len(set(roles)):
        raise ConfigError("roles must not repeat")
    return roles


def parse_tier_limits(data: Any, what: str, base: TierLimits | None = None) -> TierLimits:
    """A tier (or a key's custom limits) from a mapping; missing keys come from
    ``base`` (default: all unlimited). Raises :class:`ConfigError`."""
    d = _mapping(data, what)
    _check_keys(d, TierLimits.keys(), what)
    values: dict[str, Any] = {}
    for key, val in d.items():
        if key == "priority":
            values[key] = _int(val, f"{what}.{key}", 1)
            if values[key] > 5:
                raise ConfigError(f"{what}.priority must be 1-5, got {values[key]}")
        else:
            values[key] = 0 if val is None else _int(val, f"{what}.{key}", 0)
    return replace(base or TierLimits(), **values)


TIER_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


def _parse_limits(value: Any) -> LimitSettings:
    d = _mapping(value, "limits")
    _check_keys(d, ("window_hours", "default_tier", "tiers"), "limits")
    out = LimitSettings()
    if "window_hours" in d:
        out.window_hours = _float(d["window_hours"], "limits.window_hours", 0.1, 24 * 31)
    tiers = default_tiers()
    for name, data in _mapping(d.get("tiers"), "limits.tiers").items():
        name = str(name)
        if not TIER_NAME_RE.fullmatch(name):
            raise ConfigError(f"limits.tiers: invalid tier name {name!r} (a-z, 0-9, _ -)")
        if data is None:  # "name: null" removes a built-in tier
            tiers.pop(name, None)
            continue
        tiers[name] = parse_tier_limits(data, f"limits.tiers.{name}", tiers.get(name))
    if not tiers:
        raise ConfigError("limits.tiers must keep at least one tier")
    out.tiers = tiers
    if "default_tier" in d:
        out.default_tier = str(d["default_tier"])
    if out.default_tier not in tiers:
        raise ConfigError(f"limits.default_tier {out.default_tier!r} is not one of "
                          f"{sorted(tiers)}")
    return out


def _parse_queue(value: Any) -> QueueSettings:
    q = _mapping(value, "queue")
    _check_keys(q, QueueSettings.__dataclass_fields__, "queue")
    out = QueueSettings()
    for key in ("slots", "max_length", "max_per_account", "fair_share_every"):
        if key in q:
            setattr(out, key, _int(q[key], f"queue.{key}", 1))
    if "max_wait_seconds" in q:
        mw = _mapping(q["max_wait_seconds"], "queue.max_wait_seconds")
        _check_keys(mw, ("public", "local"), "queue.max_wait_seconds")
        for key, val in mw.items():
            out.max_wait_seconds[key] = _float(val, f"queue.max_wait_seconds.{key}", 1.0)
    return out


def _parse_listeners(value: Any) -> Listeners:
    raw = _mapping(value, "listeners")
    data = {str(k).replace("-", "_"): v for k, v in raw.items()}
    if "public_api" in data and "public" not in data:  # v0.2 name
        data["public"] = data.pop("public_api")
    data.pop("public_api", None)
    data.pop("public_ui", None)  # v0.2 account website: gone
    _check_keys(data, LISTENER_NAMES, "listeners")
    out = Listeners()
    for key, val in data.items():
        port = _int(val, f"listeners.{key}", 1)
        if port > 65535:
            raise ConfigError(f"listeners.{key} must be a port (1-65535), got {port}")
        setattr(out, key, port)
    if out.local == out.public:
        raise ConfigError(f"listeners.local and listeners.public must differ, got {out.local}")
    return out


def _parse_tunnel(value: Any, what: str) -> TunnelSettings:
    tun_raw = _mapping(value, what)
    _check_keys(tun_raw, TunnelSettings.__dataclass_fields__, what)
    tunnel = TunnelSettings(**tun_raw)
    tunnel.token = resolve_secret(tunnel.token)
    if tunnel.mode not in ("quick", "named", "off"):
        raise ConfigError(f"{what}.mode must be quick | named | off")
    tunnel.enabled = _bool(tunnel.enabled, f"{what}.enabled")
    return tunnel


def _legacy_admin_hash(raw: dict) -> str:
    accounts = raw.get("accounts")
    if not isinstance(accounts, dict):
        return ""
    for acc in accounts.values():
        if isinstance(acc, dict) and acc.get("role") == "admin" and acc.get("password_hash"):
            return str(acc["password_hash"])
    acc = accounts.get(ADMIN_USER)
    return str(acc.get("password_hash") or "") if isinstance(acc, dict) else ""


TOP_LEVEL_KEYS = ("server", "backends", "admin", "tunnel", "model_aliases", "roles", "model",
                  "limits", "queue", "listeners", "tiers", *LEGACY_KEYS)


def parse_config(raw: dict | None, path: Path | None = None) -> Config:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("config root must be a mapping")
    _check_keys(raw, TOP_LEVEL_KEYS, "top-level")
    warnings: list[str] = []

    srv_raw = _mapping(raw.get("server"), "server")
    _check_keys(srv_raw, ServerSettings.__dataclass_fields__, "server")
    server = ServerSettings(**srv_raw)
    try:
        server.port = int(server.port)
        server.session_minutes = int(server.session_minutes)
        server.sse_keepalive = float(server.sse_keepalive)
    except (TypeError, ValueError):
        raise ConfigError("server.port / session_minutes / sse_keepalive must be numbers") from None
    if os.environ.get("LLMOP_DATA_DIR"):
        server.data_dir = os.environ["LLMOP_DATA_DIR"]
    if server.cookie_secure not in ("auto", "always", "never"):
        raise ConfigError("server.cookie_secure must be auto | always | never")
    server.public_stream = _bool(server.public_stream, "server.public_stream")
    server.local_keyless = _bool(server.local_keyless, "server.local_keyless")

    backends: list[Backend] = []
    for i, b in enumerate(_as_list(raw.get("backends"), "backends")):
        if not isinstance(b, dict):
            raise ConfigError(f"backends[{i}] must be a mapping")
        b = dict(b)
        btype = str(b.get("type", "ollama")).lower()
        if btype not in BACKEND_TYPES:
            raise ConfigError(f"backends[{i}].type must be one of {BACKEND_TYPES}")
        b["type"] = btype
        b.setdefault("name", btype)
        b.setdefault("base_url", DEFAULT_URLS[btype])
        b["api_key"] = resolve_secret(b.get("api_key"))
        b["models"] = [str(m) for m in _as_list(b.get("models", ["*"]), "backend models")]
        _check_keys(b, Backend.__dataclass_fields__, f"backends[{i}]")
        b["context_size"] = _int(b.get("context_size", 0), f"backends[{i}].context_size")
        b["keep_alive"] = _keep_alive(b.get("keep_alive"), f"backends[{i}].keep_alive")
        b["native_chat"] = _bool(b.get("native_chat", True), f"backends[{i}].native_chat")
        backends.append(Backend(**b))
    names = [b.name for b in backends]
    if len(names) != len(set(names)):
        raise ConfigError("backend names must be unique")

    # ---- admin (v0.2 configs: the first admin account's password)
    admin_raw = _mapping(raw.get("admin"), "admin")
    _check_keys(admin_raw, AdminSettings.__dataclass_fields__, "admin")
    admin = AdminSettings(password_hash=str(admin_raw.get("password_hash") or "")
                          or _legacy_admin_hash(raw))

    # ---- tunnel (v0.2 configs: tunnels.api)
    tunnel = _parse_tunnel(raw.get("tunnel"), "tunnel")
    tunnels = raw.get("tunnels")
    if isinstance(tunnels, dict) and isinstance(tunnels.get("api"), dict) \
            and (not raw.get("tunnel") or not tunnel.enabled):
        legacy = _parse_tunnel(tunnels["api"], "tunnels.api")
        if legacy.enabled or legacy.mode == "named" or legacy.public_url:
            tunnel = legacy

    # ---- legacy keys of the multi-account era: accepted, ignored
    old = [k for k in LEGACY_KEYS if raw.get(k) not in (None, {}, "", [])]
    if raw.get("tiers") not in (None, {}):
        old.append("tiers")
    if old:
        warnings.append(
            "config.yaml still has settings of the old multi-account version that are no "
            f"longer used: {', '.join(old)}. They are ignored; API keys and their limits "
            "are managed on the admin page now (see config.example.yaml).")

    aliases = {str(k): str(v) for k, v in (raw.get("model_aliases") or {}).items()}
    model = raw.get("model")
    if model is None:
        model = ""
    elif not isinstance(model, str):
        raise ConfigError(f"model must be a model name (text), got {model!r}")

    return Config(
        server=server,
        backends=backends,
        tunnel=tunnel,
        model_aliases=aliases,
        path=path,
        roles=_parse_roles(raw.get("roles")),
        model=model.strip(),
        admin=admin,
        limits=_parse_limits(raw.get("limits")),
        queue=_parse_queue(raw.get("queue")),
        listeners=_parse_listeners(raw.get("listeners")),
        warnings=warnings,
    )


def load_config(path: str | os.PathLike) -> Config:
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"config file not found: {p} (copy config.example.yaml to start)")
    with p.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return parse_config(raw, path=p.resolve())


class ConfigHolder:
    """Holds the current Config and reloads it when the file changes on disk.

    A broken edit keeps the last good config (and remembers the error so the admin
    page can show it) instead of taking the service down.
    """

    def __init__(self, config: Config):
        self._config = config
        self._lock = threading.Lock()
        self._mtime = self._stat()
        self.last_error: str | None = None

    def _stat(self) -> float | None:
        if self._config.path is None:
            return None
        try:
            return self._config.path.stat().st_mtime
        except OSError:
            return None

    def get(self) -> Config:
        if self._config.path is None:
            return self._config
        mtime = self._stat()
        if mtime is not None and mtime != self._mtime:
            with self._lock:
                if mtime != self._mtime:
                    self._mtime = mtime
                    try:
                        self._config = load_config(self._config.path)
                        self.last_error = None
                    except (ConfigError, yaml.YAMLError, OSError, TypeError, ValueError) as exc:
                        self.last_error = str(exc)
        return self._config

    def set(self, config: Config) -> None:
        with self._lock:
            self._config = config
            self._mtime = self._stat()
