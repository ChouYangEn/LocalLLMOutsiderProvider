"""SDK 的單元測試：錯誤分類（假的 HTTP）、設定檔、權限、命令列、import 不載入伺服器套件。不開任何埠。"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys

import httpx
import pytest

from llmop import crypto, paths
from llmop.client import cli as client_cli
from llmop.protocol import b64u_decode, b64u_encode
from llmop.sdk import AsyncClient, Client, SdkError, add_plain, list_profiles, set_link
from llmop.sdk import add_key as sdk_add_key
from llmop.sdk import cli as sdk_cli
from llmop.sdk import profiles as store
from llmop.sdk.errors import KIND_HINTS, kind_for
from llmop.sdk.perms import check_private

LINK = "https://api.example.test/gate-0123456789"
KEY = "sk-llop-" + "x" * 40
CHAT_OK = {"id": "c1", "object": "chat.completion",
           "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}]}


def _client(handler, home) -> Client:
    add_plain(LINK, KEY, profile="t", home=home)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return Client.from_profile("t", home=home, http=http)


def _err(status: int, code: str | None, *, headers=None, text: str | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if text is not None:
            return httpx.Response(status, text=text, headers=headers)
        return httpx.Response(status, json={"error": {"message": "m", "type": "x", "code": code}}, headers=headers)
    return handler


@pytest.mark.parametrize(("status", "code", "kind"), [
    (401, None, "auth"),
    (401, "key_expired", "auth"),
    (401, "key_revoked", "auth"),
    (401, "key_exhausted", "quota"),
    (429, "insufficient_quota", "quota"),
    (429, "queue_wait", "rate"),
    (429, "rate_limit_exceeded", "rate"),
    (429, "tokens_limit_exceeded", "rate"),
    (403, "key_disabled", "auth"),
    (403, "encryption_required", "bad_request"),
    (404, "model_not_found", "bad_request"),
    (400, "invalid_json", "bad_request"),
    (503, "queue_full", "server"),
    (500, "internal_error", "server"),
])
def test_plain_errors_are_classified(tmp_path, status, code, kind):
    with _client(_err(status, code, headers={"Retry-After": "12"}), tmp_path) as c:
        with pytest.raises(SdkError) as exc:
            c.chat({"messages": [{"role": "user", "content": "x"}]})
    assert exc.value.kind_hint == kind
    assert exc.value.status == status
    assert exc.value.retry_after == 12.0
    assert exc.value.code == (code or "invalid_api_key")


@pytest.mark.parametrize(("status", "text", "kind"), [
    (404, "Not Found", "link_changed"),
    (530, "<html>error 1033</html>", "offline"),
    (502, "<html>bad gateway</html>", "offline"),
    (524, "<html>a timeout occurred</html>", "timeout"),
])
def test_non_json_responses(tmp_path, status, text, kind):
    with _client(_err(status, None, text=text), tmp_path) as c:
        with pytest.raises(SdkError) as exc:
            c.chat({"messages": []})
    assert exc.value.kind_hint == kind
    if kind == "link_changed":
        assert exc.value.message.startswith("API 連結已更換，請向服務提供者拿新連結")


def test_network_errors(tmp_path):
    def refuse(request):
        raise httpx.ConnectError("refused")

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with _client(refuse, tmp_path) as c, pytest.raises(SdkError) as exc:
        c.models()
    assert exc.value.kind_hint == "offline" and exc.value.status is None
    with _client(slow, tmp_path / "b") as c, pytest.raises(SdkError) as exc:
        c.models()
    assert exc.value.kind_hint == "timeout"


def test_key_limit_codes_by_code_not_status():
    # 伺服器的每把 key 限制（quota.py）：碼優先於 HTTP 狀態
    assert kind_for("key_disabled", 403) == "auth"        # 只看狀態會變成 bad_request
    assert kind_for("key_disabled", None) == "auth"
    assert kind_for("tokens_limit_exceeded", 429) == "rate"
    assert kind_for("rate_limit_exceeded", 429) == "rate"
    assert kind_for("", 403) == "bad_request"             # 沒有碼的 403 照舊


def test_tokens_limit_reply_keeps_retry_after_only(tmp_path):
    # 伺服器的 429 帶 Retry-After 與 x-ratelimit-*；SdkError 只取 Retry-After（其他標頭不帶，見 SDK.md 第 4 節）
    headers = {"Retry-After": "1260", "x-ratelimit-limit-tokens": "8000000",
               "x-ratelimit-remaining-tokens": "0"}

    def handler(request):
        return httpx.Response(429, headers=headers, json={"error": {
            "message": "Token limit for this key reached.", "type": "rate_limit_error",
            "param": None, "code": "tokens_limit_exceeded"}})

    with _client(handler, tmp_path) as c, pytest.raises(SdkError) as exc:
        c.chat({"messages": [{"role": "user", "content": "x"}]})
    err = exc.value
    assert (err.code, err.kind_hint, err.status, err.retry_after) == ("tokens_limit_exceeded", "rate", 429, 1260.0)
    assert not hasattr(err, "headers")


def test_revoked_profile_points_to_prepare_add(tmp_path):
    add_plain(LINK, KEY, profile="t", home=tmp_path)
    store.update(store.load("t", home=tmp_path), status="revoked")
    with Client.from_profile("t", home=tmp_path) as c, pytest.raises(SdkError) as exc:
        c.chat({"messages": []})
    assert exc.value.code == "key_revoked" and exc.value.kind_hint == "auth"
    assert "enroll" not in exc.value.message
    assert "add-plain" in exc.value.message and "管理員" in exc.value.message


def test_kind_for_fallbacks():
    assert kind_for("bad_signature", 403) == "trust"
    assert kind_for("decrypt_failed", 400) == "trust"
    assert kind_for("", 418) == "bad_request"
    assert kind_for("", None) == "unknown"
    assert SdkError("x", kind_hint="nonsense").kind_hint == "unknown"
    assert set(KIND_HINTS) == {"quota", "auth", "rate", "link_changed", "offline", "timeout", "trust",
                               "bad_request", "server", "unknown"}


def test_plain_chat_sends_key_and_returns_completion(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_OK)

    with _client(handler, tmp_path) as c:
        out = c.chat({"messages": [{"role": "user", "content": "x"}], "temperature": 0.1}, max_tokens=7)
    assert out == CHAT_OK
    assert seen["url"] == LINK + "/v1/chat/completions"
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"]["max_tokens"] == 7 and seen["body"]["stream"] is False
    assert seen["body"]["temperature"] == 0.1


def test_chat_rejects_stream_and_bad_tokens(tmp_path):
    with _client(_err(500, None), tmp_path) as c:
        with pytest.raises(SdkError, match="串流"):
            c.chat({"messages": [], "stream": True})
        with pytest.raises(SdkError):
            c.chat({"messages": []}, max_tokens=0)
        with pytest.raises(SdkError) as exc:
            c.chat({"messages": []}, transport="e2e")
        assert exc.value.kind_hint == "trust"


def test_async_client_wraps_sync(tmp_path):
    add_plain(LINK, KEY, profile="a", home=tmp_path)
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=CHAT_OK)))

    async def go():
        async with AsyncClient.from_profile("a", home=tmp_path, http=http) as ac:
            assert ac.transport == "plain"
            return await ac.chat({"messages": []})

    assert asyncio.run(go()) == CHAT_OK


# --- 設定檔 ---------------------------------------------------------------


def test_profile_names_and_urls(tmp_path):
    for bad in ("", "../x", "a/b", "a.b", "-x", "x" * 65):
        with pytest.raises(SdkError):
            add_plain(LINK, KEY, profile=bad, home=tmp_path)
    with pytest.raises(SdkError):
        add_plain("http://api.example.test/g", KEY, profile="p", home=tmp_path)  # 非 loopback 的 http
    with pytest.raises(SdkError):
        add_plain(LINK + "?q=1", KEY, profile="p", home=tmp_path)
    with pytest.raises(SdkError):
        add_plain(LINK, "not-a-key", profile="p", home=tmp_path)
    add_plain("http://127.0.0.1:8782/g", KEY, profile="p", home=tmp_path)  # loopback 可以 http
    with pytest.raises(SdkError) as exc:
        add_plain(LINK, KEY, profile="p", home=tmp_path)
    assert exc.value.code == "profile_exists"


def test_profile_exists_message_depends_on_status(tmp_path):
    # 已完成的設定檔：建議換名稱或 forget（並提醒會刪簽章私鑰）
    add_plain(LINK, KEY, profile="done", home=tmp_path)
    with pytest.raises(SdkError) as exc:
        add_plain(LINK, KEY, profile="done", home=tmp_path)
    assert exc.value.code == "profile_exists"
    assert "已經存在，而且可用" in exc.value.message
    assert "換個名稱" in exc.value.message and "llmop client forget --yes --profile done" in exc.value.message
    assert "pin" not in exc.value.message

    # 上一次 add 在核對指紋時失敗：設定檔已存下但 incomplete → 建議 pin，不建議 forget 重來
    prof = store.new_profile("half", home=tmp_path, api_link=LINK, api_key=KEY, encryption="required",
                             status="incomplete", transport="auto")
    store.save(prof)
    from llmop.sdk import keys as keyfile
    keyfile.ensure(prof.signing_key_path)
    with pytest.raises(SdkError) as exc:
        sdk_add_key(LINK, KEY, profile="half", worker_fingerprint="f" * 22, home=tmp_path)
    msg = exc.value.message
    assert exc.value.code == "profile_exists"
    assert "llmop client pin --profile half --fingerprint" in msg
    assert "簽章私鑰" in msg and "不要用 forget" in msg
    assert prof.signing_key_path.exists()  # 只是報錯，什麼都沒刪
    # 訊息裡的指令真的存在
    assert "pin" in sdk_cli.COMMANDS and "forget" in sdk_cli.COMMANDS
    _assert_commands_parse(msg)


def _assert_commands_parse(message: str) -> list[list[str]]:
    """訊息裡每一段 ``llmop client <命令> …`` 都要是真的命令、真的參數（<…> 佔位換成假值後 argparse 接受）。"""
    import re

    found = []
    for m in re.finditer(r"llmop client ([a-z-]+(?: [A-Za-z0-9_<>=./-]+)*)", message):
        argv = [("x" if t.startswith("<") else t) for t in m.group(1).split(" ")]
        assert argv[0] in sdk_cli.COMMANDS, argv
        try:
            client_cli._parser().parse_args(argv)
        except SystemExit:  # argparse 不認得的參數
            pytest.fail(f"訊息裡的指令不存在或參數不對：{m.group(0)}")
        found.append(argv)
    assert found, message
    return found


def test_profile_exists_ready_with_signing_key_does_not_push_forget(tmp_path):
    """add --test 在簽章那一步失敗（bad_signature）時設定檔已經是 ready：再 add 一次的訊息
    要先說「已經存在而且可用」，補救是請管理員換綁，不是 forget；forget 要寫明會刪簽章私鑰。"""
    from llmop.sdk import keys as keyfile
    from llmop.sdk import prepare_key

    worker_pub = b64u_encode(crypto.public_raw(crypto.generate_worker_key()))
    kid = crypto.worker_key_id(b64u_decode(worker_pub))
    prof = store.new_profile("mine", home=tmp_path, api_link=LINK, api_key=KEY, encryption="required",
                             status="ready", transport="auto", pinned_workers=(store.PinnedWorker(kid, worker_pub),))
    store.save(prof)
    key, _ = keyfile.ensure(prof.signing_key_path)
    with pytest.raises(SdkError) as exc:
        sdk_add_key(LINK, KEY, profile="mine", worker_fingerprint=kid, test=True, home=tmp_path)
    msg = exc.value.message
    assert exc.value.code == "profile_exists"
    assert msg.startswith("設定檔「mine」已經存在，而且可用")
    assert "bad_signature" in msg and "不要 forget" in msg and "換成 llmop client prepare --profile mine" in msg
    assert "不會換掉金鑰" in msg  # prepare 冪等
    assert "換個名稱" in msg
    assert "llmop client forget --yes --profile mine：它會連簽章私鑰一起刪" in msg and "作廢" in msg
    argvs = _assert_commands_parse(msg)
    assert {a[0] for a in argvs} == {"self-check", "prepare", "forget"}
    assert prof.signing_key_path.exists()  # 只是報錯，什麼都沒刪
    # 訊息說 prepare 不會換掉金鑰：真的如此
    public_key, _sig_id, created = prepare_key("mine", home=tmp_path)
    assert not created and public_key == keyfile.key_info(key)[0]


# --- self-check 的「簽章請求」（假的 HTTP；真的閘道見 test_sdk_flow） -------------------


def _e2e_client(tmp_path, signed_reply):
    """一個 ready 的加密設定檔＋假閘道：/e2e/v1/models 公布已釘選的解密端、明文被拒、
    第一筆 POST（self-check 的「沒有簽章的請求」）回 bad_signature，之後的 POST 交給 signed_reply。"""
    from llmop.sdk import keys as keyfile

    worker_pub = b64u_encode(crypto.public_raw(crypto.generate_worker_key()))
    kid = crypto.worker_key_id(b64u_decode(worker_pub))
    prof = store.new_profile("e", home=tmp_path, api_link=LINK, api_key=KEY, encryption="required",
                             status="ready", transport="auto", pinned_workers=(store.PinnedWorker(kid, worker_pub),))
    store.save(prof)
    key, _ = keyfile.ensure(prof.signing_key_path)
    posts = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/health"):
            return httpx.Response(200, json={"ok": True})
        if path.endswith("/e2e/v1/models"):
            return httpx.Response(200, json={"data": [
                {"id": "m1", "owned_by": "x", "llmop": {"key_id": kid, "public_key": worker_pub}}]})
        if path.endswith("/v1/models"):
            return httpx.Response(403, json={"error": {"code": "encryption_required", "message": "m"}})
        if path.endswith("/e2e/v1/chat/completions"):
            posts.append(json.loads(request.content))
            if len(posts) == 1:
                return httpx.Response(403, json={"error": {"code": "bad_signature", "message": "m"}})
            return signed_reply(request)
        return httpx.Response(404, json={"error": {"code": "not_found", "message": "m"}})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return Client.from_profile("e", home=tmp_path, http=http), posts, keyfile.key_info(key)[1]


def _signed_item(checks):
    from llmop.sdk.client import SIGNED_CHECK_ITEM

    hits = [c for c in checks if c[0] == SIGNED_CHECK_ITEM]
    assert len(hits) <= 1
    return hits[0] if hits else None


def test_self_check_signed_request_reports_bad_signature(tmp_path):
    def wrong_binding(request):
        return httpx.Response(403, json={"error": {"code": "bad_signature",
                                                   "message": "簽章公鑰與標頭的 sig_key_id 不符"}})

    client, posts, sig_id = _e2e_client(tmp_path, wrong_binding)
    with client:
        # 唯讀檢查（預設）抓不到：全部通過、沒送簽章請求
        quiet = client.self_check()
        assert all(ok for _i, ok, _n in quiet), quiet
        assert _signed_item(quiet) is None and len(posts) == 1
        checks = client._self_check(fix=False, send=True)
    item, ok, note = _signed_item(checks)
    assert not ok
    assert "管理頁綁的簽章公鑰，跟這台電腦的簽章金鑰不同" in note
    assert "「API Keys」頁→這把 key→「使用者的簽章公鑰」" in note
    assert "llmop client prepare --profile e" in note and sig_id in note
    _assert_commands_parse(note)
    # 用的是真的簽章金鑰（不是 self-check 拿來測「沒簽章」的那把隨機金鑰）、只要 1 個 token
    from llmop.protocol import Envelope
    header = Envelope.from_json(posts[-1]).header
    assert header.sig_key_id == sig_id and header.max_tokens == 1


@pytest.mark.parametrize(("status", "code", "kind"), [
    (429, "quota_exceeded", "quota"),
    (401, "key_expired", "auth"),
    (429, "queue_wait", "rate"),
])
def test_self_check_signed_request_other_errors(tmp_path, status, code, kind):
    client, _posts, sig_id = _e2e_client(
        tmp_path, lambda r: httpx.Response(status, json={"error": {"code": code, "message": "m"}}))
    with client:
        _item, ok, note = _signed_item(client._self_check(fix=False, send=True))
    assert not ok and note.startswith(f"{kind}: {code}（") and sig_id not in note
    assert "簽章公鑰" not in note  # 不是簽章的問題，不要叫人去換綁


def test_self_check_signed_request_no_decryptor_online(tmp_path):
    client, posts, _ = _e2e_client(tmp_path, lambda r: httpx.Response(500))
    with client:
        client._pinned_models = lambda: []  # 已釘選的解密端都不在線
        _item, ok, note = _signed_item(client._self_check(fix=False, send=True))
    assert not ok and note.startswith("offline: model_unavailable")
    assert posts == []  # 沒有解密端就不送


def test_self_check_signed_request_empty_reply_passes(tmp_path, monkeypatch):
    """思考型模型只給 1 個 token：回空白、finish_reason=length，簽章其實過了 → 通過。"""
    client, _posts, _ = _e2e_client(tmp_path, lambda r: httpx.Response(500))
    seen = {}

    def fake_chat(body, **kw):  # 閘道與解密端驗過簽章、模型沒回字
        seen.update(kw)
        return {"choices": [{"index": 0, "message": {"role": "assistant", "content": ""},
                             "finish_reason": "length"}]}

    monkeypatch.setattr(client, "chat", fake_chat)
    with client:
        _item, ok, note = _signed_item(client._self_check(fix=False, send=True))
    assert ok and "模型沒回字" in note
    assert seen["max_tokens"] == 1 and seen["transport"] == "e2e"


def test_public_self_check_signature_is_unchanged():
    """公開介面凍結：Client.self_check／AsyncClient.self_check 仍然只有 fix，維持唯讀。"""
    import inspect

    params = inspect.signature(Client.self_check).parameters
    assert list(params) == ["self", "fix"] and params["fix"].default is False


def test_self_check_send_ignored_for_plain(tmp_path):
    def handler(request):
        if request.url.path.endswith("/chat/completions"):
            raise AssertionError("明文設定檔的 self-check 不該送對話")
        return httpx.Response(200, json={"data": []})

    with _client(handler, tmp_path) as c:
        assert _signed_item(c._self_check(fix=False, send=True)) is None


def test_cli_self_check_sends_by_default_for_e2e_only(sdk_home, monkeypatch, capsys):
    calls = []

    def fake_self_check(self, *, fix, send):
        calls.append(send)
        return [("x", True, "")]

    monkeypatch.setattr(Client, "_self_check", fake_self_check)
    monkeypatch.setattr(sdk_cli.getpass, "getpass", lambda prompt="": KEY)
    assert client_cli.main(["add-plain", "--api-link", LINK, "--profile", "p"]) == 0
    capsys.readouterr()
    assert client_cli.main(["self-check", "--profile", "p"]) == 0
    assert calls == [False] and "1 token" not in capsys.readouterr().out  # 明文：不送、不提
    monkeypatch.setattr(Client, "transport", property(lambda self: "e2e"))
    assert client_cli.main(["self-check", "--profile", "p"]) == 0
    out = capsys.readouterr().out
    assert calls == [False, True]
    assert out.startswith("這一步會送出一個 1 token 的請求") and "--no-send" in out
    assert client_cli.main(["self-check", "--profile", "p", "--no-send"]) == 0
    assert calls == [False, True, False] and "1 token" not in capsys.readouterr().out


def test_admin_page_22_char_hint_names_both_ids():
    """管理頁：貼了 22 個字元（解密端指紋或簽章金鑰 ID 都是這個長度）時，兩種都要講到。"""
    from pathlib import Path

    page = (Path(__file__).resolve().parents[2] / "src" / "llmop" / "web" / "static" / "page-keys.js")
    text = page.read_text(encoding="utf-8")
    line = next(t for t in text.splitlines() if "v.length === 22" in t)
    assert "指紋或簽章金鑰 ID（22 個字元）" in line and "不是簽章公鑰（43 個字元）" in line
    assert "請貼 llmop client prepare 印出的 public_key" in line
    # 其他提示不變
    assert 'v.startsWith("llmop_reg_")' in text and 'v.startsWith("sk-llop-")' in text
    assert "簽章公鑰是 43 個英數字" in text


def test_add_key_test_request_uses_enough_tokens(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json=CHAT_OK)
        return httpx.Response(404, json={"error": {"message": "m", "type": "x", "code": "not_found"}})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    result = sdk_add_key(LINK, KEY, profile="t", encryption="optional", test=True, home=tmp_path, http=http)
    assert result.test_reply == "hi"
    assert seen["body"]["max_tokens"] >= 256  # 16 讓思考型模型回空白


def test_cli_add_empty_test_reply_is_not_failure(sdk_home, monkeypatch, capsys):
    from llmop.sdk.client import EnrollResult
    monkeypatch.setattr(sdk_cli.getpass, "getpass", lambda prompt="": KEY)
    monkeypatch.setattr(sdk_cli, "add_key", lambda *a, **kw: EnrollResult(
        profile="t", transport="plain", status="ready", key_record_id="", key_display="sk-llop-…xxxx",
        sig_key_id="", signing_key_created=False, pinned=(), api_link_display="https://api.example.test/…",
        test_reply=""))
    assert client_cli.main(["add", "--api-link", LINK, "--encryption", "optional", "--test",
                            "--profile", "t"]) == 0
    out = capsys.readouterr().out
    assert "連上了，但模型這次沒回出字" in out and "不是錯誤" in out


def test_profile_round_trip_and_permissions(tmp_path):
    p = add_plain(LINK, KEY, profile="work", home=tmp_path, max_tokens=512)
    assert list_profiles(home=tmp_path) == ["work"]
    loaded = store.load("work", home=tmp_path)
    assert (loaded.api_link, loaded.api_key, loaded.transport, loaded.default_max_tokens) == (LINK, KEY, "plain", 512)
    assert KEY not in repr(loaded)
    ok, note = check_private(p.config_path)
    assert ok, note
    set_link("https://api.example.test/new-gate", profile="work", home=tmp_path)
    assert store.load("work", home=tmp_path).api_link == "https://api.example.test/new-gate"
    assert check_private(p.config_path)[0]  # 原子替換後權限仍然收緊
    assert store.mask_link(LINK) == "https://api.example.test/…"


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL")
def test_windows_acl_has_only_current_user(tmp_path):
    p = add_plain(LINK, KEY, profile="acl", home=tmp_path)
    out = subprocess.run(["icacls", str(p.config_path)], capture_output=True).stdout.decode("mbcs", "replace")
    aces = [line for line in out.replace(str(p.config_path), "").splitlines() if ":(" in line]
    assert len(aces) == 1, out


def test_legacy_config_is_default_profile(tmp_path):
    worker_pub = b64u_encode(crypto.public_raw(crypto.generate_worker_key()))
    legacy = tmp_path / "client"
    legacy.mkdir(parents=True)
    paths.write_json(legacy / "config.json", {"gateway_url": LINK, "api_key": KEY, "pinned_workers": [worker_pub]},
                     secret=True)
    assert list_profiles(home=tmp_path) == ["default"]
    prof = store.load("default", home=tmp_path)
    assert prof.legacy and prof.pinned_workers[0].public_key == worker_pub
    assert prof.pinned_workers[0].key_id == crypto.worker_key_id(b64u_decode(worker_pub))
    assert prof.resolved_transport() == "plain"  # 沒有簽章金鑰
    set_link("https://api.example.test/rotated", profile="default", home=tmp_path)
    data = paths.read_json(legacy / "config.json")
    assert set(data) <= {"gateway_url", "api_key", "pinned_workers", "proxy_port", "default_max_tokens"}
    assert data["gateway_url"] == "https://api.example.test/rotated"
    from llmop.client.config import load_config  # 舊的代理照樣讀得懂
    assert load_config(legacy / "config.json").gateway_url == "https://api.example.test/rotated"


def test_add_plain_has_no_account_actions(tmp_path):
    with _client(_err(500, None), tmp_path) as c:
        with pytest.raises(SdkError, match="admin page"):
            c.revoke("pw")
        removed = c.forget()
    assert removed == ["config.json"]
    assert list_profiles(home=tmp_path) == []


# --- 命令列 ----------------------------------------------------------------


def test_cli_add_plain_profiles_set_link_forget(sdk_home, monkeypatch, capsys):
    monkeypatch.setattr(sdk_cli.getpass, "getpass", lambda prompt="": KEY)
    assert client_cli.main(["add-plain", "--api-link", LINK, "--profile", "g"]) == 0
    assert KEY not in capsys.readouterr().out
    assert client_cli.main(["profiles"]) == 0
    out = capsys.readouterr().out
    assert "g\tplain\tready" in out and "gate-0123456789" not in out
    assert client_cli.main(["set-link", "--profile", "g", "--no-check", "https://api.example.test/other"]) == 0
    assert store.load("g").api_link == "https://api.example.test/other"
    assert client_cli.main(["set-link", "--profile", "g", "http://evil.example.test/x"]) == 1
    assert client_cli.main(["forget", "--profile", "g", "--yes"]) == 0
    assert list_profiles() == []
    assert client_cli.main(["pin", "--profile", "missing", "--fingerprint", "x"]) == 1
    assert "找不到設定檔" in capsys.readouterr().err


def test_cli_help_lists_sdk_commands(capsys):
    with pytest.raises(SystemExit):
        client_cli.main(["--help"])
    out = capsys.readouterr().out
    for cmd in sdk_cli.COMMANDS:
        assert cmd in out


def test_import_does_not_load_server_packages():
    code = ("import sys, llmop.sdk, llmop.sdk.cli; "
            "bad = {'fastapi', 'uvicorn', 'aiohttp', 'starlette', 'yaml'} & set(sys.modules); "
            "assert not bad, bad")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_api_link_trailing_v1_is_dropped(tmp_path):
    """OpenAI-style tools write the link as .../<secret path>/v1; the SDK adds /v1/... itself."""
    from llmop.sdk import profiles as store
    assert store.check_api_link("https://api.example.test/gate-xyz/v1") == "https://api.example.test/gate-xyz"
    assert store.check_api_link("https://api.example.test/gate-xyz/v1/") == "https://api.example.test/gate-xyz"
    assert store.check_api_link("https://api.example.test/gate-xyz") == "https://api.example.test/gate-xyz"
    prof = add_plain("https://api.example.test/gate-xyz/v1", "sk-llop-" + "x" * 32, profile="v1", home=tmp_path)
    assert prof.api_link == "https://api.example.test/gate-xyz"
    set_link("https://api.example.test/gate-new/v1", profile="v1", home=tmp_path)
    assert Client.from_profile("v1", home=tmp_path).profile.api_link == "https://api.example.test/gate-new"
