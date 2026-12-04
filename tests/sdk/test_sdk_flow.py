"""Whole flow: prepare (signing key) -> the owner creates the key on the admin page ->
add (pin) -> encrypted chat -> plain chat -> link change (link_changed -> set_link) ->
the owner revokes -> 401."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from e2e.harness import DEFAULT_REPLY, OLLAMA_MODEL
from llmop.sdk import Client, SdkError, add_key, add_plain, enroll, list_profiles, prepare_key
from llmop.sdk import profiles as store

PROMPT = "SDK 測試的秘密句子 7f3a"


def _text(completion: dict) -> str:
    return completion["choices"][0]["message"]["content"]


def _ask(client: Client, **kw) -> dict:
    return client.chat({"messages": [{"role": "user", "content": PROMPT}]}, **kw)


async def test_full_flow(make_stack):
    stack = await make_stack()
    fingerprint = stack.worker_keys[0]["key_id"]

    # --- prepare: the signing key is made here; only its public key goes to the owner ---
    public_key, sig_key_id, created = prepare_key("home")
    assert created and "home" not in list_profiles()  # not a profile until "add"
    assert prepare_key("home")[:2] == (public_key, sig_key_id)  # reused, never overwritten
    rec, secret = await stack.console.create_key("sdk test", sig_public_key=public_key,
                                                 encryption="required")
    assert rec["sig_key_id"] == sig_key_id

    # --- add (the API link through the recording relay, to check the tunnel sees no plaintext) ---
    result = await asyncio.to_thread(add_key, stack.tunnel_url, secret, profile="home",
                                     worker_fingerprint=fingerprint, test=True)
    assert result.status == "ready"
    assert result.transport == "e2e"
    assert result.pinned == (fingerprint,)
    assert result.sig_key_id == sig_key_id
    assert result.test_reply == DEFAULT_REPLY
    assert "home" in list_profiles()
    profile = store.load("home")
    assert profile.encryption == "required"
    with pytest.raises(SdkError):
        enroll("https://x.example", "alice", "pw")  # removed with the account website

    client = Client.from_profile("home")
    try:
        # --- 加密聊天：通道（錄音轉送器）上看不到提示與回答 ---
        reply = await asyncio.to_thread(_ask, client, model="any")
        assert _text(reply) == DEFAULT_REPLY
        wire = b"".join(stack.relay.blobs())
        assert PROMPT.encode("utf-8") not in wire
        assert DEFAULT_REPLY.encode("utf-8") not in wire

        models = await asyncio.to_thread(client.models)
        assert [(m.id, m.key_id) for m in models] == [(OLLAMA_MODEL, fingerprint)]

        me = await asyncio.to_thread(client.me)
        assert me["transport"] == "e2e"
        assert stack.gate not in str(me)

        checks = await asyncio.to_thread(client.self_check)
        failed = [c for c in checks if not c[1]]
        assert not failed, failed
        names = [c[0] for c in checks]
        assert "明文被拒（必須加密的 key）" in names and "沒有簽章的請求被拒" in names

        # 指紋打錯：不釘選
        with pytest.raises(SdkError) as bad:
            await asyncio.to_thread(client.pin_worker, "A" * 22)
        assert bad.value.kind_hint == "trust"

        # 強制走明文：伺服器拒絕（這把 key 只能加密）
        with pytest.raises(SdkError) as plain_refused:
            await asyncio.to_thread(_ask, client, transport="plain")
        assert plain_refused.value.code == "encryption_required"

        # --- plain: a plain key from the owner ---
        _record, guest_key = await stack.console.create_key("sdk plain")
        await asyncio.to_thread(add_plain, stack.tunnel_url, guest_key, profile="guest")
        guest = Client.from_profile("guest")
        try:
            assert guest.transport == "plain"
            assert _text(await asyncio.to_thread(_ask, guest)) == DEFAULT_REPLY

            # --- 連結更換：舊連結 404 → link_changed；set_link 之後恢復 ---
            stack.state.api_link.rotate_path(reason="sdk test", grace_seconds=0)
            new_link = f"{stack.relay.url}/{stack.gate}"
            for c in (guest, client):
                with pytest.raises(SdkError) as changed:
                    await asyncio.to_thread(_ask, c)
                assert changed.value.kind_hint == "link_changed"
                assert "API 連結已更換" in changed.value.message
                assert await asyncio.to_thread(c.set_link, new_link) is True
                assert _text(await asyncio.to_thread(_ask, c)) == DEFAULT_REPLY
            assert store.load("guest").api_link == new_link
        finally:
            guest.close()

        # --- the owner revokes the key: 401 ---
        with pytest.raises(SdkError):
            await asyncio.to_thread(client.revoke, "pw")  # no accounts: only the owner revokes
        await stack.console.revoke_key(rec["id"])
        old = Client(replace(client.profile, status="ready"))
        try:
            with pytest.raises(SdkError) as revoked:
                await asyncio.to_thread(_ask, old)
            assert revoked.value.status == 401 and revoked.value.kind_hint == "auth"
        finally:
            old.close()

        # --- forget：本機檔案都刪掉 ---
        removed = await asyncio.to_thread(client.forget)
        assert "signing_key.json" in removed and "config.json" in removed
        assert "home" not in list_profiles()
    finally:
        client.close()


async def test_add_stops_on_wrong_fingerprint_then_pin_completes(make_stack):
    stack = await make_stack()
    public_key, _, _ = prepare_key("typo")
    _, secret = await stack.console.create_key("typo", sig_public_key=public_key, encryption="required")
    with pytest.raises(SdkError) as exc:
        await asyncio.to_thread(add_key, f"{stack.api_url}/{stack.gate}", secret, profile="typo",
                                worker_fingerprint="B" * 22)
    assert exc.value.kind_hint == "trust"
    profile = store.load("typo")
    assert profile.status == "incomplete" and not profile.pinned_workers

    with Client.from_profile("typo") as client:
        pin = await asyncio.to_thread(client.pin_worker, stack.worker_keys[0]["key_id"])
        assert pin.newly_pinned and OLLAMA_MODEL in pin.models
        assert client.profile.status == "ready" and client.transport == "e2e"
        assert _text(await asyncio.to_thread(_ask, client)) == DEFAULT_REPLY


async def test_self_check_catches_wrong_signing_key_binding(make_stack):
    """真機踩過的：管理頁把 key 綁到別的簽章公鑰。唯讀的 self-check 全部通過（/e2e/v1/models 不驗簽章），
    送 1 token 的簽章請求才抓得到；換綁之後通過。重跑 add 的訊息不叫人 forget。"""
    from llmop.sdk.client import SIGNED_CHECK_ITEM

    stack = await make_stack()
    fingerprint = stack.worker_keys[0]["key_id"]
    _mine_pub, mine_id, _ = prepare_key("mine")
    other_pub, _other_id, _ = prepare_key("someone-else")
    rec, secret = await stack.console.create_key("wrong binding", sig_public_key=other_pub,
                                                 encryption="required")

    # add --test：釘選成功（設定檔已經 ready），測試請求才在簽章那一步被拒
    with pytest.raises(SdkError) as exc:
        await asyncio.to_thread(add_key, stack.tunnel_url, secret, profile="mine",
                                worker_fingerprint=fingerprint, test=True)
    assert exc.value.code == "bad_signature"
    assert store.load("mine").status == "ready"
    with pytest.raises(SdkError) as again:
        await asyncio.to_thread(add_key, stack.tunnel_url, secret, profile="mine",
                                worker_fingerprint=fingerprint)
    assert again.value.code == "profile_exists" and "不要 forget" in again.value.message

    with Client.from_profile("mine") as client:
        quiet = await asyncio.to_thread(client.self_check)  # 唯讀：抓不到
        assert all(ok for _i, ok, _n in quiet), quiet
        assert SIGNED_CHECK_ITEM not in [c[0] for c in quiet]

        checks = await asyncio.to_thread(lambda: client._self_check(fix=False, send=True))
        failed = [c for c in checks if not c[1]]
        assert [c[0] for c in failed] == [SIGNED_CHECK_ITEM], checks
        note = failed[0][2]
        assert "簽章金鑰不同" in note and mine_id in note and "llmop client prepare --profile mine" in note

        # 管理員換綁成這台電腦的公鑰 → 通過
        status, data = await stack.console.call("PATCH", f"/admin/api/keys/{rec['id']}",
                                                {"sig_public_key": _mine_pub})
        assert status == 200, data
        checks = await asyncio.to_thread(lambda: client._self_check(fix=False, send=True))
        assert all(ok for _i, ok, _n in checks), checks
        assert SIGNED_CHECK_ITEM in [c[0] for c in checks]


async def test_add_without_prepare_is_refused(make_stack):
    stack = await make_stack()
    with pytest.raises(SdkError) as exc:
        await asyncio.to_thread(add_key, stack.tunnel_url, stack.client.api_key, profile="nope",
                                worker_fingerprint="C" * 22)
    assert exc.value.code == "profile_incomplete"
    assert "nope" not in list_profiles()
