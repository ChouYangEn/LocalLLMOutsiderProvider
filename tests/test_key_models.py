"""Per-key model allowlist (v0.4.0a2): listing, chat, RPM accounting, admin API, CLI."""

from __future__ import annotations

import json
import sqlite3

import pytest
from test_admin_api import API, login, stack  # noqa: F401 (fixture)
from test_api import (  # noqa: F401 (fixtures)
    CHAT, Api, api, assert_openai_error, make_api, new_state,
)

from llmop.quota import clean_models, model_allowed
from llmop.store import Store


def restrict(api: Api, user: str, models: list[str] | None) -> None:
    api.state.store.update_api_key(api.key(user).id, {"models": models})


def ids(resp) -> list[str]:
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["object"] == "list"
    for m in body["data"]:
        assert {"id", "object", "created", "owned_by"} <= set(m) and m["object"] == "model"
    return [m["id"] for m in body["data"]]


# ------------------------------------------------------------------ helpers
def test_model_allowed_and_clean():
    assert clean_models(None) is None and clean_models([]) is None and clean_models(" , ") is None
    assert clean_models("a, b,a") == ["a", "b"]
    with pytest.raises(Exception):
        clean_models([1])
    assert model_allowed(None, "x")


# ------------------------------------------------------------------ existing keys
def test_existing_keys_unchanged(api):
    assert api.key().models is None
    every = ids(api.get("/v1/models"))
    assert "qwen3.5:9b" in every and "fast" in every
    assert api.chat().status_code == 200
    assert api.get("/v1/models").headers["cache-control"] == "private, max-age=30"


def test_listing_filtered_by_allowlist(api):
    restrict(api, "bob", ["qwen3.5:9b", "fast", "not-on-backend"])
    assert ids(api.get("/v1/models", user="bob")) == ["qwen3.5:9b", "fast"]
    assert api.get("/v1/models/qwen3.5:9b", user="bob").status_code == 200
    assert_openai_error(api.get("/v1/models/llama3:latest", user="bob"), 404, "model_not_found")
    assert_openai_error(api.get("/v1/models/not-on-backend", user="bob"), 404, "model_not_found")
    # others still see everything
    assert "llama3:latest" in ids(api.get("/v1/models", user="alice"))
    me = api.get("/v1/me", user="bob").json()
    assert me["models"] == ["qwen3.5:9b", "fast", "not-on-backend"]


def test_chat_not_allowed_404_before_quota(api):
    restrict(api, "bob", ["qwen3.5:9b"])
    assert api.chat(user="bob").status_code == 200
    err = assert_openai_error(api.chat(user="bob", model="llama3:latest"), 404, "model_not_found")
    assert err["param"] == "model" and "qwen" not in err["message"]
    assert len(api.usage()) == 1  # refused request recorded nothing
    assert api.chat(user="alice", model="llama3:latest").status_code == 200


def test_chat_without_model_uses_first_allowed(api):
    restrict(api, "bob", ["llama3:latest", "qwen3.5:9b"])
    body = {k: v for k, v in CHAT.items() if k != "model"}
    r = api.post("/v1/chat/completions", body, user="bob")
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "llama3:latest"
    # unrestricted key: unchanged (400, model required)
    assert_openai_error(api.post("/v1/chat/completions", body, user="alice"), 400)


def test_listing_counts_rpm_not_tokens(make_api):
    api = make_api(quota={"requests_per_minute": 2})
    assert api.get("/v1/models").status_code == 200
    assert api.get("/v1/models/qwen3.5:9b").status_code == 200
    r = api.get("/v1/models")
    assert_openai_error(r, 429, "rate_limit_exceeded")
    assert int(r.headers["Retry-After"]) >= 1
    assert_openai_error(api.chat(), 429, "rate_limit_exceeded")
    assert api.usage() == []  # no usage events (tokens / window requests) from listing
    st = api.state.quota.status(api.key())
    assert st["usage"]["requests"]["used"] == 0 and st["usage"]["input_tokens"]["used"] == 0


def test_listing_still_requires_key(api):
    assert api.get("/v1/models", user=None).status_code == 401


def test_disabled_key_cannot_list(api):
    assert api.get("/v1/models", user="carol").status_code in (401, 403)


# ------------------------------------------------------------------ forced single model
def test_forced_single_model(stack):  # noqa: F811
    st, c = stack  # config.model = qwen3.5:9b, local_keyless default
    k_ok = st.store.create_api_key(name="ok", models=["qwen3.5:9b"])[0]
    k_no = st.store.create_api_key(name="no", models=["llama3:latest"])[0]
    k_all = st.store.create_api_key(name="all")[0]

    def get(key, path):
        return c.get(path, headers={"Authorization": f"Bearer {key}"})

    assert [m["id"] for m in get(k_all, "/v1/models").json()["data"]] == ["qwen3.5:9b"]
    assert [m["id"] for m in get(k_ok, "/v1/models").json()["data"]] == ["qwen3.5:9b"]
    assert get(k_no, "/v1/models").json()["data"] == []
    chat = {"model": "whatever", "messages": [{"role": "user", "content": "hi"}]}
    r = c.post("/v1/chat/completions", json=chat, headers={"Authorization": f"Bearer {k_no}"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "model_not_found"
    r = c.post("/v1/chat/completions", json=chat, headers={"Authorization": f"Bearer {k_ok}"})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ admin API
def test_admin_models_roundtrip(stack):  # noqa: F811
    _, c = stack
    h = login(c)
    r = c.post(API + "/keys", headers=h, json={"name": "a", "models": ["m1", " m2 ", "m1"]})
    assert r.status_code == 201, r.text
    k = r.json()["key"]
    assert k["models"] == ["m1", "m2"]
    assert c.get(API + "/keys/" + k["id"]).json()["key"]["models"] == ["m1", "m2"]
    r = c.patch(API + "/keys/" + k["id"], headers=h, json={"models": []})
    assert r.json()["key"]["models"] == []
    r = c.patch(API + "/keys/" + k["id"], headers=h, json={"models": "m1"})
    assert r.status_code == 400 and r.json()["error"]["field"] == "models"
    r = c.post(API + "/keys", headers=h, json={"name": "b"})
    assert r.json()["key"]["models"] == []


# ------------------------------------------------------------------ store migration
def test_migration_keeps_old_rows(tmp_path):
    path = tmp_path / "old.db"
    s = Store(path)
    secret, rec = s.create_api_key(name="old")
    s.close()
    db = sqlite3.connect(path)  # simulate a v0.4.0a1 file (no models column)
    db.execute("ALTER TABLE api_keys DROP COLUMN models")
    db.execute("PRAGMA user_version = 3")
    db.commit()
    db.close()
    s = Store(path)
    k = s.find_api_key(secret)
    assert k is not None and k.id == rec.id and k.models is None
    s.update_api_key(k.id, {"models": ["x"]})
    assert s.get_api_key(k.id).models == ["x"]
    s.close()


# ------------------------------------------------------------------ CLI
def test_cli_models_flag(tmp_path, capsys, monkeypatch):
    from llmop import cli

    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": (_ for _ in ()).throw(EOFError))
    cfg = tmp_path / "config.yaml"
    assert cli.main(["--config", str(cfg), "init", "--admin-password", "admin-pass-123"]) == 0
    capsys.readouterr()
    assert cli.main(["--config", str(cfg), "create-key", "bob", "--models", "a,b"]) == 0
    out = capsys.readouterr().out
    assert "models a, b" in out
    kid = out.split()[2]
    assert cli.main(["--config", str(cfg), "set-key", kid, "--models", ""]) == 0
    assert "models all" in capsys.readouterr().out
    store = Store(tmp_path / "data" / "llmop.sqlite3")
    try:
        assert store.get_api_key(kid).models is None
    finally:
        store.close()
