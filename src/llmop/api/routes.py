"""The OpenAI-compatible ``/v1`` routes.

``build_api_router(state, zone)`` (DISPATCH T-6):

* ``zone="local"`` - the local listener (127.0.0.1 only). With an API key the key's
  limits apply exactly as on the public API; without one (``server.local_keyless``,
  default on) the request runs as the admin, unlimited. Streaming always allowed.
* ``zone="public"`` - the API behind the tunnel: API key required; ``stream: true`` is
  answered with one complete SSE chunk unless ``server.public_stream`` is on.
* ``zone=None`` - like ``local`` but with backend error details (tests / debugging).

Everywhere: keys marked ``encryption: required`` get 403 (they only work through the
encrypted relay), the single configured ``model``, the queue, per-key limits and a
4 MiB request body limit.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.responses import Response

from ..auth import AuthError, authenticate_api, client_ip, key_allows_plaintext
from ..backends import ModelInfo
from ..config import Config
from ..quota import QuotaDenied, model_allowed
from ..store import ApiKey
from .errors import ApiError, openai_error
from .proxy import forward, json_response

if TYPE_CHECKING:
    from ..app import AppState

log = logging.getLogger("llmop.api")

MAX_BODY_BYTES = 4 * 1024 * 1024  # request body limit (DISPATCH T-6)
ZONES = ("local", "public")

SUPPORTED = (
    "GET /v1/models, GET /v1/models/{model}, POST /v1/chat/completions, "
    "POST /v1/completions, POST /v1/embeddings, GET /v1/me"
)


#: per-key answer: browsers / proxies may keep it briefly but never share it
LISTING_HEADERS = {"Cache-Control": "private, max-age=30"}


class OpenAIRoute(APIRoute):
    """Renders errors from ``/v1`` handlers as OpenAI-style JSON. Router-local, so the
    web UI (which shares the app) keeps its own error handling."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def route_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except ApiError as exc:
                return exc.response()
            except AuthError as exc:
                return openai_error(exc.status, exc.message, code=exc.code)
            except HTTPException as exc:
                return openai_error(exc.status_code, str(exc.detail))
            except RequestValidationError as exc:
                return openai_error(400, f"Invalid request: {exc.errors()}")
            except Exception:
                log.exception("unhandled error in %s %s", request.method, request.url.path)
                return openai_error(500, "Internal server error.", code="internal_error")

        return route_handler


def _too_large(limit: int) -> ApiError:
    return ApiError(413, f"請求內容太大，上限 {limit // (1024 * 1024)} MiB "
                    f"(the request body is larger than {limit // (1024 * 1024)} MiB).",
                    code="request_too_large")


async def read_body(request: Request, limit: int = MAX_BODY_BYTES) -> bytes:
    """The body, refused with 413 above ``limit`` bytes: ``Content-Length`` is checked
    first, then the bytes are counted while reading (chunked / lying clients)."""
    length = request.headers.get("content-length")
    if length is not None:
        try:
            if int(length) > limit:
                raise _too_large(limit)
        except ValueError:
            raise ApiError(400, "Invalid Content-Length header.", code="invalid_request") from None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise _too_large(limit)
        chunks.append(chunk)
    return b"".join(chunks)


async def read_json(request: Request, limit: int | None = None) -> Any:
    raw = await (request.body() if limit is None else read_body(request, limit))
    if not raw.strip():
        raise ApiError(400, "The request body is empty; expected a JSON object.", code="invalid_json")
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):  # includes UnicodeDecodeError; too deep -> 400
        raise ApiError(
            400, "We could not parse the JSON body of your request. Send a JSON object "
            "with 'Content-Type: application/json'.", code="invalid_json",
        ) from None


def model_object(model_id: str, info: ModelInfo, created: int) -> dict:
    obj: dict[str, Any] = {
        "id": model_id,
        "object": "model",
        "created": info.created or created,
        "owned_by": info.owned_by,
    }
    if info.context_length:
        obj["context_length"] = info.context_length
    return obj


async def visible_models(state: AppState) -> list[dict]:
    """OpenAI model objects: backend models (deduplicated by id, first backend wins -
    same as routing) plus ``model_aliases`` whose target exists."""
    cfg = state.config
    created = int(state.started_at)
    models = await state.router.list_models()
    seen: set[str] = set()
    out: list[dict] = []
    for m in models:
        if m.id in seen:
            continue
        seen.add(m.id)
        out.append(model_object(m.id, m, created))
    for alias, target in cfg.model_aliases.items():
        if alias in seen:
            continue
        hit = state.router.lookup(models, target)
        if hit is not None:
            seen.add(alias)
            out.append(model_object(alias, hit, created))
    return out


def single_model_object(state: AppState, model: str, models: list | None = None) -> dict:
    """The one entry of ``/v1/models`` when ``config.model`` is set."""
    hit = state.router.lookup(models, model) if models else None
    info = hit or ModelInfo(id=model, backend="", owned_by="llmop")
    return model_object(model, info, int(state.started_at))


def build_api_router(state: AppState, zone: str | None = None, *,
                     public_stream: bool | None = None) -> APIRouter:
    """``zone``: ``"local"``, ``"public"`` or None (v0.1 behaviour, see module doc).

    ``public_stream`` lets the public zone stream; None reads
    ``config.server.public_stream`` (default off) on each request."""
    if zone is not None and zone not in ZONES:
        raise ValueError(f"zone must be one of {ZONES}, got {zone!r}")
    router = APIRouter(prefix="/v1", route_class=OpenAIRoute)

    def authenticate(request: Request) -> tuple[Config, ApiKey | None]:
        cfg = state.config  # per request: follows config reloads
        keyless = zone != "public" and bool(getattr(cfg.server, "local_keyless", True))
        key = authenticate_api(request, state.store, required=not keyless)
        if not key_allows_plaintext(key):
            raise ApiError(403, "This API key only works through the encrypted relay "
                           "(/e2e/v1).", code="encryption_required")
        return cfg, key

    def streaming_allowed(cfg: Config) -> bool:
        if zone != "public":
            return True
        if public_stream is not None:
            return public_stream
        return bool(getattr(cfg.server, "public_stream", False))

    async def proxy(request: Request, endpoint: str) -> Response:
        cfg, key = authenticate(request)
        body = await read_json(request, MAX_BODY_BYTES)
        return await forward(
            state, endpoint, body, key=key, client_ip=client_ip(request, cfg), zone=zone,
            stream_ok=streaming_allowed(cfg),
        )

    async def models_for(key: ApiKey | None) -> list[dict]:
        """What ``key`` may see: the backend's models (or, in forced single-model mode,
        just ``config.model``) filtered by the key's allowlist."""
        single = (getattr(state.config, "model", "") or "").strip()
        if not single:
            objs = await visible_models(state)
        else:
            try:
                models = await state.router.list_models()
            except Exception:
                log.debug("model listing failed", exc_info=True)
                models = []
            objs = [single_model_object(state, single, models)]
        return [o for o in objs if model_allowed(key, o["id"])]

    def listing_auth(request: Request) -> tuple[Config, ApiKey | None]:
        """Auth for the model listing: counts toward requests_per_minute, never tokens."""
        cfg, key = authenticate(request)
        try:
            state.quota.count_listing(key)
        except QuotaDenied as exc:
            headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
            raise ApiError(exc.status, exc.message, code=exc.code, headers=headers) from None
        return cfg, key

    @router.get("/models")
    async def list_models(request: Request) -> Response:
        _, key = listing_auth(request)
        return json_response({"object": "list", "data": await models_for(key)},
                             headers=LISTING_HEADERS)

    @router.get("/models/{model_id:path}")
    async def retrieve_model(request: Request, model_id: str) -> Response:
        cfg, key = listing_auth(request)
        not_found = ApiError(404, f"The model '{model_id}' does not exist or you do not have "
                             "access to it.", code="model_not_found", param="model")
        for obj in await models_for(key):
            if obj["id"] == model_id:
                return json_response(obj, headers=LISTING_HEADERS)
        if (getattr(cfg, "model", "") or "").strip() or not model_allowed(key, model_id):
            raise not_found
        # Also accept "<backend>/<model>" and ":latest" spellings that routing accepts.
        hit = state.router.lookup(await state.router.list_models(), model_id)
        if hit is not None:
            return json_response(model_object(model_id, hit, int(state.started_at)),
                                 headers=LISTING_HEADERS)
        raise not_found

    @router.post("/chat/completions")
    async def chat_completions(request: Request) -> Response:
        return await proxy(request, "chat.completions")

    @router.post("/completions")
    async def completions(request: Request) -> Response:
        return await proxy(request, "completions")

    @router.post("/embeddings")
    async def embeddings(request: Request) -> Response:
        return await proxy(request, "embeddings")

    @router.get("/me")
    async def me(request: Request) -> Response:
        cfg, key = authenticate(request)
        return json_response(me_info(state, cfg, key, zone))

    @router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                      include_in_schema=False)
    async def unknown(request: Request, path: str) -> Response:
        raise ApiError(404, f"Unknown API endpoint: {request.method} /v1/{path}. "
                       f"Supported: {SUPPORTED}.", code="unknown_url")

    return router


def key_public(key: ApiKey | None) -> dict | None:
    """What a key holder may see of their key (no note: that is the admin's)."""
    if key is None:
        return None
    return {"id": key.id, "name": key.name, "display": key.display,
            "created_at": key.created_at, "last_used_at": key.last_used_at,
            "expires_at": key.expires_at, "encryption": key.encryption}


def me_info(state: AppState, cfg: Config, key: ApiKey | None, zone: str | None) -> dict:
    """``GET /v1/me``: the caller's key, limits, usage in the window, cooldown and
    queue place. ``key=None`` = the key-less local admin."""
    out: dict[str, Any] = {"object": "key", "zone": zone or "local",
                           "admin": key is None, "key": key_public(key)}
    single = (getattr(cfg, "model", "") or "").strip()
    out["models"] = [single] if single else []
    if key is not None and key.models:
        out["models"] = ([single] if model_allowed(key, single) else []) if single \
            else list(key.models)
    try:
        out["quota"] = state.quota.status(key)
    except Exception:
        log.exception("quota status failed")
        out["quota"] = None
    sched = getattr(state, "scheduler", None)
    if sched is None:
        out["queue"] = None
        return out
    from ..quota import subject_of

    snap = sched.snapshot()
    mine = snap["accounts"].get(subject_of(key)) or {}
    eta = mine.get("eta")
    out["queue"] = {
        "position": mine.get("position"),
        "eta": None if eta is None else math.ceil(eta),
        "running": mine.get("running", 0),
        "waiting": mine.get("waiting", 0),
        "total_waiting": snap["waiting"],
        "total_running": snap["running"],
        "slots": snap["slots"],
    }
    return out
