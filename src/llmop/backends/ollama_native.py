"""OpenAI chat-completions <-> Ollama native ``/api/chat``.

Why: Ollama's OpenAI-compatible ``/v1/chat/completions`` ignores ``options`` (so
``num_ctx``) and ``keep_alive``. A request then runs with Ollama's server default
context (4096 tokens on GPUs with less than 24 GB, unless ``OLLAMA_CONTEXT_LENGTH`` is
set) and Ollama silently drops the *start* of a longer prompt - usually the system
prompt. The native ``/api/chat`` honours both, so the gateway speaks it for Ollama
chat requests and translates in both directions; the client still sees the
OpenAI-compatible API, unchanged.

Request (:func:`to_native`): messages (text, data-URI images, assistant tool calls and
reasoning, tool results), tools, sampling parameters (into ``options``), token limit
(``num_predict``), ``response_format`` (``format``), ``reasoning_effort`` /
``reasoning.effort`` (``think``), plus ``think``, ``format``, ``options`` and
``keep_alive`` already in the body (the adapter decides beforehand which of those a
client may set). The output is built in a fixed key order from the request alone, so
the same conversation prefix is the same bytes every time (Ollama can reuse its KV
cache for it).

Response: :func:`from_native` (one JSON object) and :class:`StreamTranslator` (NDJSON
lines -> OpenAI ``chat.completion.chunk`` SSE events, with a final usage chunk), in the
same shape Ollama's ``/v1`` returns (``reasoning`` for thinking text, ``call_...`` tool
call ids, ``usage`` from ``prompt_eval_count`` / ``eval_count``).
"""

from __future__ import annotations

import json
import secrets
import time
from typing import Any

from .base import BackendError

# OpenAI request fields copied into Ollama ``options`` unchanged (top_k / min_p /
# repeat_penalty are common extensions, e.g. vLLM's).
SAMPLING_FIELDS = ("temperature", "top_p", "top_k", "min_p", "seed", "stop",
                   "presence_penalty", "frequency_penalty", "repeat_penalty")
# Native top-level fields passed through when present in the (prepared) body.
PASSTHROUGH = ("format", "keep_alive")


def _bad(message: str, param: str | None = None) -> BackendError:
    return BackendError(400, message, code="invalid_request_error", param=param)


def _as_list(value: Any, what: str) -> list:
    if not isinstance(value, list):
        raise _bad(f"'{what}' must be a list.", what)
    return value


# ---------------------------------------------------------------------- request
def to_native(body: dict) -> dict:
    """The ``/api/chat`` body for an OpenAI chat-completions ``body`` (already through
    the adapter's ``prepare_body``). Raises :class:`BackendError` (400) for content
    Ollama cannot take."""
    messages = _as_list(body.get("messages"), "messages")
    names: dict[str, str] = {}  # tool_call_id -> function name (Ollama wants tool_name)
    out: dict[str, Any] = {
        "model": body.get("model"),
        "messages": [_message(m, names) for m in messages],
        "stream": body.get("stream") is True,
    }
    if body.get("tools") is not None:
        out["tools"] = body["tools"]
    fmt = _format(body.get("response_format"))
    if fmt is not None:
        out["format"] = fmt
    think = _think(body)
    if think is not None:
        out["think"] = think

    options: dict[str, Any] = {}
    for key in SAMPLING_FIELDS:
        if body.get(key) is not None:
            options[key] = body[key]
    if isinstance(options.get("stop"), str):
        options["stop"] = [options["stop"]]  # OpenAI allows one string; Ollama wants a list
    limit = body.get("max_tokens")
    if limit is None:
        limit = body.get("max_completion_tokens")
    if limit is not None:
        options["num_predict"] = int(limit)
    extra = body.get("options")
    if isinstance(extra, dict):
        options.update(extra)  # prepare_body already merged the operator's options
    if options:
        out["options"] = options
    for key in PASSTHROUGH:
        if body.get(key) is not None and key not in out:
            out[key] = body[key]
    return out


def _think(body: dict) -> Any:
    """``think`` as given, else from ``reasoning_effort`` / ``reasoning.effort`` (what
    Ollama's /v1 maps): ``"none"`` -> false, a level ("low", "medium", "high") as is."""
    if isinstance(body.get("think"), (bool, str)):
        return body["think"]
    effort = body.get("reasoning_effort")
    reasoning = body.get("reasoning")
    if effort is None and isinstance(reasoning, dict):
        effort = reasoning.get("effort")
    if not isinstance(effort, str) or not effort:
        return None
    return False if effort == "none" else effort


def _message(message: Any, names: dict[str, str]) -> dict:
    if not isinstance(message, dict) or not isinstance(message.get("role"), str):
        raise _bad("Each message must be an object with a 'role'.", "messages")
    role = message["role"]
    if role == "developer":
        role = "system"  # newer OpenAI name for the system role
    text, images = _content(message.get("content"))
    item: dict[str, Any] = {"role": role, "content": text}
    if images:
        item["images"] = images
    if role == "assistant":
        thinking = message.get("reasoning_content") or message.get("reasoning")
        if isinstance(thinking, str) and thinking:
            item["thinking"] = thinking
        if message.get("tool_calls"):
            item["tool_calls"] = [_tool_call(c, names)
                                  for c in _as_list(message["tool_calls"], "tool_calls")]
    elif role == "tool":
        name = message.get("name") or names.get(message.get("tool_call_id") or "")
        if isinstance(name, str) and name:
            item["tool_name"] = name
    return item


def _content(content: Any) -> tuple[str, list[str]]:
    """``(text, base64 images)``. Text parts are joined with newlines."""
    if content is None:
        return "", []
    if isinstance(content, str):
        return content, []
    texts: list[str] = []
    images: list[str] = []
    for part in _as_list(content, "content"):
        kind = part.get("type") if isinstance(part, dict) else None
        if kind in ("text", "input_text") and isinstance(part.get("text"), str):
            texts.append(part["text"])
        elif kind == "image_url":
            image = part.get("image_url")
            images.append(_image(image.get("url") if isinstance(image, dict) else image))
        else:
            raise _bad(f"Unsupported content part type: {kind!r}.", "messages")
    return "\n".join(texts), images


def _image(url: Any) -> str:
    if not isinstance(url, str) or not url.startswith("data:"):
        raise _bad("Images must be data: URIs (base64); the server does not download URLs.",
                   "messages")
    prefix, comma, data = url.partition(",")
    if not comma or not prefix.endswith(";base64") or not data:
        raise _bad("An image data: URI must be base64 encoded.", "messages")
    return data


def _tool_call(call: Any, names: dict[str, str]) -> dict:
    function = call.get("function") if isinstance(call, dict) else None
    if not isinstance(function, dict) or not isinstance(function.get("name"), str):
        raise _bad("Every tool call needs function.name.", "messages")
    if isinstance(call.get("id"), str):
        names[call["id"]] = function["name"]
    return {"function": {"name": function["name"], "arguments": _arguments(function.get("arguments"))}}


def _arguments(raw: Any) -> dict:
    """OpenAI sends arguments as a JSON string; Ollama wants the object."""
    if isinstance(raw, dict):
        return raw
    if raw is None or raw == "":
        return {}
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError:
            value = None
        if isinstance(value, dict):
            return value
    raise _bad("Tool call arguments must be a JSON object.", "messages")


def _format(response_format: Any) -> Any:
    if response_format is None:
        return None
    kind = response_format.get("type") if isinstance(response_format, dict) else None
    if kind == "text":
        return None
    if kind == "json_object":
        return "json"
    if kind == "json_schema":
        spec = response_format.get("json_schema")
        schema = spec.get("schema") if isinstance(spec, dict) else None
        if isinstance(schema, dict):
            return schema
        raise _bad("response_format.json_schema needs a 'schema' object.", "response_format")
    raise _bad(f"Unsupported response_format type: {kind!r}.", "response_format")


# ---------------------------------------------------------------------- response
def _count(value: Any) -> int:
    return value if type(value) is int and value >= 0 else 0


def _usage(data: dict) -> dict:
    prompt, completion = _count(data.get("prompt_eval_count")), _count(data.get("eval_count"))
    return {"prompt_tokens": prompt, "completion_tokens": completion,
            "total_tokens": prompt + completion}


def _has_usage(data: dict) -> bool:
    return "prompt_eval_count" in data or "eval_count" in data


def _reply_calls(calls: Any, start: int = 0) -> list[dict]:
    out = []
    for i, call in enumerate(calls if isinstance(calls, list) else []):
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            continue
        args = function.get("arguments")
        if not isinstance(args, str):
            args = json.dumps(args if args is not None else {}, ensure_ascii=False)
        out.append({"index": start + i, "id": f"call_{secrets.token_hex(6)}",
                    "type": "function", "function": {"name": function["name"], "arguments": args}})
    return out


def _finish(data: dict, had_calls: bool) -> str:
    if had_calls:
        return "tool_calls"
    return "length" if data.get("done_reason") == "length" else "stop"


def new_id() -> str:
    return "chatcmpl-" + secrets.token_hex(12)


def from_native(data: Any, model: str) -> dict:
    """A non-streamed ``/api/chat`` answer as an OpenAI ``chat.completion``.
    An ``{"error": ...}`` body is returned unchanged (the caller reports it)."""
    if not isinstance(data, dict) or "error" in data:
        return data
    reply = data.get("message") if isinstance(data.get("message"), dict) else {}
    content = reply.get("content")
    message: dict[str, Any] = {"role": "assistant",
                               "content": content if isinstance(content, str) else ""}
    thinking = reply.get("thinking")
    if isinstance(thinking, str) and thinking:
        message["reasoning"] = thinking
    calls = _reply_calls(reply.get("tool_calls"))
    if calls:
        message["tool_calls"] = [{k: v for k, v in c.items() if k != "index"} for c in calls]
    out = {
        "id": new_id(),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": _finish(data, bool(calls))}],
    }
    if _has_usage(data):
        out["usage"] = _usage(data)
    return out


def _sse(obj: Any) -> bytes:
    return b"data: " + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n\n"


class StreamTranslator:
    """Ollama's NDJSON stream -> OpenAI chat-completion SSE events (bytes).

    Feed raw bytes with :meth:`feed`, call :meth:`flush` at the end. An ``{"error":
    ...}`` line becomes ``data: {"error": {"message": ...}}`` (the gateway turns it into
    its own error event). ``include_usage`` adds the usage-only chunk after the last
    choice, as OpenAI does with ``stream_options.include_usage``.
    """

    def __init__(self, model: str, include_usage: bool = True):
        self.model = model
        self.include_usage = include_usage
        self.id = new_id()
        self.created = int(time.time())
        self._buf = b""
        self._role_sent = False
        self._calls = 0
        self.done = False
        self.failed = False

    def _chunk(self, delta: dict, finish: str | None = None) -> bytes:
        return _sse({"id": self.id, "object": "chat.completion.chunk", "created": self.created,
                     "model": self.model,
                     "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

    def feed(self, data: bytes) -> bytes:
        self._buf += data
        *lines, self._buf = self._buf.split(b"\n")
        return b"".join(self._line(line) for line in lines)

    def flush(self) -> bytes:
        line, self._buf = self._buf, b""
        return self._line(line)

    def _line(self, raw: bytes) -> bytes:
        raw = raw.strip()
        if not raw or self.done or self.failed:
            return b""
        try:
            obj = json.loads(raw)
        except ValueError:
            self.failed = True
            return _sse({"error": {"message": "invalid stream line from Ollama"}})
        if not isinstance(obj, dict):
            return b""
        if "error" in obj:
            self.failed = True
            err = obj["error"]
            return _sse({"error": err if isinstance(err, dict) else {"message": str(err)}})

        out = b""
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        delta: dict[str, Any] = {}
        thinking = msg.get("thinking")
        if isinstance(thinking, str) and thinking:
            delta["reasoning"] = thinking
        content = msg.get("content")
        if isinstance(content, str) and content:
            delta["content"] = content
        calls = _reply_calls(msg.get("tool_calls"), self._calls)
        if calls:
            self._calls += len(calls)
            delta["tool_calls"] = calls
        if delta:
            if not self._role_sent:
                delta = {"role": "assistant", **delta}
                self._role_sent = True
            out += self._chunk(delta)
        if obj.get("done"):
            self.done = True
            if not self._role_sent:
                out += self._chunk({"role": "assistant", "content": ""})
                self._role_sent = True
            out += self._chunk({}, _finish(obj, self._calls > 0))
            if self.include_usage and _has_usage(obj):
                out += _sse({"id": self.id, "object": "chat.completion.chunk",
                             "created": self.created, "model": self.model,
                             "choices": [], "usage": _usage(obj)})
            out += b"data: [DONE]\n\n"
        return out
