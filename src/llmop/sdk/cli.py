"""``llmop client`` 的 SDK 子指令：prepare、add、add-plain、profiles、set-link、pin、unpin、self-check、forget。

密碼與 API key 只從終端機提示輸入（getpass，不回顯），不收命令列參數，免得留在 shell 歷史與程序清單裡。
"""

from __future__ import annotations

import argparse
import getpass
import sys

from . import profiles as store
from .client import Client, add_key, add_plain, prepare_key
from .errors import SdkError

COMMANDS = ("prepare", "add", "add-plain", "profiles", "set-link", "pin", "unpin", "self-check", "forget")


def _profile_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--profile", default="default", help="設定檔名稱（預設 default）")


def add_commands(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("prepare", help="step 1 of an encrypted profile: make this computer's signing key "
                       "and print the public key to send to the owner")
    _profile_arg(p)

    p = sub.add_parser("add", help="step 2: save the API key the owner created (key is asked, hidden), "
                       "check and pin the decryptor fingerprint")
    p.add_argument("--api-link", required=True, help="API link (https://…/<secret path>)")
    p.add_argument("--fingerprint", help="decryptor fingerprint (22-character key_id, from the owner)")
    p.add_argument("--encryption", choices=("required", "optional"), default="required")
    p.add_argument("--test", action="store_true", help="send one test request afterwards")
    _profile_arg(p)

    p = sub.add_parser("add-plain", help="只有一把 key（例如 GUEST key）：建一個明文設定檔（key 會提示輸入）")
    p.add_argument("--api-link", required=True, help="API 連結（https://…/<秘密路徑>）")
    p.add_argument("--max-tokens", type=int, help="預設的回覆 token 上限")
    _profile_arg(p)

    sub.add_parser("profiles", help="列出這台電腦上的設定檔")

    p = sub.add_parser("set-link", help="API 連結換了：換成服務提供者給的新連結")
    p.add_argument("url", help="新的 API 連結")
    p.add_argument("--no-check", action="store_true", help="不試連")
    _profile_arg(p)

    p = sub.add_parser("pin", help="核對並釘選一把解密端公鑰（指紋由服務提供者用另一個管道給）")
    p.add_argument("--fingerprint", required=True, help="22 字元的 key_id")
    _profile_arg(p)

    p = sub.add_parser("unpin", help="取消釘選一把解密端公鑰")
    p.add_argument("key_id", help="要取消的指紋")
    _profile_arg(p)

    p = sub.add_parser("self-check", help="檢查設定檔：檔案權限、連結、key、明文與沒簽章的請求是否被拒；"
                       "加密設定檔另外用真的簽章金鑰送一個 1 token 的請求")
    p.add_argument("--fix", action="store_true", help="先把檔案權限重新收緊")
    p.add_argument("--no-send", action="store_true",
                   help="不送簽章請求：只做唯讀檢查、不花額度（但抓不到管理頁綁錯簽章公鑰）")
    _profile_arg(p)

    p = sub.add_parser("forget", help="刪掉這台電腦上的設定檔（不撤銷伺服器上的 key）")
    p.add_argument("--yes", action="store_true", help="不再確認")
    _profile_arg(p)


def _secret(prompt: str) -> str:
    value = getpass.getpass(prompt)
    if not value:
        raise SdkError("bad_request", "沒有輸入")
    return value


def _ok(flag: bool) -> str:
    return "PASS" if flag else "FAIL"


def run(args: argparse.Namespace) -> int | None:
    """處理 SDK 子指令；不是 SDK 的子指令回 None。"""
    cmd = args.command
    if cmd not in COMMANDS:
        return None
    try:
        return _run(cmd, args)
    except SdkError as exc:
        print(f"錯誤（{exc.kind_hint}）：{exc.message or exc.code}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1


def _run(cmd: str, args: argparse.Namespace) -> int:
    if cmd == "profiles":
        names = store.list_profiles()
        if not names:
            print("No profiles yet. Make one with llmop client prepare + llmop client add, or llmop client add-plain.")
            return 0
        for name in names:
            try:
                p = store.load(name)
                print(f"{name}\t{p.resolved_transport()}\t{p.status}\t{store.mask_link(p.api_link)}"
                      f"\t釘選 {len(p.pinned_workers)}{'（舊版設定檔）' if p.legacy else ''}")
            except SdkError as exc:
                print(f"{name}\t（讀不到：{exc.message}）")
        return 0

    if cmd == "prepare":
        public_key, sig_key_id, created = prepare_key(args.profile)
        print(("Created" if created else "Reusing") + f" the signing key of profile '{args.profile}' "
              "(the private key never leaves this computer).")
        print(f"public_key: {public_key}")
        print(f"sig_key_id: {sig_key_id}")
        print("Send the public_key to the owner; they create your API key with it (encryption: required).")
        return 0

    if cmd == "add":
        key = _secret("API key (hidden): ")
        result = add_key(args.api_link, key, profile=args.profile, worker_fingerprint=args.fingerprint,
                         encryption=args.encryption, test=args.test)
        print(f"Saved profile '{result.profile}' ({result.key_display})")
        if result.pinned:
            print(f"Decryptor fingerprint matches; pinned: {', '.join(result.pinned)}")
        print(f"transport: {result.transport}  status: {result.status}  API link: {result.api_link_display}")
        if result.test_reply is not None:
            if result.test_reply.strip():
                print(f"test reply: {result.test_reply}")
            else:  # 連上了、伺服器也回了，只是沒有字：思考型模型把 token 都花在思考上，不是錯誤
                print("test reply: (empty) 連上了，但模型這次沒回出字（思考型模型常見，不是錯誤）")
        return 0

    if cmd == "add-plain":
        key = _secret("API key（不會顯示）：")
        p = add_plain(args.api_link, key, profile=args.profile, max_tokens=args.max_tokens)
        print(f"已建立明文設定檔「{p.name}」（{store.mask_key(p.api_key)}，{store.mask_link(p.api_link)}）")
        return 0

    if cmd == "forget":
        p = store.load(args.profile)
        if not args.yes:
            answer = input(f"確定刪掉這台電腦上的設定檔「{p.name}」（含簽章私鑰）？伺服器上的 key 不會被撤銷。[y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                print("沒有刪。")
                return 1
        removed = Client(p).forget()
        print(f"已刪除設定檔「{p.name}」：{', '.join(removed) or '（沒有檔案）'}")
        return 0

    with Client.from_profile(args.profile) as client:
        if cmd == "set-link":
            ok = client.set_link(args.url, check=not args.no_check)
            print(f"已換成新的 API 連結：{store.mask_link(client.profile.api_link)}")
            if ok is False:
                print("（試連失敗：連結不通或伺服器沒在跑；已經存下，稍後再試）", file=sys.stderr)
            return 0
        if cmd == "pin":
            result = client.pin_worker(args.fingerprint)
            state = "已釘選" if result.newly_pinned else "早就釘選了"
            print(f"{state}：{result.key_id}（模型：{', '.join(result.models) or '—'}）")
            return 0
        if cmd == "unpin":
            client.unpin_worker(args.key_id)
            print(f"已取消釘選：{args.key_id}")
            return 0
        if cmd == "self-check":
            send = client.transport == "e2e" and not args.no_send
            if send:
                print("這一步會送出一個 1 token 的請求：最後一項「簽章請求」用這台電腦的簽章金鑰送一筆真的請求"
                      "（花極少額度），確認管理頁綁的簽章公鑰對得上。不想送就加 --no-send。", flush=True)
            results = client._self_check(fix=args.fix, send=send)
            for item, ok, note in results:
                print(f"{_ok(ok)}  {item}{('　' + note) if note else ''}")
            return 0 if all(ok for _i, ok, _n in results) else 1
    return 2  # pragma: no cover
