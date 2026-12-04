"""`llmop decryptor` 命令列（舊名 `llmop worker`，仍可使用）：init、show-key、rotate-key、prune-keys、run。

解密端（decryptor）握有解密私鑰：跑在模型旁邊，替加密請求解密、叫模型、把回覆加密送回。
同一台電腦時 `llmop serve` 會內建一個，通常不用這些指令；模型在別台電腦時才在那台跑 `run`。
主控台印出的 key_id（指紋）與公鑰，才是用戶端釘選的依據（docs/secure/SECURITY.md）。
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from llmop import paths, terms
from llmop.worker.config import (
    FOLLOW_GATEWAY,
    ConfigError,
    check_backend_url,
    check_gateway_url,
    default_config,
    load_config,
    read_raw,
)
from llmop.worker.keystore import (
    KeyStore,
    KeyStoreError,
    WorkerKey,
    init_keys,
    load_keys,
    load_state,
    prune,
    rotate,
    save_keys,
)
from llmop.worker.link import LinkStopped, serve

CMD = f"llmop {terms.DECRYPTOR_COMMAND}"
ZH = terms.DECRYPTOR_ZH
#: config.yaml backend types → the decryptor's kinds (LM Studio, vLLM, llama.cpp speak OpenAI)
BACKEND_TYPES = {"ollama": "ollama", "lmstudio": "openai", "vllm": "openai", "llamacpp": "openai",
                 "openai": "openai"}
DEFAULT_PORTS = {"ollama": 11434, "lmstudio": 1234, "vllm": 8000, "llamacpp": 8080, "openai": 8000}


def _files(home: Path) -> tuple[Path, Path, Path]:
    return home / "config.json", home / "keys.json", home / "state.json"


def _print_key(key: WorkerKey, title: str) -> None:
    created = datetime.fromtimestamp(key.created_at, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    print(title)
    print(f"  key_id     : {key.key_id}")
    print(f"  public_key : {key.public_key}")
    print(f"  建立時間   : {created}")


def _require_keys(path: Path) -> KeyStore:
    store = load_keys(path)
    if store is None:
        raise KeyStoreError(f"找不到 {path}；請先執行 {CMD} init")
    return store


def _own_backend(args: argparse.Namespace) -> list[dict] | None:
    """--backend-type / --backend-url → the decryptor's backends list (None = not given)."""
    btype, url = getattr(args, "backend_type", None), getattr(args, "backend_url", None)
    if not (btype or url):
        return None
    btype = (btype or "ollama").lower()
    url = (url or f"http://127.0.0.1:{DEFAULT_PORTS[btype]}").rstrip("/")
    if url.endswith("/v1"):
        url = url[:-3]
    return [{"kind": BACKEND_TYPES[btype], "base_url": check_backend_url(url)}]


def _follow_note(config_yaml: Path | None) -> str:
    from llmop.decryptor import describe_backends, follow_from_file

    follow = follow_from_file(config_yaml)
    if follow:
        return f"沿用 {config_yaml} 的後端（目前是 {describe_backends(follow)}）"
    return f"沿用 {config_yaml} 的後端"


def cmd_init(args: argparse.Namespace, home: Path) -> int:
    from llmop.decryptor import find_config_yaml

    config_path, keys_path, _ = _files(home)
    store, created = init_keys(keys_path)
    print(f"已建立金鑰檔 {keys_path}（權限 0600）。" if created else f"金鑰檔 {keys_path} 已存在，沒有變更。")
    _print_key(store.current_key(), "目前的金鑰（key_id 就是指紋；用戶端用它釘選這台解密端）：")
    own = _own_backend(args)
    given_url = getattr(args, "gateway_url", None)
    follow_gateway = bool(getattr(args, "follow_gateway", False))
    gateway_url = check_gateway_url(given_url) if given_url else None
    config_yaml = find_config_yaml(getattr(args, "config", None))
    if config_path.exists():
        changed = []
        if own is not None or follow_gateway or gateway_url:
            raw = read_raw(config_path)
            if own is not None:
                raw["backends"] = own
                changed.append(f"backends（{own[0]['kind']} {own[0]['base_url']}）")
            elif follow_gateway:
                raw["backends"] = FOLLOW_GATEWAY
                changed.append("backends（" + (_follow_note(config_yaml) if config_yaml else "沿用閘道的後端") + "）")
            if gateway_url:
                raw["gateway_url"] = gateway_url
                changed.append("gateway_url")
            paths.write_json(config_path, raw, secret=True)
        if changed:
            print(f"已更新設定檔 {config_path}：{'、'.join(changed)}。")
            print("  內建在 llmop serve 裡的解密端會自動重新載入；獨立執行的請重新啟動 "
                  f"{CMD} run。")
        else:
            print(f"設定檔 {config_path} 已存在，沒有變更。")
        return 0
    if own is not None:
        backends, note = own, f"後端：{own[0]['kind']} {own[0]['base_url']}"
    elif config_yaml is not None or follow_gateway:
        backends, note = FOLLOW_GATEWAY, _follow_note(config_yaml) if config_yaml else "沿用閘道的後端"
    else:
        backends, note = None, ("後端用預設的本機 Ollama（http://127.0.0.1:11434）；用 LM Studio 等其他軟體請加 "
                                "--backend-type lmstudio --backend-url http://127.0.0.1:<埠號> 再執行一次")
    # 設定檔可能放後端的 api_key，所以也用 0600。
    paths.write_json(config_path, default_config(backends, gateway_url), secret=True)
    print(f"已建立設定檔 {config_path}；{note}。")
    if gateway_url:
        print(f"  gateway_url：{gateway_url[:16]}…（連到別台電腦的閘道）。第一次啟動：{CMD} run --reg-token llmop_reg_…")
    else:
        print("  同一台電腦：不用另外啟動，llmop serve 內建的解密端會用這些設定（config.yaml 的 roles 要有 decryptor；"
              "llmop init 會設好，管理頁「連線」也能一鍵開啟）。")
        print(f"  別台電腦：再執行 {CMD} init --gateway-url wss://<API 連結>/worker/ws "
              "--backend-type <類型> --backend-url http://127.0.0.1:<埠號>，然後 "
              f"{CMD} run --reg-token llmop_reg_…")
    return 0


def cmd_show_key(args: argparse.Namespace, home: Path) -> int:
    store = _require_keys(_files(home)[1])
    keys = store.ordered()
    _print_key(keys[0], "目前的金鑰：")
    for key in keys[1:]:
        _print_key(key, "仍然接受的舊金鑰：")
    return 0


def cmd_rotate_key(args: argparse.Namespace, home: Path) -> int:
    keys_path = _files(home)[1]
    store = rotate(_require_keys(keys_path))
    save_keys(keys_path, store)
    _print_key(store.current_key(), "已產生新的目前金鑰：")
    print(f"舊金鑰仍會被接受，直到執行 {CMD} prune-keys。")
    print("請把新指紋給用戶端（llmop client pin）。內建在 llmop serve 裡的解密端會自動換上新金鑰；"
          f"獨立執行的請重新啟動 {CMD} run，閘道才會看到新金鑰。")
    return 0


def cmd_prune_keys(args: argparse.Namespace, home: Path) -> int:
    keys_path = _files(home)[1]
    store = _require_keys(keys_path)
    old = [k for k in store.keys if k.key_id != store.current]
    if not old:
        print("只有目前的金鑰，沒有可刪除的舊金鑰。")
        return 0
    print("將永久刪除以下舊私鑰；以它們加密的請求從此再也解不開：")
    for key in old:
        print(f"  {key.key_id}")
    if not args.yes:
        try:
            answer = input("確定要刪除嗎？請輸入 yes 確認：")
        except EOFError:
            answer = ""
        if answer.strip().lower() != "yes":
            print("已取消，沒有刪除任何金鑰。")
            return 1
    save_keys(keys_path, prune(store))
    print(f"已刪除 {len(old)} 把舊金鑰。內建的解密端會自動重新載入；獨立執行的請重新啟動 {CMD} run。")
    return 0


def cmd_run(args: argparse.Namespace, home: Path) -> int:
    from llmop.decryptor import find_config_yaml, follow_from_file

    config_path, keys_path, state_path = _files(home)
    raw = read_raw(config_path)
    follow = None
    if raw.get("backends") == FOLLOW_GATEWAY:
        follow = follow_from_file(find_config_yaml(getattr(args, "config", None)))
    config = load_config(config_path, follow)
    store = _require_keys(keys_path)
    _print_key(store.current_key(), "目前的金鑰（用戶端應釘選這個指紋）：")
    reg_token = getattr(args, "reg_token", None)
    if load_state(state_path) is None:
        if not reg_token:
            print(f"這台{ZH}尚未註冊：第一次執行請加上 --reg-token（向閘道管理員索取：管理頁「設定 › 解密端」→ 新增）。"
                  "同一台電腦不用這樣做：llmop serve 內建的解密端會自己註冊。", file=sys.stderr)
            return 1
    elif reg_token:
        print("已經註冊過（state.json 存在），忽略 --reg-token。")
        reg_token = None
    sys.stdout.flush()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(serve(config, store, home, reg_token))
    except LinkStopped as exc:
        print(f"{ZH}已停止：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"{ZH}已停止。")
    return 0


COMMANDS = {
    "init": cmd_init,
    "show-key": cmd_show_key,
    "rotate-key": cmd_rotate_key,
    "prune-keys": cmd_prune_keys,
    "run": cmd_run,
}


def build_parser(prog: str = CMD) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description=f"{ZH}（decryptor）：握有解密私鑰，替加密請求解密、呼叫本機模型。"
                    "同一台電腦時 llmop serve 已內建，通常不用這些指令；模型在別台電腦時才在那台執行 run。")
    sub = parser.add_subparsers(dest="command", required=True, metavar="<命令>")
    init = sub.add_parser("init", help="建立金鑰（指紋）與設定檔；已存在的不會被換掉")
    init.add_argument("--backend-type", choices=sorted(BACKEND_TYPES),
                      help="這台電腦的模型軟體（別台電腦用；同一台電腦預設沿用 config.yaml）")
    init.add_argument("--backend-url", metavar="URL", help="模型軟體的網址，例如 http://127.0.0.1:1234")
    init.add_argument("--gateway-url", metavar="URL",
                      help="別台電腦的閘道：wss://<API 連結>/worker/ws（同一台電腦不用填）")
    init.add_argument("--follow-gateway", action="store_true",
                      help="把設定檔的 backends 改成沿用閘道 config.yaml 的後端")
    init.add_argument("--config", "-c", metavar="PATH",
                      help="閘道的 config.yaml（預設 $LLMOP_CONFIG 或目前資料夾的 config.yaml）")
    sub.add_parser("show-key", help="印出目前與仍然接受的金鑰（key_id 就是指紋）")
    sub.add_parser("rotate-key", help="產生新金鑰並設為目前金鑰")
    prune_parser = sub.add_parser("prune-keys", help="刪除目前金鑰以外的所有舊私鑰")
    prune_parser.add_argument("--yes", action="store_true", help="不再詢問確認")
    run_parser = sub.add_parser("run", help="連到閘道並開始服務（模型在別台電腦時用）")
    run_parser.add_argument("--reg-token", metavar="TOKEN", help="第一次執行時的註冊碼（llmop_reg_…）")
    run_parser.add_argument("--config", "-c", metavar="PATH",
                            help='backends 是 "gateway" 時讀這份 config.yaml（預設 $LLMOP_CONFIG 或 ./config.yaml）')
    return parser


def main(argv: list[str] | None = None, *, invoked_as: str = terms.DECRYPTOR_COMMAND) -> int:
    if invoked_as != terms.DECRYPTOR_COMMAND:
        print(terms.renamed_notice(), file=sys.stderr)
    args = build_parser(f"llmop {invoked_as}").parse_args(argv)
    home = paths.home(terms.LEGACY_NAME)  # the folder keeps its old name ($LLMOP_HOME/worker)
    try:
        return COMMANDS[args.command](args, home)
    except (ConfigError, KeyStoreError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
