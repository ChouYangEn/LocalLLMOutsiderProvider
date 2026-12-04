"""/v1/models reports the context LM Studio loaded each model with (``context_length``)."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from llmop.app import build_state, create_app
from llmop.backends import lmstudio
from llmop.config import parse_config
from llmop.store import Store

V1_MODELS = {"object": "list", "data": [{"id": "example-model", "object": "model"},
                                         {"id": "other-model", "object": "model"}]}
NATIVE_V1 = {"models": [
    {"type": "llm", "key": "example-model", "max_context_length": 262144,
     "loaded_instances": [{"id": "example-model", "config": {"context_length": 77312}}]},
    {"type": "llm", "key": "other-model", "max_context_length": 32768, "loaded_instances": []},
    {"type": "embedding", "key": "embed", "loaded_instances": [{"id": "embed", "config": {"context_length": 2048}}]},
]}
NATIVE_V0 = {"data": [
    {"id": "example-model", "type": "llm", "state": "loaded", "loaded_context_length": 4096,
     "max_context_length": 32768},
    {"id": "other-model", "type": "llm", "state": "not-loaded", "max_context_length": 8192},
]}


class LMStudio:
    def __init__(self, *, v1=True, v0=True, fail=False):
        self.v1, self.v0, self.fail = v1, v0, fail
        self.paths: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        path = request.url.path
        if path == "/v1/models":
            return httpx.Response(200, json=V1_MODELS)
        if self.fail and path.startswith("/api/"):
            raise httpx.ConnectTimeout("slow")
        if path == "/api/v1/models" and self.v1:
            return httpx.Response(200, json=NATIVE_V1)
        if path == "/api/v0/models" and self.v0:
            return httpx.Response(200, json=NATIVE_V0)
        return httpx.Response(404, json={"error": "unknown route"})


def models_of(server: LMStudio, *, model: str = "") -> list[dict]:
    cfg = parse_config({"backends": [{"name": "lm", "type": "lmstudio",
                                      "base_url": "http://127.0.0.1:1235"}],
                        "model": model, "server": {"local_keyless": True}})
    state = build_state(cfg, store=Store(":memory:"), transport=httpx.MockTransport(server.handler),
                        api_link=False)
    with TestClient(create_app(state=state)) as client:
        r = client.get("/v1/models")
        assert r.status_code == 200, r.text
        return r.json()["data"]


def test_parse_v1_and_v0():
    rows = {r["id"]: r for r in lmstudio.parse_v1(NATIVE_V1)}
    assert rows["example-model"]["context_length"] == 77312 and rows["example-model"]["loaded"]
    assert rows["other-model"]["context_length"] is None and not rows["other-model"]["loaded"]
    assert "embed" not in rows
    rows = {r["id"]: r for r in lmstudio.parse_v0(NATIVE_V0)}
    assert rows["example-model"]["context_length"] == 4096
    assert rows["other-model"]["context_length"] is None
    assert lmstudio.loaded_contexts(lmstudio.parse_v1(NATIVE_V1)) == {"example-model": 77312}
    assert lmstudio.parse_v1({"models": "x"}) == [] and lmstudio.parse_v0(None) == []


def test_v1_models_reports_the_loaded_context_only():
    data = {m["id"]: m for m in models_of(LMStudio())}
    assert data["example-model"]["context_length"] == 77312  # loaded, not the 262144 maximum
    assert "context_length" not in data["other-model"]  # not loaded: no field


def test_older_lm_studio_falls_back_to_api_v0():
    data = {m["id"]: m for m in models_of(LMStudio(v1=False))}
    assert data["example-model"]["context_length"] == 4096
    assert "context_length" not in data["other-model"]


def test_a_failing_native_api_never_breaks_the_list():
    for server in (LMStudio(fail=True), LMStudio(v1=False, v0=False)):
        data = models_of(server)
        assert [m["id"] for m in data] == ["example-model", "other-model"]
        assert all("context_length" not in m for m in data)


def test_single_model_mode_carries_the_context_too():
    data = models_of(LMStudio(), model="example-model")
    assert data == [{"id": "example-model", "object": "model", "created": data[0]["created"],
                     "owned_by": "lm", "context_length": 77312}]


def test_the_admin_model_list_uses_the_same_parser(monkeypatch):
    import asyncio

    from llmop.backends import probe

    server = LMStudio()
    orig = httpx.AsyncClient

    class Patched(orig):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(server.handler)
            super().__init__(*a, **kw)

    monkeypatch.setattr(probe.httpx, "AsyncClient", Patched)
    rows = {r["id"]: r for r in asyncio.run(probe.list_models("lmstudio", "http://127.0.0.1:1235"))}
    assert rows["example-model"] == {"id": "example-model", "loaded": True, "context_length": 77312}
    # not loaded: the admin page shows the model's maximum (labelled "not loaded" there)
    assert rows["other-model"] == {"id": "other-model", "loaded": False, "context_length": 32768}
