"""T-R: the two listeners of the node, attacked from the outside.

Covered: CSRF, auth bypass, flooding (body limits), DNS rebinding / Host, exposure
of the admin surface through the tunnel, clickjacking, unsafe parsing (deep JSON),
API key never opens the admin API, error leakage, login throttling.
"""

from __future__ import annotations

import pytest

from llmop.netguard import FORWARD_HEADERS

from .conftest import CHAT, SIG, login

pytestmark = pytest.mark.asyncio

BIG = 4 * 1024 * 1024 + 10
DEEP = b"[" * 100_000 + b"]" * 100_000

ADMIN_WRITES = [
    ("POST", "/admin/api/keys", {"name": "x"}),
    ("PATCH", "/admin/api/keys/key_x", {"enabled": False}),
    ("DELETE", "/admin/api/keys/key_x", None),
    ("POST", "/admin/api/tunnel", {"enabled": True}),
    ("POST", "/admin/api/tunnel/rotate", {}),
    ("PATCH", "/admin/api/settings", {"model": "x"}),
    ("POST", "/admin/api/workers", {"name": "w"}),
    ("POST", "/admin/api/password", {"current_password": "a", "new_password": "b"}),
]


# --------------------------------------------------------------------------- is_local
@pytest.mark.parametrize("header", FORWARD_HEADERS)
async def test_local_listener_refuses_every_forwarding_header(sec, header):
    """cloudflared connects from 127.0.0.1: any forwarding header => not local."""
    csrf = await login(sec.local)
    h = {header: "203.0.113.9", "X-CSRF-Token": csrf}
    assert (await sec.local.get("/admin/api/status", headers=h)).status_code == 403
    assert (await sec.local.post("/admin/api/keys", json={"name": "x"}, headers=h)).status_code == 403
    assert (await sec.local.post("/v1/chat/completions", json=CHAT, headers=h)).status_code == 403
    assert (await sec.local.post("/admin/api/login", json={"password": "x"},
                                 headers={header: "1.2.3.4"})).status_code == 403


async def test_local_listener_dns_rebinding_and_cross_origin(sec):
    for headers in ({"Host": "evil.example:18781"}, {"Host": "127.0.0.1:9999"},
                    {"Host": "localhost.evil.example"}, {"Origin": "http://evil.example"},
                    {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
        r = await sec.local.post("/v1/chat/completions", json=CHAT, headers=headers)
        assert r.status_code == 403, headers
    assert (await sec.local.get("/", headers={"Host": "localhost:18781"})).status_code == 200


# --------------------------------------------------------------------------- tunnel surface
async def test_admin_surface_never_reaches_the_public_listener(sec):
    """The public listener (the one the tunnel points at) has no admin page or API,
    with or without the gate, with or without a session."""
    csrf = await login(sec.local)
    sid = sec.local.cookies.get("llmop_admin")
    for client in (sec.api, sec.api_root):
        client.cookies.set("llmop_admin", sid)
        for path in ("/", "/admin/api/session", "/admin/api/status", "/admin/api/keys",
                     "/admin/api/settings", "/static/admin.js"):
            r = await client.get(path, headers={"X-CSRF-Token": csrf})
            assert r.status_code == 404, (client.base_url, path)
            assert "set-cookie" not in r.headers
        for method, path, body in ADMIN_WRITES:
            r = await client.request(method, path, json=body, headers={"X-CSRF-Token": csrf})
            assert r.status_code in (404, 405), (method, path, r.status_code)
    assert sec.state.store.list_api_keys() == []


async def test_public_api_always_needs_a_key(sec):
    for path in ("/v1/models", "/v1/me"):
        assert (await sec.api.get(path)).status_code == 401
    assert (await sec.api.post("/v1/chat/completions", json=CHAT)).status_code == 401


async def test_public_api_gate_host_and_body_limits(sec):
    key, _ = sec.state.store.create_api_key(name="k")
    auth = {"Authorization": f"Bearer {key}"}
    assert (await sec.api_root.get("/v1/models", headers=auth)).status_code == 404
    assert (await sec.api_root.get("/" + "A" * 43 + "/v1/models", headers=auth)).status_code == 404
    assert (await sec.api.get("/v1/models", headers=auth)).status_code == 200
    assert (await sec.api.get("/v1/models", headers={**auth, "Host": "evil.example"})).status_code == 421
    r = await sec.api.post("/v1/chat/completions", content=b"x" * BIG,
                           headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 413

    async def chunks():
        for _ in range(5):
            yield b"x" * (1024 * 1024)

    r = await sec.api.post("/v1/chat/completions", content=chunks(),
                           headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 413
    r = await sec.api.post("/e2e/v1/chat/completions", content=b"x" * (16 * 1024 * 1024 + 1),
                           headers=auth)
    assert r.status_code == 413


async def test_public_api_v1_refuses_encryption_required_and_disabled_keys(sec):
    key, rec = sec.state.store.create_api_key(name="enc", encryption="required", sig_public_key=SIG)
    r = await sec.api.post("/v1/chat/completions", json=CHAT, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "encryption_required"
    r = await sec.api.get("/v1/models", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 403
    key2, rec2 = sec.state.store.create_api_key(name="off", disabled=True)
    r = await sec.api.post("/v1/chat/completions", json=CHAT, headers={"Authorization": f"Bearer {key2}"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "key_disabled"


async def test_api_key_never_opens_the_admin_api(sec):
    key, _ = sec.state.store.create_api_key(name="k")
    r = await sec.local.get("/admin/api/keys", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "not_logged_in"


async def test_deep_json_is_400_not_500(sec):
    key, _ = sec.state.store.create_api_key(name="k")
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    r = await sec.api.post("/v1/chat/completions", content=DEEP, headers=h)
    assert r.status_code == 400, r.text
    r = await sec.api.post("/e2e/v1/chat/completions", content=DEEP, headers=h)
    assert r.status_code == 400, r.text
    r = await sec.local.post("/admin/api/login", content=DEEP,
                             headers={"Content-Type": "application/json"})
    assert r.status_code in (400, 413), r.text


async def test_backend_error_text_never_reaches_a_public_client(sec, fake_net):
    key, _ = sec.state.store.create_api_key(name="k")
    fake_net.ollama.fail = (500, {"error": {"message": "boom at http://10.0.0.5/admin C:\\secret\\x"}})
    r = await sec.api.post("/v1/chat/completions", json=CHAT, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code >= 500
    assert "10.0.0.5" not in r.text and "secret" not in r.text and "ollama" not in r.text.lower()
    fake_net.ollama.fail = None
    fake_net.ollama.down = True
    r = await sec.api.post("/v1/chat/completions", json=CHAT, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code >= 500 and "ollama.test" not in r.text


# --------------------------------------------------------------------------- admin API
async def test_admin_writes_need_csrf_and_json(sec):
    csrf = await login(sec.local)
    r = await sec.local.post("/admin/api/keys", json={"name": "a"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    r = await sec.local.post("/admin/api/keys", json={"name": "a"}, headers={"X-CSRF-Token": "nope"})
    assert r.status_code == 403
    r = await sec.local.post("/admin/api/keys", content=b'{"name":"b"}',
                             headers={"X-CSRF-Token": csrf, "Content-Type": "text/plain"})
    assert r.status_code == 415
    r = await sec.local.post("/admin/api/keys", json={"name": "a"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 201


async def test_admin_api_needs_a_session(sec):
    for path in ("/admin/api/status", "/admin/api/keys", "/admin/api/dashboard",
                 "/admin/api/settings", "/admin/api/tiers"):
        r = await sec.local.get(path)
        assert r.status_code == 401, path
        assert r.json()["error"]["code"] == "not_logged_in"


async def test_clickjacking_and_csp_headers(sec):
    for path in ("/", "/static/admin.js"):
        r = await sec.local.get(path)
        assert r.status_code == 200
        assert r.headers["X-Frame-Options"] == "DENY"
        csp = r.headers["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in csp and "script-src 'self'" in csp
        assert "script-src 'self' 'unsafe-inline'" not in csp
        assert r.headers["Referrer-Policy"] == "no-referrer"


async def test_static_path_traversal(sec):
    for name in ("..%2fconfig.yaml", "../../app.py", "%2e%2e/%2e%2e/secret", "admin.js/../../x.py",
                 "..\\..\\app.py"):
        r = await sec.local.get("/static/" + name)
        assert r.status_code == 404, name
    assert (await sec.local.get("/static/app.css")).status_code == 200


async def test_login_is_throttled(sec):
    for _ in range(10):
        r = await sec.local.post("/admin/api/login", json={"password": "' OR '1'='1"})
        assert r.status_code == 401
    r = await sec.local.post("/admin/api/login", json={"password": "x"})
    assert r.status_code == 429 and "Retry-After" in r.headers
