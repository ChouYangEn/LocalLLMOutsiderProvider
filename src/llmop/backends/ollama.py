"""Ollama adapter: native ``/api/chat`` for chat, OpenAI-compatible ``/v1`` for the rest.

* Chat completions go to Ollama's native ``/api/chat`` (translated both ways by
  :mod:`llmop.backends.ollama_native`; streaming too), because Ollama's ``/v1`` ignores
  ``options`` and ``keep_alive``: with it ``backend.context_size`` had no effect and
  every request ran with Ollama's default context (often 4096 tokens), silently
  dropping the start of longer prompts. ``backend.native_chat: false`` goes back to
  ``/v1`` (then only ``OLLAMA_CONTEXT_LENGTH`` / a Modelfile change the context).
* ``backend.context_size`` (> 0) is sent as ``options.num_ctx`` and
  ``backend.keep_alive`` as ``keep_alive``. Clients may set sampling options only
  (:data:`CLIENT_OPTIONS`); options that change how the model is loaded (``num_ctx``,
  ``num_gpu``, ...) and ``keep_alive`` are the operator's (config / ``extra_body``).
  Every request carries the same values, so Ollama never reloads the model between
  requests and can reuse its cache for a repeated prompt prefix.
* ``/v1/completions`` and ``/v1/embeddings`` still use ``/v1`` (server default context).
* Models are listed with ``GET /api/tags`` (falls back to ``/v1/models``).
* ``context_length`` comes from ``POST /api/show`` (best effort, cached per digest):
  ``context_size`` when the gateway sets it (at most the model's trained maximum),
  else a Modelfile ``num_ctx`` parameter if set, else the model's trained maximum.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator

import httpx

from .base import BackendError, ModelInfo, OpenAICompatAdapter
from .ollama_native import StreamTranslator, from_native, to_native

NATIVE_CHAT_PATH = "/api/chat"
# Ollama options a client may set per request: sampling only. num_predict is set from
# the (quota-capped) max_tokens; load-time options (num_ctx, num_gpu, num_batch, ...)
# would make Ollama reload the model and are left to the operator.
CLIENT_OPTIONS = frozenset({
    "temperature", "top_p", "top_k", "min_p", "typical_p", "seed", "stop",
    "presence_penalty", "frequency_penalty", "repeat_penalty", "repeat_last_n",
})

_NUM_CTX = re.compile(r"^\s*num_ctx\s+(\d+)", re.MULTILINE)


def trained_context(show: object) -> int | None:
    """The model's trained maximum context (``model_info.<arch>.context_length``)."""
    info = show.get("model_info") if isinstance(show, dict) else None
    if isinstance(info, dict):
        for key, value in info.items():
            if key.endswith(".context_length") and isinstance(value, int) and value > 0:
                return value
    return None


def context_from_show(show: object, requested: int = 0) -> int | None:
    """Context window from an ``/api/show`` response, or None. ``requested`` is the
    ``num_ctx`` the gateway sends (0 = none): Ollama caps it at the trained maximum."""
    if not isinstance(show, dict):
        return None
    trained = trained_context(show)
    if requested > 0:
        return min(requested, trained) if trained else requested
    params = show.get("parameters")
    if isinstance(params, str):
        m = _NUM_CTX.search(params)
        if m:
            return int(m.group(1))
    return trained


class _NativeChatStream(httpx.AsyncByteStream):
    """The body of an ``/api/chat`` response, translated to what ``/v1`` would send:
    SSE events when streaming, one ``chat.completion`` JSON object otherwise."""

    def __init__(self, upstream: httpx.Response, model: str, stream: bool, include_usage: bool):
        self.upstream = upstream
        self.model = model
        self.stream = stream
        self.include_usage = include_usage

    async def __aiter__(self) -> AsyncIterator[bytes]:
        if self.stream:
            tr = StreamTranslator(self.model, self.include_usage)
            async for chunk in self.upstream.aiter_bytes():
                out = tr.feed(chunk)
                if out:
                    yield out
            out = tr.flush()
            if out:
                yield out
            return
        raw = await self.upstream.aread()
        try:
            data = json.loads(raw)
        except ValueError:
            yield raw  # the gateway reports "invalid response"
            return
        yield json.dumps(from_native(data, self.model), ensure_ascii=False).encode("utf-8")

    async def aclose(self) -> None:
        await self.upstream.aclose()


class OllamaAdapter(OpenAICompatAdapter):
    SHOW_CONCURRENCY = 4

    def __init__(self, config, client):
        super().__init__(config, client)
        self._ctx_cache: dict[tuple[str, str], int | None] = {}

    def not_found_message(self, model: str, upstream: str) -> str:
        return (
            f"The model '{model}' is not installed on backend '{self.name}' (Ollama: {upstream}). "
            f"The operator can install it with: ollama pull {model}"
        )

    def native(self, endpoint: str) -> bool:
        return endpoint == "chat.completions" and self.config.native_chat

    def prepare_body(self, endpoint: str, body: dict) -> dict:
        if self.native(endpoint):
            body = dict(body)
            body.pop("keep_alive", None)  # the operator's choice (config / extra_body)
            opts = body.get("options")
            if isinstance(opts, dict):
                body["options"] = {k: v for k, v in opts.items() if k in CLIENT_OPTIONS}
            else:
                body.pop("options", None)
        out = super().prepare_body(endpoint, body)
        if self.config.context_size > 0:
            opts = out.get("options")
            opts = dict(opts) if isinstance(opts, dict) else {}
            opts["num_ctx"] = int(self.config.context_size)  # see module docstring
            out["options"] = opts
        if self.config.keep_alive is not None:
            out["keep_alive"] = self.config.keep_alive
        return out

    async def send(self, endpoint: str, body: dict, *, model: str = "") -> httpx.Response:
        """Chat (``native_chat``): POST the translated body to ``/api/chat`` and return
        a response whose body is already in the OpenAI shape (see module docstring)."""
        if not self.native(endpoint):
            return await super().send(endpoint, body, model=model)
        payload = to_native(body)  # BackendError (400) for content Ollama cannot take
        resp = await self._post(NATIVE_CHAT_PATH, payload, model=model)
        stream = payload["stream"]
        opts = body.get("stream_options")
        include_usage = isinstance(opts, dict) and opts.get("include_usage") is True
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream" if stream else "application/json"},
            stream=_NativeChatStream(resp, str(body.get("model") or model), stream, include_usage),
        )

    async def list_models(self) -> list[ModelInfo]:
        try:
            data = await self._get_json("/api/tags")
        except BackendError as exc:
            if exc.status in (503, 504):  # server down: /v1/models would fail too
                raise
            return await super().list_models()
        entries = data.get("models") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return await super().list_models()

        found: list[tuple[str, str]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name") or entry.get("model")
            if isinstance(name, str) and name:
                found.append((name, str(entry.get("digest") or "")))

        limit = asyncio.Semaphore(self.SHOW_CONCURRENCY)

        async def ctx(name: str, digest: str) -> int | None:
            async with limit:
                return await self._context_length(name, digest)

        contexts = await asyncio.gather(*(ctx(n, d) for n, d in found))
        return [
            ModelInfo(id=name, backend=self.name, owned_by=self.name, context_length=c)
            for (name, _), c in zip(found, contexts)
        ]

    async def _context_length(self, name: str, digest: str) -> int | None:
        key = (name, digest)
        if key in self._ctx_cache:
            return self._ctx_cache[key]
        try:
            resp = await self.client.post(
                self.url("/api/show"), json={"model": name}, headers=self.headers(),
                timeout=self.list_timeout,
            )
            if resp.status_code != 200:
                return None
            requested = self.config.context_size if self.config.native_chat else 0
            value = context_from_show(resp.json(), requested)
        except (httpx.HTTPError, ValueError):
            return None  # best effort; retried on the next listing
        self._ctx_cache[key] = value
        return value
