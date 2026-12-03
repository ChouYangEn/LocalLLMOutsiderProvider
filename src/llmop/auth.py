"""Who is calling? API keys (the API) and the admin session cookie (the admin page).

The API never accepts the session cookie and the admin API never accepts API keys:
the two layers are separate on purpose (no CSRF exposure on the API, no key leakage
into the browser).
"""

from __future__ import annotations

import ipaddress

from starlette.requests import Request

from .config import ADMIN_USER, Config
from .store import ApiKey, Session, Store

SESSION_COOKIE = "llmop_admin"


class AuthError(Exception):
    def __init__(self, message: str, code: str = "invalid_api_key", status: int = 401):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def _peer_is_trusted(peer: str, cfg: Config) -> bool:
    if not peer:
        return False
    for item in cfg.server.trusted_proxies:
        try:
            if "/" in item:
                if ipaddress.ip_address(peer) in ipaddress.ip_network(item, strict=False):
                    return True
            elif peer == item:
                return True
        except ValueError:
            continue
    return False


def client_ip(request: Request, cfg: Config) -> str:
    """Real client IP. Forwarded headers are trusted only from a trusted proxy peer
    (cloudflared connects from 127.0.0.1)."""
    peer = request.client.host if request.client else ""
    if _peer_is_trusted(peer, cfg):
        cf = request.headers.get("cf-connecting-ip")
        if cf:
            return cf.strip()
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return peer


def is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    if request.headers.get("x-forwarded-proto", "").lower() == "https":
        return True
    return '"https"' in request.headers.get("cf-visitor", "")


def extract_api_key(request: Request) -> str | None:
    """``Authorization: Bearer <key>`` (OpenAI) or ``x-api-key: <key>`` (Anthropic)."""
    auth = request.headers.get("authorization", "")
    if auth[:7].lower() == "bearer ":
        token = auth[7:].strip()
        if token:
            return token
    token = request.headers.get("x-api-key", "").strip()
    return token or None


def check_key(store: Store, plaintext: str) -> ApiKey:
    """The key record for ``plaintext`` if it may be used, else :class:`AuthError`
    (401 unknown / revoked / expired, 403 disabled)."""
    rec = store.lookup_api_key(plaintext)
    if rec is None:
        raise AuthError("Invalid API key.")
    if rec.revoked_at is not None:
        raise AuthError("This API key has been revoked.", code="key_revoked")
    if not rec.active:
        raise AuthError("This API key has expired.", code="key_expired")
    if rec.disabled:
        raise AuthError("This API key is disabled.", code="key_disabled", status=403)
    found = store.find_api_key(plaintext)  # bumps last_used_at
    return found or rec


def authenticate_api(request: Request, store: Store, *, required: bool = True) -> ApiKey | None:
    """The API key of a request. ``required=False`` returns None when the request
    carries no key at all (the key-less local /v1); a wrong key is always refused."""
    key = extract_api_key(request)
    if not key:
        if not required:
            return None
        raise AuthError("Missing API key. Send 'Authorization: Bearer sk-llop-...' "
                        "(the admin creates keys on the admin page).")
    return check_key(store, key)


def key_allows_plaintext(key: ApiKey | None) -> bool:
    """May this key be used on the plaintext ``/v1`` path? Keys marked
    ``encryption: required`` only work through the encrypted relay (``/e2e/v1``)."""
    return key is None or getattr(key, "encryption", "optional") != "required"


def admin_session(request: Request, store: Store) -> tuple[str, Session] | None:
    """``(session_id, session)`` of a logged-in admin, or None."""
    sid = request.cookies.get(SESSION_COOKIE, "")
    if not sid:
        return None
    sess = store.get_session(sid)
    if sess is None or sess.username != ADMIN_USER:
        return None
    return sid, sess
