"""The admin JSON API (``/admin/api/*``) and the admin page (``/``), v0.4.

Mounted ONLY on the local listener (127.0.0.1, every request must pass
:func:`llmop.netguard.is_local`); no tunnel ever points at it. On top of that:
password login (scrypt hash in config.yaml), an HttpOnly ``SameSite=Strict`` session
cookie, and an ``X-CSRF-Token`` header on every write. Every request and response is
JSON; errors are ``{"error": {"code", "message", "field"?}}``.

The complete contract is docs/ADMIN_API.md - keep the two in step.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from fastapi.routing import APIRoute
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from .. import __version__, auth, security
from ..config import ADMIN_USER, BACKEND_TYPES, PLACEHOLDER_PREFIX, ConfigError, TierLimits
from ..quota import LOCAL_SUBJECT, clean_models, custom_limits
from ..store import ENCRYPTION_MODES, ApiKey
from .throttle import LoginThrottle

if TYPE_CHECKING:
    from ..app import AppState

log = logging.getLogger("llmop.admin")

STATIC_DIR = Path(__file__).parent / "static"
STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".html": "text/html; charset=utf-8",
}
PREFIX = "/admin/api"
MAX_JSON = 256 * 1024
CSRF_HEADER = "x-csrf-token"
DAY = 86400
# Sent with the admin page and its static files (clickjacking, inline script, referrer).
PAGE_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; "
                                "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                                "form-action 'self'"),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class AdminError(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None,
                 headers: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field
        self.headers = headers

    def response(self) -> JSONResponse:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field:
            err["field"] = self.field
        return JSONResponse({"error": err}, status_code=self.status, headers=self.headers)


def bad(message: str, field: str | None = None, code: str = "invalid_field") -> AdminError:
    return AdminError(400, code, message, field)


class AdminRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except AdminError as exc:
                return exc.response()
            except Exception:
                log.exception("admin API error in %s %s", request.method, request.url.path)
                return AdminError(500, "internal_error", "Internal server error.").response()

        return route_handler


# --------------------------------------------------------------------------- helpers
def _sig_key_id(sig_public_key: str | None) -> str | None:
    """The client's sig_key_id (what ``llmop client prepare`` prints) for a key."""
    if not sig_public_key:
        return None
    try:
        from llmop import crypto
        from llmop.protocol import b64u_decode
        return crypto.signing_key_id(b64u_decode(sig_public_key))
    except Exception:
        return None


async def read_json(request: Request) -> dict:
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise AdminError(415, "unsupported_media_type", "Send the body as application/json.")
    raw = await request.body()
    if len(raw) > MAX_JSON:
        raise AdminError(413, "request_too_large", "The request body is too large.")
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise bad("The body is not valid JSON.", code="invalid_json") from None
    if not isinstance(data, dict):
        raise bad("The body must be a JSON object.", code="invalid_json")
    return data


def _str(data: dict, name: str, max_len: int, *, allow_empty: bool = True) -> str:
    val = data.get(name)
    if not isinstance(val, str):
        raise bad(f"'{name}' must be a string.", name)
    val = val.strip()
    if not allow_empty and not val:
        raise bad(f"'{name}' must not be empty.", name)
    if len(val) > max_len:
        raise bad(f"'{name}' is longer than {max_len} characters.", name)
    return val


def _bool(data: dict, name: str) -> bool:
    val = data.get(name)
    if not isinstance(val, bool):
        raise bad(f"'{name}' must be true or false.", name)
    return val


def _num(data: dict, name: str, *, minimum: float = 0, maximum: float | None = None,
         integer: bool = True) -> float:
    val = data.get(name)
    if isinstance(val, bool) or not isinstance(val, (int, float)) or (
            integer and isinstance(val, float) and not val.is_integer()):
        raise bad(f"'{name}' must be a{'n integer' if integer else ' number'}.", name)
    if val < minimum or (maximum is not None and val > maximum):
        raise bad(f"'{name}' must be between {minimum} and {maximum}." if maximum is not None
                  else f"'{name}' must be at least {minimum}.", name)
    return int(val) if integer else float(val)


def _check_unknown(data: dict, allowed: set[str], where: str = "") -> None:
    extra = sorted(set(data) - allowed)
    if extra:
        raise bad(f"Unknown field(s){' in ' + where if where else ''}: {', '.join(extra)}.",
                  extra[0], code="unknown_field")


def _sig_key(value: Any) -> str | None:
    """Validate a client signing public key (base64url raw Ed25519, 32 bytes)."""
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise bad("'sig_public_key' must be a string.", "sig_public_key")
    from ..protocol import ProtocolError, b64u_decode

    try:
        raw = b64u_decode(value.strip())
    except (ProtocolError, ValueError):
        raw = b""
    if len(raw) != 32:
        text = value.strip()
        what = ("that is a registration token (llmop_reg_...), " if text.startswith("llmop_reg_")
                else "that is an API key, " if text.startswith(("sk-llop-", "llmop_sk_"))
                else "that looks like a decryptor fingerprint (22 characters), " if len(text) == 22
                else "")
        raise bad(f"'sig_public_key' must be a base64url Ed25519 public key (32 bytes); {what}"
                  "the user gets it from: llmop client prepare", "sig_public_key")
    return value.strip()


def _expires(data: dict) -> float | None:
    val = data.get("expires_at")
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
        raise bad("'expires_at' must be a Unix timestamp (seconds) or null.", "expires_at")
    return float(val)


# --------------------------------------------------------------------------- router
def build_admin_router(state: AppState) -> APIRouter:
    router = APIRouter(route_class=AdminRoute)
    throttle = LoginThrottle(max_failures=10, window=15 * 60)

    # ------------------------------------------------------------ auth helpers
    def session(request: Request):
        got = auth.admin_session(request, state.store)
        if got is None:
            raise AdminError(401, "not_logged_in", "Log in first.")
        return got

    def require(request: Request) -> None:
        """Logged in; writes also need the session's CSRF token in X-CSRF-Token."""
        _, sess = session(request)
        if request.method not in ("GET", "HEAD"):
            sent = request.headers.get(CSRF_HEADER, "")
            if not sent or not hmac.compare_digest(sent, sess.csrf):
                raise AdminError(403, "csrf_failed",
                                 "Missing or wrong X-CSRF-Token header (GET /admin/api/session).")

    def cookie_secure(request: Request) -> bool:
        mode = state.config.server.cookie_secure
        return mode == "always" or (mode == "auto" and auth.is_https(request))

    def password_set() -> bool:
        h = state.config.admin.password_hash
        return bool(h) and not h.startswith(PLACEHOLDER_PREFIX)

    # ------------------------------------------------------------ data shapes
    def totals_for(key_ids: list[str] | None, now: float) -> dict[str, dict]:
        """{"window"|"24h"|"7d"|"all": {key_id: usage}}"""
        cfg = state.config
        spans = {"window": now - cfg.limits.window_seconds, "24h": now - DAY,
                 "7d": now - 7 * DAY, "all": 0.0}
        return {name: state.store.usage_by_key(key_ids, since) for name, since in spans.items()}

    def empty_usage() -> dict:
        return {"requests": 0, "input": 0, "output": 0, "total": 0, "errors": 0}

    def key_json(key: ApiKey, totals: dict | None = None) -> dict:
        cfg = state.config
        if totals is None:
            totals = totals_for([key.id], time.time())
        return {
            "id": key.id,
            "name": key.name,
            "note": key.note,
            "display": key.display,
            "state": key.state,
            "enabled": not key.disabled,
            "tier": key.tier if key.tier in cfg.limits.tiers else None,
            "effective_tier": cfg.tier_name(key.tier),
            "custom_limits": key.limits,
            "models": list(key.models or []),
            "limits": state.quota.limits(key).as_dict(),
            "encryption": key.encryption,
            "sig_public_key": key.sig_public_key,
            "sig_key_id": _sig_key_id(key.sig_public_key),
            "created_at": key.created_at,
            "last_used_at": key.last_used_at,
            "expires_at": key.expires_at,
            "revoked_at": key.revoked_at,
            "usage_reset_at": key.usage_reset_at,
            "quota": state.quota.status(key) if key.revoked_at is None else None,
            "usage": {span: rows.get(key.id) or empty_usage() for span, rows in totals.items()},
        }

    def get_key(key_id: str) -> ApiKey:
        key = state.store.get_api_key(key_id)
        if key is None:
            raise AdminError(404, "not_found", f"No API key with id {key_id!r}.")
        return key

    def key_changes(data: dict, *, creating: bool) -> dict:
        allowed = {"name", "note", "tier", "custom_limits", "encryption", "sig_public_key",
                   "enabled", "expires_at", "models"}
        _check_unknown(data, allowed)
        cfg = state.config
        out: dict[str, Any] = {}
        if "name" in data:
            out["name"] = _str(data, "name", 60, allow_empty=not creating)
        elif creating:
            raise bad("'name' is required.", "name")
        if "note" in data:
            out["note"] = _str(data, "note", 500)
        if "tier" in data:
            tier = data["tier"]
            if tier is not None and (not isinstance(tier, str) or tier not in cfg.limits.tiers):
                raise bad(f"'tier' must be one of {sorted(cfg.limits.tiers)} or null "
                          "(= the default tier).", "tier")
            out["tier"] = tier
        if "custom_limits" in data:
            val = data["custom_limits"]
            if val is not None and not isinstance(val, dict):
                raise bad("'custom_limits' must be an object or null.", "custom_limits")
            try:
                out["limits"] = custom_limits(val)
            except ConfigError as exc:
                raise bad(str(exc), "custom_limits") from None
        if "models" in data:
            if data["models"] is not None and not isinstance(data["models"], list):
                raise bad("'models' must be a list of model names ([] or null = all "
                          "models).", "models")
            try:
                out["models"] = clean_models(data["models"])
            except ConfigError as exc:
                raise bad(str(exc), "models") from None
        if "encryption" in data:
            if data["encryption"] not in ENCRYPTION_MODES:
                raise bad(f"'encryption' must be one of {list(ENCRYPTION_MODES)}.", "encryption")
            out["encryption"] = data["encryption"]
        if "sig_public_key" in data:
            out["sig_public_key"] = _sig_key(data["sig_public_key"])
        if "enabled" in data:
            out["disabled"] = not _bool(data, "enabled")
        if "expires_at" in data:
            out["expires_at"] = _expires(data)
        return out

    def event_json(row: dict, names: dict[str, str]) -> dict:
        return {
            "ts": row["ts"], "key_id": row["key_id"],
            "key_name": names.get(row["key_id"] or "", None) if row["key_id"] else None,
            "endpoint": row["endpoint"], "model": row["model"], "status": row["status"],
            "input_tokens": row["prompt_tokens"], "output_tokens": row["completion_tokens"],
            "usage_source": row["usage_source"], "stream": bool(row["stream"]),
            "duration_ms": row["duration_ms"], "client_ip": row["client_ip"],
            "error": row["error"],
        }

    def key_names() -> dict[str, str]:
        return {k.id: k.name for k in state.store.list_api_keys(include_revoked=True)}

    # ------------------------------------------------------------ connection status
    async def backend_status(probe: bool) -> dict:
        cfg = state.config
        b = cfg.backends[0] if cfg.backends else None
        out: dict[str, Any] = {
            "type": b.type if b else None, "base_url": b.root_url if b else None,
            "model": cfg.model or None, "backends": len(cfg.backends),
            "ok": None, "models": None, "contexts": None, "error": None,
        }
        if not probe or b is None:
            if b is None:
                out.update(ok=False, error="No backend is configured.")
            return out
        try:
            models = await asyncio.wait_for(state.router.list_models(), 8.0)
            ids = [m.id for m in models]
            # context per model as /v1/models reports it (LM Studio: the loaded context)
            out.update(ok=True, models=ids,
                       contexts={m.id: m.context_length for m in models if m.context_length})
            if cfg.model and not state.router.lookup(models, cfg.model):
                out.update(ok=False, error=f"The model {cfg.model!r} is not on the backend.")
        except asyncio.TimeoutError:
            out.update(ok=False, error="The backend did not answer within 8 seconds.")
        except Exception as exc:
            out.update(ok=False, error=getattr(exc, "message", None) or type(exc).__name__)
        return out

    def connection() -> dict:
        cfg = state.config
        local = f"http://127.0.0.1:{cfg.listeners.local}"
        link = state.api_link
        gate = link.gate if link is not None else ""
        public_local = f"http://127.0.0.1:{cfg.listeners.public}"
        ctl = getattr(state, "tunnel_ctl", None)
        tunnel = ctl.status() if ctl is not None else {
            "enabled": False, "remembered": None, "status": "off", "mode": cfg.tunnel.mode,
            "url": None, "api_base_url": None, "last_error": None, "started_at": None,
            "ready_at": None, "restarts": 0}
        tunnel["base_url"] = tunnel.pop("api_base_url")
        if tunnel["base_url"]:
            tunnel["v1_url"] = tunnel["base_url"] + "/v1"
            tunnel["e2e_url"] = tunnel["base_url"] + "/e2e/v1"
        else:
            tunnel["v1_url"] = tunnel["e2e_url"] = None
        if link is not None:
            tunnel["rotation"] = link.rotation_info()
        tunnel["link"] = None
        if tunnel["base_url"] and tunnel.get("status") == "ready":
            from ..apilink import track_link

            try:
                tunnel["link"] = track_link(state.store, tunnel["base_url"])
            except Exception:
                log.debug("link tracking failed", exc_info=True)
        return {
            "local": {"admin_url": local + "/", "base_url": local, "v1_url": local + "/v1",
                      "keyless": bool(cfg.server.local_keyless),
                      "streaming": True},
            "public": {"listener": public_local,
                       "base_url": f"{public_local}/{gate}" if gate else None,
                       "v1_url": f"{public_local}/{gate}/v1" if gate else None,
                       "streaming": bool(cfg.server.public_stream),
                       "requires_api_key": True},
            "tunnel": tunnel,
        }

    def restart_needed() -> list[dict]:
        """Settings that only take effect at start and differ from what runs now."""
        boot = getattr(state, "boot", None) or {}
        cfg = state.config
        out = []
        ls = boot.get("listeners") or {}
        for name in ("local", "public"):
            now_port = getattr(cfg.listeners, name)
            if ls.get(name) is not None and ls[name] != now_port:
                out.append({"setting": f"listeners.{name}", "running": ls[name],
                            "configured": now_port})
        if boot.get("data_dir") and boot["data_dir"] != str(cfg.data_path):
            out.append({"setting": "server.data_dir", "running": boot["data_dir"],
                        "configured": str(cfg.data_path)})
        return out

    def decryptor_json() -> dict:
        from .. import decryptor

        return decryptor.summary(state)

    # ------------------------------------------------------------ static admin page
    @router.get("/", include_in_schema=False)
    async def index() -> Response:
        page = STATIC_DIR / "index.html"
        if not page.exists():
            return JSONResponse({"admin_api": PREFIX, "docs": "docs/ADMIN_API.md"})
        return FileResponse(page, headers={"Cache-Control": "no-store", **PAGE_HEADERS})

    @router.get("/static/{name:path}", include_in_schema=False)
    async def static(name: str) -> Response:
        path = (STATIC_DIR / name).resolve()
        if STATIC_DIR.resolve() not in path.parents or not path.is_file():
            raise AdminError(404, "not_found", "No such file.")
        # explicit types: on Windows mimetypes reads the registry, which can map .js to
        # text/plain and break scripts under X-Content-Type-Options: nosniff
        return FileResponse(path, media_type=STATIC_TYPES.get(path.suffix.lower()),
                            headers={"Cache-Control": "no-cache", **PAGE_HEADERS})

    # ------------------------------------------------------------ auth
    @router.get(PREFIX + "/session")
    async def get_session(request: Request) -> Response:
        got = auth.admin_session(request, state.store)
        return JSONResponse({
            "logged_in": got is not None,
            "csrf_token": got[1].csrf if got else None,
            "expires_at": got[1].expires_at if got else None,
            "password_set": password_set(),
            "version": __version__,
        })

    @router.post(PREFIX + "/login")
    async def login(request: Request) -> Response:
        data = await read_json(request)
        _check_unknown(data, {"password"})
        if not isinstance(data.get("password"), str):
            raise bad("'password' must be a string.", "password")
        ip = auth.client_ip(request, state.config)
        wait = throttle.retry_after(ip, ADMIN_USER)
        if wait:
            raise AdminError(429, "too_many_attempts",
                             f"Too many failed logins; try again in {wait} s.",
                             headers={"Retry-After": str(wait)})
        if not password_set():
            raise AdminError(409, "password_not_set",
                             "No admin password yet. Run: llmop set-password")
        ok = await asyncio.to_thread(security.verify_password, data["password"],
                                     state.config.admin.password_hash)
        if not ok:
            throttle.failure(ip, ADMIN_USER)
            raise AdminError(401, "bad_password", "Wrong password.")
        throttle.forgive(ip, ADMIN_USER)
        minutes = max(5, int(state.config.server.session_minutes))
        sid, sess = state.store.create_session(
            ADMIN_USER, minutes * 60, ip=ip, user_agent=request.headers.get("user-agent", ""),
            origin="local")
        resp = JSONResponse({"logged_in": True, "csrf_token": sess.csrf,
                             "expires_at": sess.expires_at})
        resp.set_cookie(auth.SESSION_COOKIE, sid, max_age=minutes * 60, httponly=True,
                        samesite="strict", secure=cookie_secure(request), path="/")
        return resp

    @router.post(PREFIX + "/logout")
    async def logout(request: Request) -> Response:
        got = auth.admin_session(request, state.store)
        if got is not None:
            require(request)
            state.store.delete_session(got[0])
        resp = JSONResponse({"logged_in": False})
        resp.delete_cookie(auth.SESSION_COOKIE, path="/")
        return resp

    @router.post(PREFIX + "/password")
    async def change_password(request: Request) -> Response:
        require(request)
        data = await read_json(request)
        _check_unknown(data, {"current_password", "new_password"})
        cur, new = data.get("current_password"), data.get("new_password")
        if not isinstance(cur, str) or not isinstance(new, str):
            raise bad("'current_password' and 'new_password' must be strings.")
        if len(new) < 8:
            raise bad("The new password must have at least 8 characters.", "new_password")
        ok = await asyncio.to_thread(security.verify_password, cur,
                                     state.config.admin.password_hash)
        if not ok:
            raise AdminError(401, "bad_password", "The current password is wrong.",
                             "current_password")
        cfg = state.config
        if cfg.path is None:
            raise AdminError(409, "no_config_file", "This server has no config file to save to.")
        new_hash = await asyncio.to_thread(security.hash_password, new)
        from .. import configedit

        state.holder.set(configedit.save_values(cfg.path, {("admin", "password_hash"): new_hash}))
        # like "llmop set-password": every other admin session ends (this one stays)
        got = auth.admin_session(request, state.store)
        state.store.delete_user_sessions(ADMIN_USER, keep=got[0] if got else None)
        return JSONResponse({"ok": True})

    # ------------------------------------------------------------ status
    @router.get(PREFIX + "/status")
    async def status(request: Request) -> Response:
        require(request)
        cfg = state.config
        probe = request.query_params.get("probe", "1") not in ("0", "false")
        sched = getattr(state, "scheduler", None)
        snap = sched.snapshot() if sched is not None else None
        hub = getattr(state, "hub", None)
        return JSONResponse({
            "version": __version__,
            "now": time.time(),
            "started_at": state.started_at,
            "uptime_seconds": int(time.time() - state.started_at),
            **connection(),
            "backend": await backend_status(probe),
            "queue": None if snap is None else {
                "slots": snap["slots"], "running": snap["running"], "waiting": snap["waiting"]},
            "encrypted_mode": {"available": state.secure_router is not None,
                               "workers_online": len(hub.workers) if hub is not None else 0},
            "decryptor": decryptor_json(),
            "config": {"path": str(cfg.path) if cfg.path else None,
                       "reload_error": state.holder.last_error, "warnings": list(cfg.warnings),
                       "restart_needed": restart_needed()},
        })

    # ------------------------------------------------------------ decryptor (encrypted keys)
    @router.get(PREFIX + "/decryptor")
    async def get_decryptor(request: Request) -> Response:
        require(request)
        return JSONResponse({"decryptor": decryptor_json()})

    @router.post(PREFIX + "/decryptor")
    async def decryptor_action(request: Request) -> Response:
        """One button of the admin page: ``enable`` / ``disable`` the built-in decryptor
        (config.yaml ``roles``; ``enable`` also creates its keys and a config.json that
        follows config.yaml), ``follow_gateway`` (its backends = config.yaml's) or
        ``restart``. The node picks the change up at once (no restart of llmop)."""
        require(request)
        data = await read_json(request)
        _check_unknown(data, {"action"})
        action = data.get("action")
        if action not in ("enable", "disable", "follow_gateway", "restart"):
            raise bad("'action' must be enable, disable, follow_gateway or restart.", "action")
        from .. import decryptor, paths, terms

        ctl = getattr(state, "decryptor", None)
        cfg = state.config
        if action in ("enable", "follow_gateway") and state.secure_router is None:
            raise AdminError(409, "secure_missing", "The encrypted mode needs the secure extra: "
                             + decryptor.SECURE_HINT)
        home = await asyncio.to_thread(paths.home, terms.LEGACY_NAME)
        cfg_file = home / "config.json"
        if action == "restart":
            if ctl is None:
                raise AdminError(409, "no_node", "Restarting the built-in decryptor needs the "
                                 "node (llmop serve).")
            await ctl.restart()
        elif action == "follow_gateway":
            await asyncio.to_thread(decryptor.set_follow_gateway, cfg_file)
            if ctl is not None:
                await ctl.restart()
        else:
            if action == "enable":
                from ..worker.config import FOLLOW_GATEWAY, default_config
                from ..worker.keystore import init_keys

                def setup() -> None:
                    init_keys(home / "keys.json")
                    if not cfg_file.exists():
                        paths.write_json(cfg_file, default_config(FOLLOW_GATEWAY), secret=True)

                await asyncio.to_thread(setup)
            roles = [r for r in cfg.roles if r != terms.ROLE]
            roles = [("decryptor" if r == terms.ROLE else r) for r in roles]
            if action == "enable":
                roles.append("decryptor")
            if cfg.path is None:
                raise AdminError(409, "no_config_file", "This server has no config file to save to.")
            from .. import configedit

            try:
                new = await asyncio.to_thread(configedit.save_values, cfg.path, {("roles",): roles})
            except ConfigError as exc:
                raise bad(str(exc), code="invalid_config") from None
            state.holder.set(new)
            if ctl is not None:
                ctl.sync(force=True)
        return JSONResponse({"decryptor": decryptor_json()})

    # ------------------------------------------------------------ tunnel
    @router.post(PREFIX + "/tunnel")
    async def set_tunnel(request: Request) -> Response:
        require(request)
        data = await read_json(request)
        _check_unknown(data, {"enabled"})
        on = _bool(data, "enabled")
        ctl = getattr(state, "tunnel_ctl", None)
        if ctl is None:
            raise AdminError(409, "tunnel_unavailable", "The tunnel switch needs the node "
                             "(llmop serve).")
        await ctl.set_enabled(on)
        out = connection()["tunnel"]
        if on and out["status"] == "error":
            raise AdminError(502, "tunnel_failed", out["last_error"] or "The tunnel did not start.")
        return JSONResponse({"tunnel": out})

    @router.post(PREFIX + "/tunnel/rotate")
    async def rotate(request: Request) -> Response:
        require(request)
        data = await read_json(request)
        _check_unknown(data, {"change_host", "grace_seconds"})
        change_host = _bool(data, "change_host") if "change_host" in data else False
        grace = _num(data, "grace_seconds", maximum=7 * DAY, integer=False) \
            if "grace_seconds" in data else None
        link = state.api_link
        if link is None:
            raise AdminError(409, "no_api_link", "There is no public API path to rotate.")
        try:
            result = await link.rotate(change_host=change_host, reason="admin page",
                                       grace_seconds=grace)
        except RuntimeError as exc:
            raise AdminError(502, "tunnel_failed", str(exc)) from None
        return JSONResponse({"rotated": True, "host_changed": result["change_host"],
                             "old_link_valid_until": result["grace_until"],
                             "tunnel": connection()["tunnel"]})

    @router.post(PREFIX + "/tunnel/link-copied")
    async def link_copied(request: Request) -> Response:
        """The admin copied the public API link (to send it to the users): from now on
        the page warns when the link changes (new quick-tunnel host, rotation)."""
        require(request)
        await read_json(request)
        tunnel = connection()["tunnel"]
        if not tunnel.get("base_url") or tunnel.get("status") != "ready":
            raise AdminError(409, "no_public_link", "The tunnel is not running; there is no "
                             "public link to copy.")
        from ..apilink import mark_link_copied

        mark_link_copied(state.store, tunnel["base_url"])
        return JSONResponse({"tunnel": connection()["tunnel"]})

    @router.put(PREFIX + "/tunnel/rotation")
    async def set_rotation(request: Request) -> Response:
        require(request)
        data = await read_json(request)
        _check_unknown(data, {"interval_seconds", "grace_seconds"})
        from ..apilink import RotationError

        interval = _num(data, "interval_seconds", maximum=3650 * DAY, integer=False)
        grace = _num(data, "grace_seconds", maximum=7 * DAY, integer=False) \
            if "grace_seconds" in data else 0.0
        if state.api_link is None:
            raise AdminError(409, "no_api_link", "There is no public API path.")
        try:
            info = state.api_link.set_rotation(interval, grace)
        except RotationError as exc:
            raise bad(str(exc), "grace_seconds") from None
        return JSONResponse({"rotation": info})

    # ------------------------------------------------------------ keys
    @router.get(PREFIX + "/keys")
    async def list_keys(request: Request) -> Response:
        require(request)
        include = request.query_params.get("include_revoked", "0") in ("1", "true")
        keys = state.store.list_api_keys(include_revoked=include)
        totals = totals_for([k.id for k in keys], time.time())
        return JSONResponse({"keys": [key_json(k, totals) for k in keys]})

    @router.post(PREFIX + "/keys")
    async def create_key(request: Request) -> Response:
        require(request)
        changes = key_changes(await read_json(request), creating=True)
        if changes.get("encryption") == "required" and not changes.get("sig_public_key"):
            raise bad("A key with encryption 'required' needs the user's 'sig_public_key'.",
                      "sig_public_key")
        secret, rec = state.store.create_api_key(
            ADMIN_USER, changes["name"], changes.get("expires_at"),
            sig_public_key=changes.get("sig_public_key"),
            encryption=changes.get("encryption", "optional"), tier=changes.get("tier"),
            note=changes.get("note", ""), limits=changes.get("limits"),
            disabled=changes.get("disabled", False), models=changes.get("models"))
        return JSONResponse({"key": key_json(rec), "secret": secret}, status_code=201)

    @router.get(PREFIX + "/keys/{key_id}")
    async def read_key(request: Request, key_id: str) -> Response:
        require(request)
        return JSONResponse({"key": key_json(get_key(key_id))})

    @router.patch(PREFIX + "/keys/{key_id}")
    async def update_key(request: Request, key_id: str) -> Response:
        require(request)
        key = get_key(key_id)
        if key.revoked_at is not None:
            raise AdminError(409, "key_revoked", "A revoked key cannot be changed.")
        changes = key_changes(await read_json(request), creating=False)
        enc = changes.get("encryption", key.encryption)
        sig = changes["sig_public_key"] if "sig_public_key" in changes else key.sig_public_key
        if enc == "required" and not sig:
            raise bad("A key with encryption 'required' needs the user's 'sig_public_key'.",
                      "sig_public_key")
        rec = state.store.update_api_key(key_id, changes) if changes else key
        return JSONResponse({"key": key_json(rec)})

    @router.delete(PREFIX + "/keys/{key_id}")
    async def revoke_key(request: Request, key_id: str) -> Response:
        require(request)
        get_key(key_id)
        state.store.revoke_api_key(key_id)
        return JSONResponse({"key": key_json(get_key(key_id))})

    @router.post(PREFIX + "/keys/{key_id}/reset-usage")
    async def reset_usage(request: Request, key_id: str) -> Response:
        require(request)
        key = get_key(key_id)
        if key.revoked_at is not None:
            raise AdminError(409, "key_revoked", "A revoked key cannot be changed.")
        rec = state.store.update_api_key(key_id, {"usage_reset_at": time.time()})
        state.quota.forget(key_id)
        return JSONResponse({"key": key_json(rec)})

    @router.get(PREFIX + "/keys/{key_id}/usage")
    async def key_usage(request: Request, key_id: str) -> Response:
        require(request)
        key = get_key(key_id)
        hours = int(_query_num(request, "hours", 24, 1, 24 * 31))
        limit = int(_query_num(request, "limit", 50, 1, 500))
        now = time.time()
        bucket = 3600 if hours <= 72 else DAY
        names = {key.id: key.name}
        return JSONResponse({
            "key": key_json(key),
            "timeline": {"bucket_seconds": bucket,
                         "points": state.store.usage_timeline(now - hours * 3600, bucket, key.id)},
            "recent": [event_json(r, names)
                       for r in state.store.recent_usage(limit=limit, key_id=key.id)],
        })

    @router.get(PREFIX + "/tiers")
    async def tiers(request: Request) -> Response:
        require(request)
        cfg = state.config
        return JSONResponse({
            "window_hours": cfg.limits.window_hours,
            "window_seconds": cfg.limits.window_seconds,
            "default_tier": cfg.limits.default_tier,
            "tiers": {name: t.as_dict() for name, t in cfg.limits.tiers.items()},
            "limit_fields": list(TierLimits.keys()),
        })

    # ------------------------------------------------------------ dashboard
    @router.get(PREFIX + "/dashboard")
    async def dashboard(request: Request) -> Response:
        require(request)
        cfg = state.config
        hours = int(_query_num(request, "hours", 24, 1, 24 * 31))
        now = time.time()
        keys = state.store.list_api_keys(include_revoked=False)
        per_key = totals_for(None, now)  # every key_id, plus None = key-less local
        sums = {span: _sum(rows.values()) for span, rows in per_key.items()}
        rows = []
        for k in keys:
            rows.append({
                "key_id": k.id, "name": k.name, "state": k.state,
                "effective_tier": cfg.tier_name(k.tier), "custom_limits": bool(k.limits),
                "encryption": k.encryption, "last_used_at": k.last_used_at,
                "quota": state.quota.status(k),
                "usage": {span: r.get(k.id) or empty_usage() for span, r in per_key.items()},
            })
        sched = getattr(state, "scheduler", None)
        snap = sched.snapshot() if sched is not None else None
        bucket = 3600 if hours <= 72 else DAY
        names = {k.id: k.name for k in keys}
        return JSONResponse({
            "now": now,
            "window_seconds": cfg.limits.window_seconds,
            "totals": sums,
            "keys": rows,
            "local": {span: r.get(None) or empty_usage() for span, r in per_key.items()},
            "cooldowns": sum(1 for r in rows if r["quota"]["cooldown"]["active"]),
            "timeline": {"bucket_seconds": bucket,
                         "points": state.store.usage_timeline(now - hours * 3600, bucket)},
            "queue": None if snap is None else {
                "slots": snap["slots"], "running": snap["running"], "waiting": snap["waiting"],
                "keys": {name: {"running": v.get("running", 0), "waiting": v.get("waiting", 0)}
                         for name, v in snap["accounts"].items()}},
            "recent": [event_json(r, names) for r in state.store.recent_usage(limit=20)],
            "local_subject": LOCAL_SUBJECT,
        })

    @router.get(PREFIX + "/usage/recent")
    async def recent(request: Request) -> Response:
        require(request)
        limit = int(_query_num(request, "limit", 50, 1, 500))
        key_id = request.query_params.get("key_id") or None
        rows = state.store.recent_usage(limit=limit, key_id=key_id)
        return JSONResponse({"events": [event_json(r, key_names()) for r in rows]})

    # ------------------------------------------------------------ settings
    def settings_json() -> dict:
        cfg = state.config
        b = cfg.backends[0] if cfg.backends else None
        return {
            "backend": {"type": b.type if b else None, "base_url": b.root_url if b else None,
                        "has_api_key": bool(b and b.api_key), "max_concurrency":
                        b.max_concurrency if b else None},
            "model": cfg.model,
            "server": {"public_stream": cfg.server.public_stream,
                       "local_keyless": cfg.server.local_keyless,
                       "session_minutes": cfg.server.session_minutes},
            "queue": {"slots": cfg.queue.slots, "max_length": cfg.queue.max_length,
                      "max_per_key": cfg.queue.max_per_account},
            "limits": {"window_hours": cfg.limits.window_hours,
                       "default_tier": cfg.limits.default_tier},
            "tunnel": {"mode": cfg.tunnel.mode, "enabled_at_start": cfg.tunnel.enabled,
                       "public_url": cfg.tunnel.public_url, "cloudflared": cfg.tunnel.cloudflared,
                       "has_token": bool(cfg.tunnel.token)},
            "listeners": {"local": cfg.listeners.local, "public": cfg.listeners.public},
            "backend_types": list(BACKEND_TYPES),
            "config_path": str(cfg.path) if cfg.path else None,
            "decryptor_config_path": _decryptor_config_path(),
        }

    @router.get(PREFIX + "/settings")
    async def get_settings(request: Request) -> Response:
        require(request)
        return JSONResponse(settings_json())

    @router.patch(PREFIX + "/settings")
    async def patch_settings(request: Request) -> Response:
        require(request)
        data = await read_json(request)
        _check_unknown(data, {"backend", "model", "server", "queue", "limits", "tunnel"})
        cfg = state.config
        if cfg.path is None:
            raise AdminError(409, "no_config_file", "This server has no config file to save to.")
        changes: dict = {}
        backend: tuple[str, str] | None = None

        def section(name: str, allowed: set[str]) -> dict:
            sec = data.get(name)
            if not isinstance(sec, dict):
                raise bad(f"'{name}' must be an object.", name)
            _check_unknown(sec, allowed, name)
            return sec

        if "backend" in data:
            sec = section("backend", {"type", "base_url"})
            from ..backends import probe

            try:
                btype = probe.check_type(sec.get("type", cfg.backends[0].type if cfg.backends
                                                 else "ollama"))
                url = probe.normalize_url(sec.get("base_url", cfg.backends[0].root_url
                                                  if cfg.backends else ""))
            except probe.ProbeError as exc:
                raise bad(str(exc), "backend") from None
            backend = (btype, url)
        if "model" in data:
            if not isinstance(data["model"], str) or len(data["model"]) > 200:
                raise bad("'model' must be a string.", "model")
            changes[("model",)] = data["model"].strip()
        if "server" in data:
            sec = section("server", {"public_stream", "local_keyless", "session_minutes"})
            for k in ("public_stream", "local_keyless"):
                if k in sec:
                    changes[("server", k)] = _bool(sec, k)
            if "session_minutes" in sec:
                changes[("server", "session_minutes")] = _num(sec, "session_minutes",
                                                              minimum=5, maximum=60 * 24 * 30)
        if "queue" in data:
            sec = section("queue", {"slots", "max_length", "max_per_key"})
            for k, cfg_key in (("slots", "slots"), ("max_length", "max_length"),
                               ("max_per_key", "max_per_account")):
                if k in sec:
                    changes[("queue", cfg_key)] = _num(sec, k, minimum=1, maximum=1000)
        if "limits" in data:
            sec = section("limits", {"window_hours", "default_tier"})
            if "window_hours" in sec:
                changes[("limits", "window_hours")] = _num(sec, "window_hours", minimum=0.1,
                                                           maximum=24 * 31, integer=False)
            if "default_tier" in sec:
                if sec["default_tier"] not in cfg.limits.tiers:
                    raise bad(f"'default_tier' must be one of {sorted(cfg.limits.tiers)}.",
                              "default_tier")
                changes[("limits", "default_tier")] = sec["default_tier"]
        if "tunnel" in data:
            sec = section("tunnel", {"mode", "enabled_at_start", "public_url", "cloudflared"})
            if "mode" in sec:
                if sec["mode"] not in ("quick", "named", "off"):
                    raise bad("'mode' must be quick, named or off.", "mode")
                changes[("tunnel", "mode")] = sec["mode"]
            if "enabled_at_start" in sec:
                changes[("tunnel", "enabled")] = _bool(sec, "enabled_at_start")
            for k in ("public_url", "cloudflared"):
                if k in sec:
                    changes[("tunnel", k)] = _str(sec, k, 300)
        from .. import configedit

        try:
            new = cfg
            if backend is not None:
                new = await asyncio.to_thread(configedit.save_backend, cfg.path, *backend)
            if changes:
                new = await asyncio.to_thread(configedit.save_values, cfg.path, changes)
        except ConfigError as exc:
            raise bad(str(exc), code="invalid_config") from None
        state.holder.set(new)
        if backend is not None:
            reset = getattr(state.router, "invalidate", None)
            if callable(reset):
                reset()
        return JSONResponse(settings_json())

    @router.get(PREFIX + "/backend/models")
    async def backend_models(request: Request) -> Response:
        require(request)
        from ..backends import probe

        cfg = state.config
        b = cfg.backends[0] if cfg.backends else None
        btype = request.query_params.get("type") or (b.type if b else "ollama")
        url = request.query_params.get("base_url") or (b.root_url if b else "")
        try:
            btype, url = probe.check_type(btype), probe.normalize_url(url)
            same = b is not None and b.type == btype and b.root_url == url
            models = await probe.list_models(btype, url, b.api_key if same else "")
        except probe.ProbeError as exc:
            raise AdminError(exc.status, "backend_error" if exc.status == 502 else
                             "invalid_field", str(exc)) from None
        return JSONResponse({"type": btype, "base_url": url, "models": models})

    @router.post(PREFIX + "/backend/load")
    async def backend_load(request: Request) -> Response:
        require(request)
        from ..backends import probe

        data = await read_json(request)
        _check_unknown(data, {"model"})
        cfg = state.config
        b = cfg.backends[0] if cfg.backends else None
        if b is None:
            raise AdminError(409, "no_backend", "No backend is configured.")
        try:
            native = b.type == "ollama" and b.native_chat  # load it as chat requests will
            result = await probe.load_model(b.type, b.root_url, probe.check_model(data.get("model")),
                                            b.api_key, num_ctx=b.context_size if native else 0,
                                            keep_alive=b.keep_alive if native else None)
        except probe.ProbeError as exc:
            raise AdminError(exc.status, "backend_error" if exc.status == 502 else
                             "invalid_field", str(exc)) from None
        return JSONResponse(result)

    # ------------------------------------------------------------ workers (encrypted mode)
    def worker_json(w) -> dict:
        hub = getattr(state, "hub", None)
        conn = None
        if hub is not None:
            conn = next((c for c in hub.workers.values() if c.worker_id == w.id), None)
        return {"id": w.id, "name": w.name, "created_at": w.created_at,
                "last_seen_at": w.last_seen_at, "revoked_at": w.revoked_at,
                "registered": w.reg_expires_at is None,
                "reg_expires_at": w.reg_expires_at,
                "online": conn is not None,
                "models": list(conn.models) if conn is not None else
                state.store.worker_models(w.id),
                "keys": [{"key_id": k["key_id"], "public_key": k.get("public_key")}
                         for k in state.store.worker_keys(w.id)]}

    @router.get(PREFIX + "/workers")
    async def workers(request: Request) -> Response:
        require(request)
        return JSONResponse({"available": state.secure_router is not None,
                             "workers": [worker_json(w) for w in state.store.list_workers()]})

    @router.post(PREFIX + "/workers")
    async def add_worker(request: Request) -> Response:
        require(request)
        data = await read_json(request)
        _check_unknown(data, {"name"})
        name = _str(data, "name", 60, allow_empty=False)
        w, token = state.store.create_worker(name)
        return JSONResponse({"worker": worker_json(w), "registration_token": token},
                            status_code=201)

    @router.delete(PREFIX + "/workers/{worker_id}")
    async def del_worker(request: Request, worker_id: str) -> Response:
        require(request)
        w = state.store.revoke_worker(worker_id)
        if w is None:
            raise AdminError(404, "not_found", f"No worker with id {worker_id!r}.")
        hub = getattr(state, "hub", None)
        if hub is not None:
            drop = getattr(hub, "disconnect", None)
            if callable(drop):
                await _maybe_await(drop(worker_id))
        return JSONResponse({"worker": worker_json(w)})

    @router.api_route(PREFIX + "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                      include_in_schema=False)
    async def unknown(path: str) -> Response:
        raise AdminError(404, "not_found", f"Unknown admin endpoint: {PREFIX}/{path}")

    return router


def _decryptor_config_path() -> str | None:
    try:
        from .. import paths, terms

        return str(paths.home(terms.LEGACY_NAME) / "config.json")
    except OSError:
        return None


def _query_num(request: Request, name: str, default: float, low: float, high: float) -> float:
    raw = request.query_params.get(name)
    if raw is None:
        return default
    try:
        val = float(raw)
    except ValueError:
        raise bad(f"Query parameter '{name}' must be a number.", name) from None
    if not low <= val <= high:
        raise bad(f"Query parameter '{name}' must be between {low:g} and {high:g}.", name)
    return val


def _sum(rows) -> dict:
    out = {"requests": 0, "input": 0, "output": 0, "total": 0, "errors": 0}
    for r in rows:
        for k in out:
            out[k] += int(r.get(k, 0))
    return out


async def _maybe_await(value: Any) -> Any:
    if asyncio.iscoroutine(value):
        return await value
    return value
