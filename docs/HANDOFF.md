# 交接文件 — LocalLLMOutsiderProvider

> **兩種用法（明文／加密）的交接在這兩份**：
> [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md)（管理者 runbook：架設、發 key、交付順序、維運；整合者設計指南：逾時、錯誤分類、備援、上線前檢查表）、
> [FIELD_REPORT_2026-12.md](FIELD_REPORT_2026-12.md)（2026-12 第一輪真機整合：事件照時間順序、最後走通的設定）。
> 名詞與逐步教學仍是 [GETTING_STARTED_PLAIN.md](GETTING_STARTED_PLAIN.md)。

## 目前狀態（v0.4.0a4，分支 `master-init`）

**是什麼**：單一管理員的閘道，把本機 LLM（Ollama／LM Studio／vLLM／llama.cpp／任何 OpenAI 相容伺服器）用 API key＋每把 key 的上限
分享出去。沒有使用者帳號。一個 `llmop serve` 開兩個入口：

- 本機 `127.0.0.1:8781`：管理頁、`/admin/api`（[ADMIN_API.md](ADMIN_API.md)）、免 key 的本機 `/v1`。
- 公開 `127.0.0.1:8782`：OpenAI 相容 `/v1`（一律要 `sk-llop-` key）與 `/e2e/v1`；Cloudflare 通道只指向這裡，可在管理頁或
  `llmop tunnel on|off` 隨時開關。

**怎麼跑**：`pip install "<whl>[server]"` → `llmop init`（設管理密碼、後端）→ `llmop check` → `llmop serve --open`
（不開通道：`--no-tunnel`）。Windows 用免安裝版 `Start.bat`。指令全表 [CLI.md](CLI.md)。

**最小設定**（完整範例 `src/llmop/examples/config.example.yaml`）：

```yaml
admin: {password_hash: "<llmop set-password 產生>"}
model: "qwen3.5:9b"     # 固定單一模型；"" = 直通（照請求的 model，配合每把 key 的 models 白名單）
backends:
  - {name: ollama, type: ollama, base_url: http://127.0.0.1:11434}
listeners: {local: 8781, public: 8782}
tunnel: {enabled: false, mode: quick}
```

**別人怎麼連**：base URL＝通道網址（管理頁「連線」或 `llmop tunnel show-api`）＋`/v1`，api_key＝管理頁建立的 `sk-llop-...`。
任何 OpenAI SDK／工具都能用；Python 程式可用 `llmop.sdk`（[SDK.md](SDK.md)，介面凍結；0.4.0a4 公開介面沒改，只改了訊息與名稱，見 SDK.md「0.4.0a4 的說明」）。
`GET /v1/me` 看剩餘量與冷卻；`GET /v1/models` 只列這把 key 能用的模型。

**模型模式**（業主尚未決定要不要保留強制單一模型，兩種都支援，由 `model` 切換）：見 [ADMIN_API.md](ADMIN_API.md)「Model allowlist」。

**解密端（decryptor，原名 worker；0.4.0a4 起）**：加密 key 靠它解密。名稱集中在 `src/llmop/terms.py`（管理頁 `core.js` 的 `TERMS`，
有測試對齊）；`llmop worker …`、`roles: [worker]`、`/worker/ws`、`$LLMOP_HOME/worker/`、admin API `/workers` 都保留相容。
同一台電腦時內建在 `llmop serve`（`src/llmop/decryptor.py` 的 `DecryptorControl`：`config.yaml`、它的 `config.json`、金鑰改了就自動重啟它），
`llmop init` 預設開好；它的 `config.json` 可寫 `"backends": "gateway"`＝沿用 `config.yaml` 的後端。問題（0 個模型、後端不同、
有加密 key 沒解密端、`model` 對不上）由 `decryptor.diagnose` 產生，同一份給啟動畫面與管理頁（`GET /admin/api/status` 的 `decryptor`）。
設計與取捨：[design/20261204-decryptor-config-and-ui.md](design/20261204-decryptor-config-and-ui.md)。
`/v1/models` 對 LM Studio 帶目前載入的 `context_length`（`backends/lmstudio.py`）。

**Ollama 聊天走原生 `/api/chat`（Unreleased，預計 0.4.0a5）**：Ollama 的 `/v1` 不吃 `options.num_ctx` 與 `keep_alive`，以前
`backends[].context_size` 等於沒作用，每筆都用 Ollama 的預設 context（顯示卡 24 GB 以下多半 4096）而且靜默砍掉開頭——
agent「問沒幾句就爆」就是這個。現在 `OllamaAdapter.send` 把聊天翻成 `/api/chat`（`backends/ollama_native.py`，含串流、工具呼叫、
思考、用量、錯誤），對外的 OpenAI 相容 API 不變；`context_size` → `options.num_ctx`、`keep_alive` → `keep_alive`，每筆一樣，
Ollama 不會在請求之間重新載入模型，也能重用同一段開頭的 KV cache。用戶端只能設取樣類的 `options`（`CLIENT_OPTIONS`），
`num_ctx`、`num_gpu` 等載入參數與 `keep_alive` 只有管理者能設（`config.yaml` 或 `extra_body`）。`native_chat: false` 回到舊的 `/v1`。
`/v1/models` 的 `context_length` 改報閘道送的 `context_size`（不超過模型訓練長度）。管理頁「載入模型」與內建解密端（沿用閘道時）
用同一個 `num_ctx`／`keep_alive`。`/v1/completions`、`/v1/embeddings` 仍走 `/v1`。真機待測見 [HumanTestList.md](../HumanTestList.md)。

**未在 CI 驗證的**：真正的 cloudflared 與 LM Studio（業主手動驗過）；真的模型、真的通道上的端對端流程。
Docker：CI 的 `docker` job 會驗證 compose 檔、建映像並做冒煙測試（`--version`、預設密碼時 `serve` 拒絕啟動），但沒有在容器裡真的跑過服務；建映像時要從 GitHub 下載 cloudflared，偶爾因對方 502 失敗，重跑即可。

**發布**：版本號在 `src/llmop/__init__.py`；文件裡的安裝連結指向同一版。發布＝從 `master-init` 推 tag `v<版本>`（例如
`v0.4.0a4`），CI 會建 wheel／免安裝版並發成預發布。0.4.0a1、0.4.0a2、0.4.0a3 都已於 2026-12-04 發成預發布（tag 各自指在發版那個 commit）。
**0.4.0a4 已於 2026-12-04 發成預發布**（tag `v0.4.0a4`；資產有免安裝版 zip、wheel、sdist），文件裡 0.4.0a4 的下載連結都可以用。
之後的改動記在 CHANGELOG 的「Unreleased」，下一版再發。CI 的 docker job 從 0.4.0a3 起會重試下載 cloudflared。
ntu_easy_llm 的 `[llop]` extra 目前仍釘 0.4.0a3；下次發版時再到它那邊改釘版網址。

**GitHub 帳號**：已改名為 `ChouYangEn`，舊帳號名只靠 GitHub 轉址，被別人註冊就會失效。文件、`pyproject.toml`、CI 一律寫新帳號名，
`tests/test_github_owner.py` 會擋追蹤中的檔案再出現舊帳號名當 repo owner（git 作者的 noreply 信箱除外）。

### 已知缺口（v0.4，尚未實作）

功能缺口，不是錯誤；文件已照「現在沒有」寫，要做時另開工作。

- **`llmop create-key` 不能設到期時間**：命令列沒有到期的選項；只有管理頁與 admin API（`expires_at`）能設。
  要做的話是在 `create-key`／`set-key` 加選項，並同步 [CLI.md](CLI.md)。
- **註冊碼過期沒有「重新發出」入口**：資料層已有 `Store.reissue_reg_token()`，但管理頁與 admin API 都沒接上。
  現在的做法是撤銷那台還在「等待註冊」的解密端，再新增一台拿新的註冊碼（[GETTING_STARTED_PLAIN.md](GETTING_STARTED_PLAIN.md) 5.4）。
- **`/e2e/v1/models` 沒有 `context_length`**：閘道只知道自己後端的 context，不一定是解密端那台的；要正確得讓解密端在 `models`
  訊框回報（協定擴充，待擁有者決定，見設計文件第 8 節）。
- **一鍵重開整個 `llmop serve`**：沒有（主控台視窗從網頁重新執行自己在 Windows 不可靠）；改成只剩連接埠與資料夾需要重開，
  管理頁的 `restart_needed` 會提醒。
- **別台電腦的解密端設定不能在管理頁改**（檔案在那台電腦）；用 `llmop decryptor init --backend-type … --gateway-url …`。
- **舊文件的名詞**：`docs/secure/DEPLOY.md`、`PROTOCOL.md`、`SECURITY.md` 與歷史交辦單仍用 worker（協定用語）；安全邊界段落已改。
- **LM Studio 原生 API 的欄位**（`/api/v1/models` 的 `loaded_instances[].config.context_length`）只用假伺服器測過，待真機確認。
- ~~**`llmop client self-check` 抓不到「簽章公鑰綁錯」**~~ **已修（Unreleased，預計 0.4.0a5）**：加密設定檔的 `llmop client self-check`
  最後多一項「簽章請求」，用設定檔真正的簽章金鑰送 `max_tokens=1`，綁錯時報「簽章公鑰不同」並印本機 `sig_key_id`；`--no-send` 回到唯讀。
  程式裡的 `Client.self_check()` 公開簽名不變、維持唯讀（本體在私有的 `_self_check(send=…)`）。真機待測見 [HumanTestList.md](../HumanTestList.md)。
- **加密端到端在真機上還沒完整走通**【待實測】：真機實測時碰到 `bad_signature`（key 綁的簽章公鑰與用戶端現在的不同），
  換綁之後的 `e2e` 設定檔 `models()`／`chat()` 還沒驗（[HumanTestList.md](../HumanTestList.md)）。
  後續：第一輪整合紀錄 [FIELD_REPORT_2026-12.md](FIELD_REPORT_2026-12.md) 事件 7、9 記載換綁之後加密已經問得到回答；
  HumanTestList 那一項是否打勾由實測的人決定，這裡不代勾。
- **新手文件依真機實測補強**（2026-12-04）：[GETTING_STARTED_PLAIN.md](GETTING_STARTED_PLAIN.md) 新增第 0 節（舊版 vs 0.4.0a4 畫面對照、更新指令）、
  5.8（舊版 worker 0 個模型）、6.7（`bad_signature`）、第 11 節（一台電腦自己測的順序）、第 12 節（思考型模型）。舊版畫面的描述是讀
  `v0.4.0a3` tag 的 `page-connection.js`／`page-settings.js` 寫的，沒有開舊版的畫面截圖對照。

---

以下是較早版本的歷史紀錄。

> 最後更新：2026-11-19（v0.2.0，本機分支 `dev`）。給接手的人（包含未來的自己）。
> 使用方式看 [README](../README.md)；所有設計決策的唯一依據是 [合併計畫第 10 節「決策定案表」](plan/MERGE_PLAN.md)；
> 本版範圍與分工是 [派工單](plan/DISPATCH.md)；等級與用量的規則與數字是 [TIERS_AND_USAGE_RULES.md](plan/TIERS_AND_USAGE_RULES.md)。

## 1. 一句話

把家裡跑的本地 LLM（Ollama / LM Studio / vLLM / llama.cpp）透過 Cloudflare 通道分享給少數親友。前面加上帳號、API key、
等級與兩個用量表、排隊；API 跟 OpenAI 相容；只有一個模型。可以選擇讓個別的 key **端對端加密**（閘道看不到內容）。

v0.2 是兩個原型的合併：A（v0.1 的閘道：帳號、額度、網頁、通道、Windows 打包）為底，併入 B（端對端加密中繼、worker、用戶端外掛）。

## 2. 兩樣交付物

| | 伺服器 | 用戶端外掛 |
|---|---|---|
| 是什麼 | `llmop serve`：三個入口＋兩個通道＋（可選）worker，一個程式 | `llmop client`：SDK、本機代理 `127.0.0.1:8788`、`keygen`／`chat`／`models` |
| 誰裝 | 有 GPU 的那台電腦的主人 | 只有使用**加密** key 的人 |
| 怎麼裝 | Windows 免安裝版 zip，或 `pip install "<whl>[server,secure]"`（v0.3 起要 `[server]`） | `pip install "<whl>[secure]"`，或同一個免安裝版的 `Start-Client-Proxy.bat`；給別的程式用的 SDK 只要 `[sdk]`（[SDK.md](SDK.md)） |

直連（明文）的使用者什麼都不用裝：API 連結＋`sk-llop-` key＋任何 OpenAI 相容工具。

三個入口（全部只綁 `127.0.0.1`）：本機控制台＋免 key `/v1`（8781）、帳號網站（8780，通道 `ui`）、API 連結
（8782，通道 `api`，`/<秘密路徑>/v1`、`/<秘密路徑>/e2e/v1`、`/<秘密路徑>/worker/ws`）。細節見 README 的「三個入口」。

## 3. 目前狀態（v0.2.0）

### 3.1 已經有的

| 項目 | 狀態 |
|---|---|
| 統一節點 `llmop serve`：三個 uvicorn 入口、兩個獨立 `TunnelManager`、節點內建 worker（`roles: [gateway, worker]`） | ✅ |
| 本機判斷（loopback＋無轉送標頭＋`Host`／`Origin` 檢查）、秘密路徑 gate、公開入口的 `Host` 檢查與本文大小上限 | ✅ |
| 帳號（`config.yaml`）、每帳號的 key（`sk-llop-`、`encryption: required/optional`、簽章公鑰）、GUEST key（總額、到期、重置） | ✅ |
| 等級 VIP III／II／I、NORMAL、LOW 狀態、GUEST；1.5 小時桶與每週表（持久化）；事後記帳 | ✅ |
| 排程器：全域名額、等級順序、同級輪流、每帳號同時上限、保底；429＋`Retry-After`、SSE 註解行、加密 `pending.queue`、`/v1/me` | ✅ |
| 單一模型（`model:` 覆寫，`/v1/models` 只回一筆） | ✅ |
| 加密中繼（B 的 gateway 移植為 FastAPI 的 `secure/`，掛在 `/<gate>/e2e/v1`）；B 的 worker 與用戶端（aiohttp）原樣保留 | ✅ |
| 本機控制台＋帳號網站（入口網頁：狀態、兩個用量表、自己的 key、目前的 API 連結） | ✅ |
| 「更換 API 連結」：只換路徑／連主機名一起換、寬限期、稽核紀錄（`data/api_link_audit.jsonl`）；`llmop tunnel rotate-api`／`show-api` | ✅ |
| 後端 context 超限轉成 400 `context_length_exceeded`；名額與後端平行數的啟動警告 | ✅（T1 只做這兩件） |
| Windows 免安裝版 zip：內含 Python 3.12（sha256 寫死）與 `secure` 套件；`Start`、`Start-With-Tunnel`、`Start-Worker`、`Start-Client-Proxy`、`Rotate-API-Link` 等 .bat | ✅ build 過，**沒在 Windows 上跑過** |
| wheel／sdist（`python -m build`） | ✅ |

### 3.2 延後到 v0.3（這一版刻意不做）

- **加密模式的真串流（D3）**：v0.2 沿用 B 的假串流（代理先回 SSE 標頭，完成後一個 chunk 送完）。
- **worker 改用 A 的後端轉接層（D12）**：v0.2 的 worker 沿用 B 自己的後端（只連 loopback），所以 worker 有自己的
  `backends` 設定，要和 `config.yaml` 的 `backends` 分別維護。
- **worker／用戶端設定併入 `config.yaml`（D8）**：v0.2 仍是 `$LLMOP_HOME/worker/config.json`、`$LLMOP_HOME/client/config.json`。
- **無縫換鑰（D6）與前向保密**：v0.2 沿用手動的 `rotate-key` → 更新釘選 → `prune-keys`。
- 區網入口、key 放在網址路徑（`/k/<key>/`）、唯讀儀表板分享連結與其到期設定、用戶端自動取得新的 API 連結。
- **Docker 與 CI 的更新**：`docker/**` 與 `.github/**` 原封不動，是 v0.1 時代的檔案，**沒有為 v0.2 驗證**
  （compose 只開 8780 單一入口、`ci.yml` 的矩陣還有 Python 3.10 但套件要求 ≥ 3.11、`release.yml` 只裝 `[dev]` 沒裝 `[secure]`）。
- **T1（Context size has been exceeded）的完整處理**：只做了錯誤碼轉換與名額警告；截斷、摘要、依 context 自動調整都沒做（[TODO.md](plan/TODO.md)）。
- worker／用戶端的網頁控制台、playground 對外、模型別名介面。

### 3.3 必須在 Windows 上實測的事（還沒有人做過）

1. 解壓免安裝版 zip → `Start.bat`：第一次的問答（LLM 種類、模型、admin 密碼）→ 本機控制台 `http://127.0.0.1:8781/` 能登入。
2. **真的 Ollama 與真的 LM Studio**：非串流與串流、`model` 覆寫、`/v1/models`、用量有記到、LM Studio 的 context 超限訊息真的被轉成
   `context_length_exceeded`、`queue.slots` 與 LM Studio 的平行數不符時控制台有警告。
3. **真的 cloudflared**：`Start-With-Tunnel.bat` 開出兩個 trycloudflare 網址；用手機 4G 連帳號網站登入、建 key；經 API 連結送請求；
   對本機控制台的任何寫入從外網都做不到；`Rotate-API-Link.bat`（含 `--change-host`）後舊連結 404、帳號網站不受影響。
4. 加密路徑：同一台的內建 worker（`roles: [gateway, worker]`＋`llmop worker init`）、`Start-Client-Proxy.bat`、加密 key、
   經代理送一筆；另一台電腦的 `Start-Worker.bat` 經 `wss://…/<秘密路徑>/worker/ws` 註冊。
5. `tzdata`：每週重置在 Windows 上用的時區資料來自 zip 內的 `tzdata` 套件。
6. 依 [TIERS 第 6 節](plan/TIERS_AND_USAGE_RULES.md)量出滿載時的整台出字速度，校正桶與每週表的數字。
7. SYNOX 的三種接法（README「讓 SYNOX 使用」），以及 SYNOX 端的 handoff H-S1／H-S2／H-S3（[MERGE_PLAN 9.6](plan/MERGE_PLAN.md)）。

## 4. 怎麼 build 與發版

```bash
.venv/bin/pip install -e ".[dev,secure]"
```

```bash
.venv/bin/python -m pytest -q
```

```bash
.venv/bin/python -m build
```

```bash
.venv/bin/python scripts/build_portable.py
```

- `python -m build` 產生 `dist/localllm_outsider_provider-0.2.0-py3-none-any.whl` 與 `.tar.gz`。wheel 內含 `llmop/web/static/*`、
  `llmop/examples/config.example.yaml`、`llmop/secure/`、`llmop/worker/`、`llmop/client/`。
- `scripts/build_portable.py` 產生 `dist/llmop-0.2.0-windows-x64-portable.zip`。它下載（或用 `--python-archive` 指定的本機檔）
  python-build-standalone 的 Windows Python，**sha256 不符就拒絕繼續**（寫死在 `PYTHON_SHA256`；換版本時 `PYTHON_URL` 與雜湊一起改）。
  套件以 `llmop[secure]` 加上 `tzdata`、`colorama` 的 win_amd64 wheel 安裝進 zip 內的 `site-packages`，缺任何一個必要套件就失敗。
  在 Linux 上也能 build（不執行 zip 裡的 Python）。
- 版本號只在 `src/llmop/__init__.py`。發版：合併到 main、打 tag `v0.2.0`；`release.yml` 會 build 並附上檔案（但它是 v0.1 時代的
  workflow，見 3.2，第一次用前先檢查）。
- 更新已安裝的免安裝版：新版解壓到**新資料夾**，把舊資料夾的 `config.yaml` 與整個 `data\`（含 `data\llmop_home` 私鑰）複製過去。

免安裝版的內容：

```
llmop-0.2.0/
  python/                  Windows Python 3.12，llmop[secure] 與相依套件在 python/Lib/site-packages
  Start.bat                整個節點，打開本機控制台；第一次啟動會執行 llmop init
  Start-With-Tunnel.bat    同上，強制開兩個通道；沒有 cloudflared 會問要不要用 winget 安裝
  Rotate-API-Link.bat      llmop tunnel rotate-api
  Start-Worker.bat         只跑 worker 的電腦
  Start-Client-Proxy.bat   使用者那一側的加密代理
  Add-User.bat  Check.bat  Command-Prompt.bat
  config.example.yaml  README.txt  docs/
```

第一次啟動後多出 `config.yaml` 與 `data\`。**`data\` 含私鑰**（`data\llmop_home\worker\keys.json`、`data\llmop_home\client\signing_key.json`），
不要分享。

## 5. 程式地圖

```
src/llmop/
  node.py        v0.2 節點：三個入口、兩個通道、內建 worker、啟動檢查
  app.py         三個 app（local / public-ui / public-api）與 v0.1 單一入口
  cli.py         llmop 指令；__main__.py 把 worker / client 轉給各自的 CLI
  config.py      config.yaml（roles、model、tiers、usage、queue、listeners、tunnels、local_account）
  netguard.py    本機判斷、秘密路徑 gate
  apilink.py     API 連結（秘密路徑、更換、寬限、稽核）
  tunnel.py      cloudflared 管理
  store.py usage.py quota.py scheduler.py   資料庫、用量表、准入、排隊
  api/           OpenAI 相容 /v1（zone local / public）
  web/           本機控制台與帳號網站（surface local / public）
  secure/        加密中繼（/e2e/v1、worker WebSocket）
  worker/ client/ crypto.py protocol.py paths.py   B 的加密角色（aiohttp）
  backends/      A 的後端轉接層
scripts/         build_portable.py、windows/（開發用 .bat）、windows/portable/（免安裝版 .bat）
docs/secure/     加密模式的文件（README、DEPLOY、PROTOCOL、SECURITY）
```

設計原則：外網唯讀、寫入只在本機控制台（D4）；每把 key 決定准不准走明文（D1）；用量事後記帳＋排隊（D5）；
網址決定「怎麼送」（`/v1` 或 `/e2e/v1`），key 的 `encryption` 旗標決定「准不准」。

## 6. 已知限制（設計上接受）

- quick tunnel 的網址在 cloudflared 重啟時會變；帳號網站的網址變了要另外通知使用者。要固定請用 named tunnel。
- 公開 `/v1` 預設不串流；非串流超過約 100 秒會被 Cloudflare 回 524。
- Ollama 預設 context 很小且會靜默截斷；請設後端的 `context_size`（0.4.0a5 起聊天走原生 `/api/chat` 才吃得到，見下面「目前狀態」）
  或 Ollama 的 `OLLAMA_CONTEXT_LENGTH`。
- 用量是事後記帳，並發時單一帳號可能超出一點（有上界）。
- 同一台電腦上的其他程式也算「本機」：可以免 key 使用本機 `/v1`。

### 6.1 獨立複查（T-R）後仍未處理的項目

完整清單與修正狀態見 [REVIEW_v0.2.md「修正後狀態」](security/REVIEW_v0.2.md)。以下是**刻意沒修**的：

- **R-07（v0.3）**：`image_url` 原樣轉給後端；會自己抓網址的後端可被當成 SSRF 跳板（README 已註明）。
- **R-14（v0.3）**：TIERS 11「排隊中的帳號變成 LOW → 那筆移到 LOW 的順位」沒做；排隊中的票等級固定在入隊時。
- **R-16（接受）**：同時有 `Content-Length` 與 `Transfer-Encoding: chunked` 時 uvicorn 以 chunked 為準（RFC 允許），
  不是檢查表 9 計劃的「一律 400」；前面有 cloudflared 正規化。
- **R-18（決策落差）**：D7「管理員可代發」目前**只有 GUEST key**；沒有替一般帳號發 key 的本機功能（帳號要自己到帳號網站建立，
  VIP 帳號則在本機控制台用自己的帳號登入建立）。
- **R-15 的殘餘**：串流在 SSE 標頭送出之前就斷線（後端已收到請求）仍記 0 token；標頭送出後、第一個 token 之前斷線才記提示的估算值。
- **R-04 的但書**：v0.1 的 `default_quota` 只有**寫在設定檔裡**的項目才生效；寫了 `max_concurrent` 的話它仍會把排隊中的請求算進去
  （範例設定已不寫）。

## 7. 歷史

- v0.1（2026-11-13）：A 的閘道，221 個測試；B 是獨立的加密中繼原型。v0.1 的原始文件保存在 `docs/BU_Keep_*`。
- v0.2（2026-11-19）：依 [DISPATCH](plan/DISPATCH.md) 分 T-M0、T-1～T-11 合併；T-R 為獨立複查。
