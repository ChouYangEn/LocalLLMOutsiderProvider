"""The admin JSON API (/admin/api/...), as documented in docs/ADMIN_API.md."""

from __future__ import annotations

import pytest
import yaml
from conftest import FakeLLM, FakeNetwork
from fastapi.testclient import TestClient

from llmop import crypto, security
from llmop.app import build_state, create_app
from llmop.config import load_config, parse_config
from llmop.protocol import b64u_encode
from llmop.store import Store

PW = "password1"
API = "/admin/api"
CHAT = {"model": "x", "messages": [{"role": "user", "content": "hi"}]}


class FakeTunnel:
    def __init__(self, settings, local_url, store=None, data_dir=None, **kw):
        self.local_url, self.status, self.url = local_url, "off", None

    def start(self):
        self.status, self.url = "ready", "https://fake-1.trycloudflare.com"
        return True

    def stop(self, timeout: float = 15.0):
        self.status, self.url = "stopped", None


def _raw() -> dict:
    return {"admin": {"password_hash": security.hash_password(PW, n=2**10)},
            "backends": [{"type": "ollama", "base_url": "http://ollama.test"}],
            "model": "qwen3.5:9b"}


@pytest.fixture
def stack(tmp_path):
    net = FakeNetwork({"ollama.test": FakeLLM("ollama")})
    path = tmp_path / "config.yaml"
    raw = _raw()
    raw["server"] = {"data_dir": str(tmp_path / "data")}
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    st = build_state(load_config(path), store=Store(":memory:"), transport=net.transport,
                     tunnel_factory=FakeTunnel)
    return st, TestClient(create_app(state=st))


def login(c) -> dict:
    r = c.post(API + "/login", json={"password": PW})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def err(r, status, code):
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code
    return r.json()["error"]


def test_session_login_logout(stack):
    _, c = stack
    s = c.get(API + "/session").json()
    assert s["logged_in"] is False and s["password_set"] is True and s["csrf_token"] is None
    err(c.get(API + "/status"), 401, "not_logged_in")
    err(c.post(API + "/login", json={"password": "nope"}), 401, "bad_password")
    h = login(c)
    s = c.get(API + "/session").json()
    assert s["logged_in"] and s["csrf_token"] == h["X-CSRF-Token"]
    err(c.post(API + "/logout"), 403, "csrf_failed")
    assert c.post(API + "/logout", headers=h).json() == {"logged_in": False}
    err(c.get(API + "/keys"), 401, "not_logged_in")


def test_login_throttle(stack):
    _, c = stack
    for _ in range(10):
        c.post(API + "/login", json={"password": "bad"})
    r = c.post(API + "/login", json={"password": PW})
    err(r, 429, "too_many_attempts")
    assert int(r.headers["retry-after"]) > 0


def test_password_not_set():
    raw = _raw()
    raw["admin"] = {}
    st = build_state(parse_config(raw), store=Store(":memory:"))
    c = TestClient(create_app(state=st))
    assert c.get(API + "/session").json()["password_set"] is False
    err(c.post(API + "/login", json={"password": "x"}), 409, "password_not_set")


def test_csrf_and_content_type(stack):
    _, c = stack
    h = login(c)
    err(c.post(API + "/keys", json={"name": "a"}), 403, "csrf_failed")
    err(c.post(API + "/keys", content=b'{"name":"a"}',
               headers={**h, "Content-Type": "text/plain"}), 415, "unsupported_media_type")
    err(c.post(API + "/keys", content=b"{bad",
               headers={**h, "Content-Type": "application/json"}), 400, "invalid_json")
    e = err(c.post(API + "/keys", json={"name": "a", "x": 1}, headers=h), 400, "unknown_field")
    assert e["field"] == "x"


def test_change_password(stack):
    st, c = stack
    h = login(c)
    other = TestClient(c.app)
    login(other)
    err(c.post(API + "/password", json={"current_password": PW, "new_password": "short"},
               headers=h), 400, "invalid_field")
    err(c.post(API + "/password", json={"current_password": "wrong", "new_password": "longenough"},
               headers=h), 401, "bad_password")
    r = c.post(API + "/password", json={"current_password": PW, "new_password": "longenough"},
               headers=h)
    assert r.json() == {"ok": True}
    assert security.verify_password("longenough", st.config.admin.password_hash)
    assert "longenough" not in st.config.path.read_text()
    assert c.get(API + "/session").json()["logged_in"] is True  # this session stays
    assert other.get(API + "/session").json()["logged_in"] is False  # the others end


def test_key_lifecycle_and_v1(stack):
    st, c = stack
    h = login(c)
    err(c.post(API + "/keys", json={}, headers=h), 400, "invalid_field")
    err(c.post(API + "/keys", json={"name": "a", "tier": "gold"}, headers=h), 400, "invalid_field")
    e = err(c.post(API + "/keys", json={"name": "a", "encryption": "required"}, headers=h),
            400, "invalid_field")
    assert e["field"] == "sig_public_key"
    r = c.post(API + "/keys", json={"name": "bob", "tier": "light", "note": "n"}, headers=h)
    assert r.status_code == 201
    key, secret = r.json()["key"], r.json()["secret"]
    assert key["effective_tier"] == "light" and key["limits"]["requests_per_minute"] == 10
    assert key["quota"]["cooldown"]["active"] is False and key["enabled"]
    assert secret not in str(c.get(API + "/keys").json())

    auth = {"Authorization": f"Bearer {secret}"}
    assert c.post("/v1/chat/completions", json=CHAT, headers=auth).status_code == 200
    got = c.get(f"{API}/keys/{key['id']}").json()["key"]
    assert got["usage"]["all"]["requests"] == 1
    assert got["quota"]["usage"]["requests_last_minute"]["used"] == 1

    usage = c.get(f"{API}/keys/{key['id']}/usage?hours=24").json()
    assert usage["timeline"]["bucket_seconds"] == 3600 and len(usage["recent"]) == 1
    assert usage["recent"][0]["key_name"] == "bob"
    err(c.get(f"{API}/keys/{key['id']}/usage?hours=abc"), 400, "invalid_field")

    r = c.patch(f"{API}/keys/{key['id']}", headers=h,
                json={"name": "bobby", "custom_limits": {"requests_per_minute": 1}})
    k = r.json()["key"]
    assert k["name"] == "bobby" and k["custom_limits"] == {"requests_per_minute": 1}
    assert k["limits"]["requests_per_minute"] == 1 and k["limits"]["max_concurrent"] == 1
    r = c.post("/v1/chat/completions", json=CHAT, headers=auth)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limit_exceeded"
    assert int(r.headers["retry-after"]) >= 1
    cd = c.get(f"{API}/keys/{key['id']}").json()["key"]["quota"]["cooldown"]
    assert cd["active"] and cd["reason"] == "requests_per_minute" and cd["until"]
    assert c.get(API + "/dashboard").json()["cooldowns"] == 1

    r = c.post(f"{API}/keys/{key['id']}/reset-usage", headers=h)
    assert r.json()["key"]["quota"]["cooldown"]["active"] is False
    c.patch(f"{API}/keys/{key['id']}", headers=h, json={"enabled": False, "custom_limits": None})
    r = c.post("/v1/chat/completions", json=CHAT, headers=auth)
    assert r.status_code == 403 and r.json()["error"]["code"] == "key_disabled"

    r = c.delete(f"{API}/keys/{key['id']}", headers=h)
    assert r.json()["key"]["state"] == "revoked" and r.json()["key"]["quota"] is None
    err(c.patch(f"{API}/keys/{key['id']}", json={"name": "x"}, headers=h), 409, "key_revoked")
    err(c.post(f"{API}/keys/{key['id']}/reset-usage", headers=h), 409, "key_revoked")
    assert c.get(API + "/keys").json()["keys"] == []
    assert len(c.get(API + "/keys?include_revoked=1").json()["keys"]) == 1
    assert c.post("/v1/chat/completions", json=CHAT, headers=auth).status_code == 401
    err(c.get(API + "/keys/nope"), 404, "not_found")


def test_encrypted_key_needs_signing_key(stack):
    _, c = stack
    h = login(c)
    pub = b64u_encode(crypto.public_raw(crypto.generate_signing_key())) \
        if hasattr(crypto, "generate_signing_key") else None
    if pub is None:
        pytest.skip("no signing key helper")
    e = err(c.post(API + "/keys", json={"name": "e", "sig_public_key": "abc"}, headers=h),
            400, "invalid_field")
    # 指向 v0.4 的指令（prepare），不是 v0.2 的 keygen
    assert "llmop client prepare" in e["message"] and "keygen" not in e["message"]
    r = c.post(API + "/keys", json={"name": "e", "encryption": "required", "sig_public_key": pub},
               headers=h)
    k = r.json()["key"]
    assert k["encryption"] == "required" and k["sig_key_id"]
    err(c.patch(f"{API}/keys/{k['id']}", json={"sig_public_key": None}, headers=h),
        400, "invalid_field")


def test_tiers_dashboard_recent(stack):
    st, c = stack
    h = login(c)
    t = c.get(API + "/tiers").json()
    assert t["window_hours"] == 5 and t["default_tier"] == "standard"
    assert t["tiers"]["standard"]["input_tokens_per_window"] == 8_000_000
    assert "priority" in t["limit_fields"]
    assert c.post("/v1/chat/completions", json=CHAT).status_code == 200  # keyless local
    d = c.get(API + "/dashboard").json()
    assert d["local"]["all"]["requests"] == 1 and d["totals"]["all"]["requests"] == 1
    assert d["keys"] == [] and d["cooldowns"] == 0 and d["queue"]["slots"] >= 1
    ev = c.get(API + "/usage/recent?limit=5").json()["events"]
    assert ev[0]["key_id"] is None and ev[0]["status"] == "ok"


def test_status_and_settings(stack):
    st, c = stack
    h = login(c)
    s = c.get(API + "/status?probe=0").json()
    assert s["local"]["v1_url"].endswith("/v1") and s["public"]["requires_api_key"] is True
    assert s["tunnel"]["enabled"] is False and s["backend"]["ok"] is None
    assert c.get(API + "/status").json()["backend"]["ok"] is True

    g = c.get(API + "/settings").json()
    assert g["backend"]["type"] == "ollama" and g["queue"]["max_per_key"] >= 1
    r = c.patch(API + "/settings", headers=h, json={"model": "other", "limits": {"window_hours": 3},
                                                    "server": {"local_keyless": False}})
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "other" and r.json()["limits"]["window_hours"] == 3
    assert st.config.server.local_keyless is False
    assert c.post("/v1/chat/completions", json=CHAT).status_code == 401
    err(c.patch(API + "/settings", headers=h, json={"limits": {"default_tier": "x"}}),
        400, "invalid_field")
    err(c.patch(API + "/settings", headers=h, json={"queue": 3}), 400, "invalid_field")
    err(c.patch(API + "/settings", headers=h, json={"nope": 1}), 400, "unknown_field")


def test_settings_without_config_file():
    st = build_state(parse_config(_raw()), store=Store(":memory:"))
    c = TestClient(create_app(state=st))
    h = login(c)
    err(c.patch(API + "/settings", headers=h, json={"model": "m"}), 409, "no_config_file")


def test_tunnel_toggle(stack):
    st, c = stack
    h = login(c)
    err(c.post(API + "/tunnel", json={"enabled": "yes"}, headers=h), 400, "invalid_field")
    t = c.post(API + "/tunnel", json={"enabled": True}, headers=h).json()["tunnel"]
    assert t["enabled"] and t["status"] == "ready" and t["remembered"] is True
    assert t["v1_url"] == f"https://fake-1.trycloudflare.com/{st.api_link.gate}/v1"
    t = c.post(API + "/tunnel", json={"enabled": False}, headers=h).json()["tunnel"]
    assert not t["enabled"] and t["remembered"] is False and t["v1_url"] is None


def test_workers(stack):
    _, c = stack
    h = login(c)
    assert c.get(API + "/workers").json()["workers"] == []
    err(c.post(API + "/workers", json={"name": ""}, headers=h), 400, "invalid_field")
    r = c.post(API + "/workers", json={"name": "gpu"}, headers=h)
    assert r.status_code == 201 and r.json()["registration_token"]
    w = r.json()["worker"]
    assert w["registered"] is False and w["online"] is False and w["keys"] == []
    r = c.delete(f"{API}/workers/{w['id']}", headers=h)
    assert r.json()["worker"]["revoked_at"]
    err(c.delete(f"{API}/workers/nope", headers=h), 404, "not_found")


def test_unknown_endpoint_and_public_surface(stack):
    st, c = stack
    login(c)
    err(c.get(API + "/nothing"), 404, "not_found")
    pub = TestClient(create_app(state=st, surface="public"), base_url="http://127.0.0.1:8782")
    assert pub.get(API + "/session").status_code == 404
    assert pub.get(f"/{st.api_link.gate}/admin/api/session").status_code == 404
    assert pub.post(f"/{st.api_link.gate}/v1/chat/completions", json=CHAT).status_code == 401


def test_static_types_ignore_system_mime_map(stack, monkeypatch):
    """A broken system map (Windows registry: .js -> text/plain) must not change the
    Content-Type: under nosniff the browser would refuse the scripts."""
    import mimetypes

    monkeypatch.setattr(mimetypes, "guess_type", lambda *a, **k: ("text/plain", None))
    _, c = stack
    for name, want in (("admin.js", "text/javascript"), ("app.css", "text/css")):
        r = c.get("/static/" + name)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith(want), (name, r.headers["content-type"])
        assert r.headers["x-content-type-options"] == "nosniff"
