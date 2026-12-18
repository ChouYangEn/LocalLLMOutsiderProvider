"""Ollama chat through the native /api/chat: context_size (num_ctx) and keep_alive
really reach Ollama, the OpenAI API seen by clients is unchanged, and the prompt
prefix sent upstream is byte-stable (Ollama can reuse its KV cache)."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from llmop.api import build_api_router
from llmop.app import build_state
from llmop.backends import BackendError, BackendRouter
from llmop.backends.ollama import context_from_show
from llmop.backends.ollama_native import StreamTranslator, from_native, to_native
from llmop.config import ConfigError, ConfigHolder, parse_config
from llmop.store import Store

OLLAMA = {"name": "ollama", "type": "ollama", "base_url": "http://ollama.test:11434"}
MODEL = "qwen3.5:9b"
SYSTEM = "You are a careful agent. " * 200  # a long fixed prompt, as agents have


def run(coro):
    return asyncio.run(coro)


def router(fake_net, **backend) -> BackendRouter:
    cfg = parse_config({"backends": [{**OLLAMA, **backend}]})
    return BackendRouter(ConfigHolder(cfg), transport=fake_net.transport)


def sse(text: str) -> list:
    out = []
    for line in text.split("\n"):
        if line.startswith("data: "):
            out.append(line[6:] if line[6:] == "[DONE]" else json.loads(line[6:]))
    return out


@pytest.fixture
def client(fake_net):
    """TestClient on the plain /v1 API, key-less (local), one Ollama backend with
    context_size 16384 and keep_alive 30m."""
    made = []

    def factory(**backend):
        cfg = parse_config({
            "server": {"local_keyless": True},
            "backends": [{**OLLAMA, "context_size": 16384, "keep_alive": "30m", **backend}],
        })
        state = build_state(cfg, store=Store(":memory:"), transport=fake_net.transport)
        app = FastAPI()
        app.include_router(build_api_router(state))
        c = TestClient(app)
        c.__enter__()
        made.append((c, state))
        return c

    yield factory
    for c, state in made:
        c.__exit__(None, None, None)
        state.store.close()


# ------------------------------------------------------------------ the diagnosis
def test_chat_goes_to_api_chat_with_num_ctx_and_keep_alive(client, fake_net):
    c = client()
    resp = c.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 64})
    assert resp.status_code == 200, resp.text
    req = fake_net.ollama.requests[-1]
    assert req["path"] == "/api/chat"  # not /v1, which ignores options and keep_alive
    body = req["json"]
    assert body["options"]["num_ctx"] == 16384
    assert body["options"]["num_predict"] == 64
    assert body["keep_alive"] == "30m"
    assert body["stream"] is False
    data = resp.json()
    assert data["object"] == "chat.completion" and data["model"] == MODEL
    assert data["choices"][0]["message"] == {"role": "assistant", "content": "Hello world!"}
    assert data["choices"][0]["finish_reason"] == "stop"
    assert data["usage"] == {"prompt_tokens": 11, "completion_tokens": 2, "total_tokens": 13}


def test_native_chat_false_keeps_the_old_v1_path(client, fake_net):
    c = client(native_chat=False)
    assert c.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}]}).status_code == 200
    assert fake_net.ollama.requests[-1]["path"] == "/v1/chat/completions"


def test_completions_and_embeddings_still_use_v1(client, fake_net):
    c = client()
    assert c.post("/v1/completions", json={"model": MODEL, "prompt": "x"}).status_code == 200
    assert fake_net.ollama.requests[-1]["path"] == "/v1/completions"
    assert c.post("/v1/embeddings", json={"model": MODEL, "input": "x"}).status_code == 200
    assert fake_net.ollama.requests[-1]["path"] == "/v1/embeddings"


def test_stream_is_translated_to_openai_sse_with_usage(client, fake_net):
    c = client()
    resp = c.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True,
        "stream_options": {"include_usage": True}})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = sse(resp.text)
    assert events[-1] == "[DONE]" and events.count("[DONE]") == 1
    chunks = events[:-1]
    assert all(ch["object"] == "chat.completion.chunk" for ch in chunks)
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    assert "".join(ch["choices"][0]["delta"].get("content", "")
                   for ch in chunks if ch["choices"]) == "Hello world!"
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert chunks[-1]["choices"] == [] and chunks[-1]["usage"]["prompt_tokens"] == 11
    assert len({ch["id"] for ch in chunks}) == 1
    assert fake_net.ollama.requests[-1]["json"]["stream"] is True


def test_stream_mid_error_and_missing_model(client, fake_net):
    c = client()
    fake_net.ollama.mid_stream_error = True
    resp = c.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True})
    events = sse(resp.text)
    assert any(isinstance(e, dict) and "error" in e for e in events)

    fake_net.ollama.mid_stream_error = False
    fake_net.ollama.missing.add(MODEL)
    resp = c.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "model_not_found"


def test_context_overflow_and_server_errors_map_like_v1(client, fake_net):
    c = client()
    fake_net.ollama.fail = (500, {"error": "the input length exceeds the context length"})
    resp = c.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "context_length_exceeded"
    fake_net.ollama.fail = (500, {"error": "llama runner process has terminated"})
    resp = c.post("/v1/chat/completions", json={
        "model": MODEL, "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 502


def test_models_report_the_context_the_gateway_requests(fake_net):
    r = router(fake_net, context_size=16384)
    models = run(r.list_models())
    assert models[0].context_length == 16384  # not the Modelfile's 8192
    big = router(fake_net, context_size=200_000)
    assert run(big.list_models())[0].context_length == 40960  # capped at the trained max
    old = router(fake_net, context_size=16384, native_chat=False)
    assert run(old.list_models())[0].context_length == 8192  # /v1 ignores num_ctx
    show = {"model_info": {"x.context_length": 32768}, "parameters": "num_ctx 4096"}
    assert context_from_show(show) == 4096 and context_from_show(show, 8192) == 8192


# ------------------------------------------------------------------ prefix stability
def test_upstream_prefix_is_byte_stable_across_turns(client, fake_net):
    """Same fixed prompt + growing history: every request starts with the same bytes
    up to the previous turn and carries the same options (no reload, KV reuse)."""
    c = client()
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {
        "type": "object", "properties": {"path": {"type": "string"}}}}}]
    history = [{"role": "system", "content": SYSTEM}]
    bodies = []
    for turn in range(3):
        history.append({"role": "user", "content": f"question {turn}"})
        resp = c.post("/v1/chat/completions", json={
            "model": MODEL, "messages": history, "tools": tools, "temperature": 0.2})
        assert resp.status_code == 200
        history.append(resp.json()["choices"][0]["message"])
        bodies.append(fake_net.ollama.requests[-1]["json"])

    for a, b in zip(bodies, bodies[1:]):
        assert b["messages"][:len(a["messages"])] == a["messages"]
        assert {k: v for k, v in a.items() if k != "messages"} == \
               {k: v for k, v in b.items() if k != "messages"}
    # The serialized prefix is identical too (what Ollama templates and tokenizes).
    first = json.dumps(bodies[0]["messages"], ensure_ascii=False)
    last = json.dumps(bodies[-1]["messages"][:len(bodies[0]["messages"])], ensure_ascii=False)
    assert first == last
    assert bodies[0]["messages"][0] == {"role": "system", "content": SYSTEM}  # untouched


def test_to_native_is_deterministic():
    body = {"model": MODEL, "messages": [{"role": "system", "content": "s"},
                                         {"role": "user", "content": "u"}],
            "temperature": 0, "max_tokens": 10, "options": {"num_ctx": 8192}, "keep_alive": "5m"}
    a = json.dumps(to_native(body), ensure_ascii=False)
    b = json.dumps(to_native(json.loads(json.dumps(body))), ensure_ascii=False)
    assert a == b


# ------------------------------------------------------------------ who may set what
def test_clients_cannot_change_load_options_or_keep_alive(fake_net):
    r = router(fake_net, context_size=16384, keep_alive="30m",
               extra_body={"options": {"num_gpu": 99}})
    ollama = r.adapters()[0]
    out = ollama.prepare_body("chat.completions", {
        "model": MODEL, "messages": [], "max_tokens": 10, "keep_alive": -1,
        "options": {"num_ctx": 131072, "num_gpu": 0, "num_predict": 99999, "seed": 7, "top_k": 5}})
    assert out["keep_alive"] == "30m"
    assert out["options"] == {"seed": 7, "top_k": 5, "num_gpu": 99, "num_ctx": 16384}
    native = to_native(out)
    assert native["options"]["num_predict"] == 10  # the quota-capped max_tokens

    # Without config values, a client's keep_alive / num_ctx are still dropped.
    plain = router(fake_net).adapters()[0]
    out = plain.prepare_body("chat.completions", {
        "model": MODEL, "messages": [], "keep_alive": 0, "options": {"num_ctx": 2}})
    assert "keep_alive" not in out and out["options"] == {}


def test_operator_extra_body_think_and_keep_alive_reach_ollama(fake_net):
    r = router(fake_net, extra_body={"think": False, "keep_alive": "1h"})
    out = r.adapters()[0].prepare_body("chat.completions", {"model": MODEL, "messages": []})
    native = to_native(out)
    assert native["think"] is False and native["keep_alive"] == "1h"


# ------------------------------------------------------------------ request translation
def test_to_native_translates_messages_tools_and_parameters():
    body = {
        "model": MODEL,
        "messages": [
            {"role": "developer", "content": "be brief"},
            {"role": "user", "content": [
                {"type": "text", "text": "what is this?"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}]},
            {"role": "assistant", "content": None, "reasoning_content": "hmm",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "look", "arguments": "{\"x\": 1}"}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": "a cat"},
        ],
        "tools": [{"type": "function", "function": {"name": "look"}}],
        "stop": "END", "seed": 3, "max_completion_tokens": 50,
        "response_format": {"type": "json_schema", "json_schema": {"schema": {"type": "object"}}},
        "reasoning_effort": "none",
        "tool_choice": "auto", "user": "someone", "n": 1,
    }
    out = to_native(body)
    assert out["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "what is this?", "images": ["QUJD"]},
        {"role": "assistant", "content": "", "thinking": "hmm",
         "tool_calls": [{"function": {"name": "look", "arguments": {"x": 1}}}]},
        {"role": "tool", "content": "a cat", "tool_name": "look"},
    ]
    assert out["tools"] == body["tools"]
    assert out["options"] == {"seed": 3, "stop": ["END"], "num_predict": 50}
    assert out["format"] == {"type": "object"}
    assert out["think"] is False
    assert out["stream"] is False
    assert "tool_choice" not in out and "user" not in out and "n" not in out

    assert to_native({**body, "reasoning_effort": "high"})["think"] == "high"
    assert to_native({**body, "think": True})["think"] is True
    assert to_native({**body, "response_format": {"type": "json_object"}})["format"] == "json"


@pytest.mark.parametrize("bad", [
    {"messages": "x"},
    {"messages": [{"content": "no role"}]},
    {"messages": [{"role": "user", "content": [{"type": "audio"}]}]},
    {"messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}]}]},
    {"messages": [{"role": "assistant", "tool_calls": [{"function": {"name": "f",
                                                                     "arguments": "[1]"}}]}]},
    {"messages": [], "response_format": {"type": "xml"}},
])
def test_to_native_rejects_what_ollama_cannot_take(bad):
    with pytest.raises(BackendError) as info:
        to_native({"model": MODEL, **bad})
    assert info.value.status == 400


def test_bad_content_is_a_400_for_the_client(client):
    c = client()
    resp = c.post("/v1/chat/completions", json={"model": MODEL, "messages": [
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "http://x/a.png"}}]}]})
    assert resp.status_code == 400


# ------------------------------------------------------------------ response translation
def test_from_native_thinking_tool_calls_and_length():
    data = {"model": MODEL, "message": {
        "role": "assistant", "content": "", "thinking": "let me see",
        "tool_calls": [{"function": {"name": "look", "arguments": {"x": 1}}}]},
        "done": True, "done_reason": "stop", "prompt_eval_count": 20, "eval_count": 5}
    out = from_native(data, MODEL)
    msg = out["choices"][0]["message"]
    assert msg["reasoning"] == "let me see"
    [call] = msg["tool_calls"]
    assert call["type"] == "function" and call["id"].startswith("call_")
    assert json.loads(call["function"]["arguments"]) == {"x": 1}
    assert out["choices"][0]["finish_reason"] == "tool_calls"
    assert out["usage"] == {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25}

    cut = from_native({"message": {"content": "abc"}, "done": True, "done_reason": "length"}, MODEL)
    assert cut["choices"][0]["finish_reason"] == "length" and "usage" not in cut
    assert from_native({"error": "boom"}, MODEL) == {"error": "boom"}


def test_stream_translator_thinking_tool_calls_and_split_lines():
    lines = [
        {"message": {"role": "assistant", "content": "", "thinking": "hm"}, "done": False},
        {"message": {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "a", "arguments": {}}}]}, "done": False},
        {"message": {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "b", "arguments": {"k": "v"}}}]}, "done": False},
        {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
         "prompt_eval_count": 7, "eval_count": 3},
    ]
    raw = b"".join(json.dumps(line).encode() + b"\n" for line in lines)
    tr = StreamTranslator(MODEL, include_usage=True)
    out = b"".join(tr.feed(raw[i:i + 7]) for i in range(0, len(raw), 7)) + tr.flush()
    events = sse(out.decode())
    assert events[-1] == "[DONE]"
    deltas = [e["choices"][0]["delta"] for e in events[:-1] if e["choices"]]
    assert deltas[0] == {"role": "assistant", "reasoning": "hm"}
    calls = [c for d in deltas for c in d.get("tool_calls", [])]
    assert [(c["index"], c["function"]["name"]) for c in calls] == [(0, "a"), (1, "b")]
    finish = [e["choices"][0]["finish_reason"] for e in events[:-1] if e["choices"]]
    assert finish[-1] == "tool_calls"
    assert events[-2]["usage"] == {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}


def test_stream_translator_error_line():
    tr = StreamTranslator(MODEL)
    out = tr.feed(b'{"message":{"content":"a"},"done":false}\n{"error":"out of memory"}\n')
    events = sse(out.decode())
    assert events[-1] == {"error": {"message": "out of memory"}}
    assert tr.feed(b'{"message":{"content":"b"},"done":false}\n') == b""  # nothing after


# ------------------------------------------------------------------ config
def test_config_keys_and_validation():
    b = parse_config({"backends": [{**OLLAMA, "context_size": "16384", "keep_alive": "30m"}]}).backends[0]
    assert (b.context_size, b.keep_alive, b.native_chat) == (16384, "30m", True)
    b = parse_config({"backends": [{**OLLAMA, "keep_alive": -1}]}).backends[0]
    assert b.keep_alive == -1 and b.context_size == 0
    for bad in ({"context_size": -1}, {"context_size": "big"}, {"keep_alive": "forever"},
                {"keep_alive": True}, {"native_chat": "no"}):
        with pytest.raises(ConfigError):
            parse_config({"backends": [{**OLLAMA, **bad}]})


def test_admin_load_button_loads_with_the_same_context(monkeypatch):
    """The admin page's "load model" asks /api/generate with the chat requests' num_ctx
    and keep_alive, so the first chat does not load the model a second time."""
    import httpx

    from llmop.backends import probe

    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"done": True})

    real = httpx.AsyncClient
    monkeypatch.setattr(probe.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    run(probe.load_model("ollama", "http://127.0.0.1:11434", MODEL, num_ctx=16384, keep_alive="30m"))
    run(probe.load_model("ollama", "http://127.0.0.1:11434", MODEL))
    assert seen[0] == ("/api/generate", {"model": MODEL, "prompt": "", "stream": False,
                                         "options": {"num_ctx": 16384}, "keep_alive": "30m"})
    assert seen[1][1] == {"model": MODEL, "prompt": "", "stream": False}
