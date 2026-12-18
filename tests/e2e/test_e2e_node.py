"""End to end: the boundaries of the node's two listeners.

- Through a fake cloudflared (connects from loopback, sends ``Cf-Connecting-Ip`` and a
  public ``Host``): every admin write route is absent on the public listener (with or
  without the gate); on the local listener any forwarding header is refused (even with
  a valid admin session and CSRF token).
- An ``encryption=required`` key is refused on plaintext ``/v1`` (403).
- A key over its window limit gets 429 with Retry-After; the admin API shows the cooldown.
- Rotating the API link: the old gate is 404 at once, existing keys work on the new one.
- The public listener has no admin page, login or cookies.
- The secret path (gate) never appears in server logs.
"""

from __future__ import annotations

import logging
import re

import aiohttp
import pytest

from llmop.auth import SESSION_COOKIE
from llmop.web import build_admin_router

from .harness import CSRF_HEADER, DEFAULT_REPLY, MODELS, OLLAMA_MODEL, ROOT_PASSWORD

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Every field filled with a value that would leave a trace if the write ran.
WRITE_BODY = {
    "name": "cf-attack", "password": ROOT_PASSWORD, "enabled": False, "change_host": True,
    "current_password": ROOT_PASSWORD, "new_password": "cf-attack-123", "model": "cf-attack",
    "interval_seconds": 3600, "encryption": "optional", "note": "cf-attack",
}
CHAT = {"model": "anything", "messages": [{"role": "user", "content": "你好"}]}


def _write_routes(state) -> set[tuple[str, str]]:
    out = set()
    for route in build_admin_router(state).routes:
        for method in getattr(route, "methods", None) or ():
            if method in WRITE_METHODS and "{path" not in route.path:
                out.add((method, route.path))
    return out


def _fill(path: str, ids: dict[str, str]) -> str:
    return re.sub(r"\{(\w+)(?::[^}]*)?\}", lambda m: ids.get(m.group(1), "x"), path)


def _side_effects(stack) -> dict:
    store = stack.state.store
    return {
        "workers": [(w.id, w.revoked_at, w.reg_expires_at) for w in store.list_workers()],
        "keys": [(k.id, k.name, k.revoked_at, k.disabled, k.encryption, k.note)
                 for k in store.list_api_keys(None, include_revoked=True)],
        "gate": stack.state.api_link.gate,
        "config": stack.config_path.read_text(encoding="utf-8"),
        "tunnel": store.kv_get("tunnel_enabled"),
    }


async def _send(http: aiohttp.ClientSession, method: str, url: str, *, cookie: str = "",
                csrf: str = "") -> aiohttp.ClientResponse:
    headers = {CSRF_HEADER: csrf} if csrf else {}
    if cookie:
        headers["Cookie"] = f"{SESSION_COOKIE}={cookie}"
    async with http.request(method, url, json=WRITE_BODY, headers=headers, allow_redirects=False) as resp:
        await resp.read()
        return resp


# ---------------------------------------------------------------------------
# fake cloudflared vs. the admin write routes
# ---------------------------------------------------------------------------


async def test_every_admin_write_route_is_refused_through_cloudflared(make_stack):
    stack = await make_stack(tunnels=True)
    state = stack.state
    writes = _write_routes(state)
    assert {("POST", "/admin/api/keys"), ("PATCH", "/admin/api/keys/{key_id}"),
            ("DELETE", "/admin/api/keys/{key_id}"), ("POST", "/admin/api/tunnel"),
            ("POST", "/admin/api/tunnel/rotate"), ("PATCH", "/admin/api/settings"),
            ("POST", "/admin/api/workers"), ("POST", "/admin/api/password")} <= writes
    ids = {"worker_id": stack.worker_id, "key_id": stack.client.api_key_id}
    before = _side_effects(stack)

    api_host = state.tunnel_ctl.manager.host
    ls = stack.cfg.listeners
    cf_local = await stack.start_cloudflared(ls.local, api_host)  # misconfigured: tunnel -> local
    cf_local_host = await stack.start_cloudflared(ls.local, f"127.0.0.1:{ls.local}")
    cf_api = await stack.start_cloudflared(ls.public, api_host)

    # The attacker holds a real admin session and CSRF token (e.g. a stolen cookie).
    sid, csrf = stack.console.session_id, stack.console.csrf
    assert sid and csrf

    for method, template in sorted(writes):
        path = _fill(template, ids)
        for cf in (cf_local, cf_local_host):
            resp = await _send(stack.http, method, cf.url + path, cookie=sid, csrf=csrf)
            assert resp.status == 403, (method, path, cf.public_host)
            assert "set-cookie" not in resp.headers
        for prefix in ("", f"/{stack.gate}"):
            resp = await _send(stack.http, method, cf_api.url + prefix + path, cookie=sid, csrf=csrf)
            assert resp.status in (404, 405), (method, prefix, path, resp.status)
            assert "set-cookie" not in resp.headers
    assert len(writes) >= 10

    assert _side_effects(stack) == before
    assert (await stack.console.call("GET", "/admin/api/session"))[1]["logged_in"] is True
    # Control: the same session straight from this computer can write.
    status, data = await stack.console.call("POST", "/admin/api/tunnel/rotate", {})
    assert status == 200, data
    assert stack.state.api_link.gate != before["gate"]


async def test_local_listener_refuses_forwarded_requests_even_for_reads(make_stack):
    stack = await make_stack()
    for headers in ({"Cf-Connecting-Ip": "203.0.113.7"}, {"X-Forwarded-For": "203.0.113.7"},
                    {"Forwarded": "for=203.0.113.7"}, {"Host": "evil.example"},
                    {"Origin": "https://evil.example"}):
        for method, path, body in (("GET", "/", None), ("GET", "/v1/models", None),
                                   ("POST", "/v1/chat/completions", CHAT),
                                   ("GET", "/admin/api/session", None),
                                   ("POST", "/admin/api/login", {"password": ROOT_PASSWORD})):
            async with stack.http.request(method, stack.local_url + path, json=body, headers=headers) as resp:
                assert resp.status == 403, (headers, path)
                assert "set-cookie" not in resp.headers
    assert stack.backends["ollama"].calls == []
    async with stack.http.post(stack.local_url + "/v1/chat/completions", json=CHAT) as resp:
        assert resp.status == 200
        assert (await resp.json())["model"] == OLLAMA_MODEL
    assert stack.backends["ollama"].paths == ["/api/chat"]  # Ollama chat: native API


# ---------------------------------------------------------------------------
# encryption=required keys cannot use plaintext
# ---------------------------------------------------------------------------


async def test_encryption_required_key_is_refused_on_plaintext_v1(make_stack):
    stack = await make_stack()
    key = stack.client.api_key
    for method, path, body in (("POST", "/v1/chat/completions", CHAT), ("GET", "/v1/models", None),
                               ("GET", "/v1/me", None)):
        status, data = await stack.plain(method, path, api_key=key, json_body=body)
        assert status == 403, (path, data)
        assert data["error"]["code"] == "encryption_required"
    assert stack.backends["ollama"].calls == []
    status, data, _ = await stack.chat(MODELS["ollama"])
    assert status == 200 and data["choices"][0]["message"]["content"] == DEFAULT_REPLY
    # Switched to optional on the admin page: plaintext /v1 works.
    status, data = await stack.console.call("PATCH", f"/admin/api/keys/{stack.client.api_key_id}",
                                            {"encryption": "optional"})
    assert status == 200, data
    status, data = await stack.plain("POST", "/v1/chat/completions", api_key=key, json_body=CHAT)
    assert status == 200, data
    assert data["model"] == OLLAMA_MODEL


# ---------------------------------------------------------------------------
# per-key limits and cooldown
# ---------------------------------------------------------------------------


async def test_key_over_its_limit_cools_down_and_the_admin_sees_it(make_stack):
    stack = await make_stack()
    record, key = await stack.console.create_key("agent", custom_limits={"requests_per_window": 2})
    for _ in range(2):
        status, data = await stack.plain("POST", "/v1/chat/completions", api_key=key, json_body=CHAT)
        assert status == 200, data
    async with stack.http.post(stack.tunnel_url + "/v1/chat/completions", json=CHAT,
                               headers={"Authorization": f"Bearer {key}"}) as resp:
        assert resp.status == 429
        assert int(resp.headers["Retry-After"]) > 0
        assert (await resp.json())["error"]["code"] == "rate_limit_exceeded"
    assert len(stack.backends["ollama"].calls) == 2
    status, me = await stack.plain("GET", "/v1/me", api_key=key)
    assert status == 200 and me["quota"]["cooldown"]["active"] is True

    status, data = await stack.console.call("GET", f"/admin/api/keys/{record['id']}")
    cd = data["key"]["quota"]["cooldown"]
    assert cd["active"] and cd["reason"] == "requests_per_window" and cd["retry_after"] > 0
    status, dash = await stack.console.call("GET", "/admin/api/dashboard")
    assert dash["cooldowns"] == 1
    (row,) = [k for k in dash["keys"] if k["key_id"] == record["id"]]
    assert row["quota"]["cooldown"]["active"] is True
    # Reset usage: the key works again at once.
    status, data = await stack.console.call("POST", f"/admin/api/keys/{record['id']}/reset-usage", {})
    assert status == 200, data
    status, data = await stack.plain("POST", "/v1/chat/completions", api_key=key, json_body=CHAT)
    assert status == 200, data


# ---------------------------------------------------------------------------
# rotating the API link
# ---------------------------------------------------------------------------


async def test_rotating_the_api_link(make_stack):
    stack = await make_stack(tunnels=True)
    state = stack.state
    _, plain_key = await stack.console.create_key("plain key")
    old_gate = stack.gate
    old_tunnel_url = stack.tunnel_url
    api_tunnel = state.tunnel_ctl.manager
    assert (await stack.plain("GET", "/v1/models", api_key=plain_key))[0] == 200
    assert (await stack.chat(MODELS["ollama"]))[0] == 200

    # 管理員在本機控制台按「更換 API 連結」（連主機名一起換）。
    status, data = await stack.console.call("POST", "/admin/api/tunnel/rotate", {"change_host": True})
    assert status == 200, data
    new_gate = stack.gate
    assert new_gate != old_gate
    assert data["host_changed"] is True
    assert data["tunnel"]["base_url"] == state.api_link.current_url()
    assert data["tunnel"]["base_url"].startswith(state.tunnel_ctl.manager.url + "/")

    # 舊 gate 立刻 404（預設沒有寬限期），不論明文、加密面或 worker 連線。
    for path in ("/v1/models", "/v1/chat/completions", "/e2e/v1/models", "/health"):
        status, _ = await stack.plain("GET", path, api_key=plain_key, base=old_tunnel_url)
        assert status == 404, path
    with pytest.raises(aiohttp.WSServerHandshakeError):
        async with stack.http.ws_connect(f"ws://127.0.0.1:{stack.relay.port}/{old_gate}/worker/ws"):
            pass
    # 釘選、gate 都還是舊的用戶端代理：連不到閘道，請求沒有送出。
    sent = len(stack.relay.posted_envelopes())
    status, _, _ = await stack.chat(MODELS["ollama"])
    assert status != 200
    assert len(stack.relay.posted_envelopes()) == sent

    # 既有的 key 在新 gate 照常可用：明文的、加密的（用戶端只要更新 gateway_url）。
    status, data = await stack.plain("POST", "/v1/chat/completions", api_key=plain_key, json_body=CHAT)
    assert status == 200, data
    new_proxy = await stack.start_proxy(gateway_url=stack.tunnel_url)
    status, data, _ = await stack.chat(MODELS["ollama"], proxy_url=new_proxy)
    assert status == 200 and data["choices"][0]["message"]["content"] == DEFAULT_REPLY

    # The tunnel was replaced (new host); the admin page is untouched.
    assert state.tunnel_ctl.manager is not api_tunnel and api_tunnel.stops == 1
    assert (await stack.console.status())["tunnel"]["base_url"] == state.api_link.current_url()
    # The audit log has only hashes, not the gate itself.
    (entry,) = [e for e in state.api_link.audit_entries() if e["reason"] == "admin page"]
    assert entry["change_host"] is True
    assert old_gate not in str(state.api_link.audit_entries())


# ---------------------------------------------------------------------------
# the public listener
# ---------------------------------------------------------------------------


async def test_public_api_has_no_admin_login_or_cookies(make_stack):
    stack = await make_stack(tunnels=True)
    key = stack.client.api_key
    cf_api = await stack.start_cloudflared(stack.cfg.listeners.public, stack.state.tunnel_ctl.manager.host)
    auth = {"Authorization": f"Bearer {key}"}
    responses = []
    for prefix in ("", f"/{stack.gate}"):
        for method, path, body in (("GET", "/", None), ("GET", "/admin/api/session", None),
                                   ("POST", "/admin/api/login", {"password": ROOT_PASSWORD}),
                                   ("GET", "/admin/api/status", None), ("GET", "/static/admin.js", None)):
            async with stack.http.request(method, cf_api.url + prefix + path, json=body,
                                          allow_redirects=False) as resp:
                responses.append(resp)
                assert resp.status in (404, 405), (method, prefix + path, resp.status)
    async with stack.http.get(cf_api.url + f"/{stack.gate}/e2e/v1/models", headers=auth) as resp:
        responses.append(resp)
        assert resp.status == 200
    async with stack.http.get(cf_api.url + f"/{stack.gate}/health") as resp:
        responses.append(resp)
        assert resp.status == 200
    for resp in responses:
        assert "set-cookie" not in resp.headers


# ---------------------------------------------------------------------------
# gate 不進紀錄
# ---------------------------------------------------------------------------


class _Collect(logging.Filter):
    """收集紀錄（掛在 logger 上的 filter：uvicorn 每次建立 Config 都會以 dictConfig 換掉 handler，
    但不會拿掉 filter）。訊息在最後才組出來，所以看到的是所有 filter（包括節點的遮蔽）處理後的結果，
    也就是 handler 真正寫出去的內容。"""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def filter(self, record: logging.LogRecord) -> bool:
        self.records.append(record)
        return True

    @property
    def lines(self) -> list[str]:
        return [r.getMessage() for r in self.records]


async def test_gate_never_appears_in_server_logs(make_stack):
    """uvicorn 對每一條 WebSocket 連線記一行 ``"WebSocket <路徑>" [accepted]``（不受 access_log 控制）；
    public-api 上的路徑第一段就是 gate，必須遮蔽。"""
    collect = _Collect()
    names = ("uvicorn", "uvicorn.error", "uvicorn.access", "llmop", "llmop.secure.api", "llmop.secure.hub",
             "llmop.secure.worker_ws", "llmop.node", "llmop.access", "llmop.worker.link")
    loggers = [logging.getLogger(name) for name in names]
    for lg in loggers:
        lg.addFilter(collect)
    try:
        stack = await make_stack()  # worker 經過隧道連到 /<gate>/worker/ws
        gate = stack.gate
        # 也試一個錯的 gate（會被拒絕，但同樣不該把路徑原樣寫進紀錄）。
        with pytest.raises(aiohttp.WSServerHandshakeError):
            async with stack.http.ws_connect(f"ws://127.0.0.1:{stack.relay.port}/wrong-{gate[:8]}/worker/ws"):
                pass
        assert (await stack.chat(MODELS["ollama"]))[0] == 200
        await stack.restart_node()  # 重新啟動時的訊息也算
        await stack.wait_online(True)
    finally:
        for lg in loggers:
            lg.removeFilter(collect)
    text = "\n".join(collect.lines)
    assert "[accepted]" in text  # 對照組：uvicorn 的 WebSocket 紀錄確實收進來了
    assert "/***/worker/ws" in text
    assert gate not in text
    assert f"wrong-{gate[:8]}" not in text
