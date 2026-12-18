# LocalLLMOutsiderProvider（`llmop`）v0.4

第一次用？**先看 [docs/GETTING_STARTED_PLAIN.md](docs/GETTING_STARTED_PLAIN.md)**（用人話講清楚：誰是誰、哪一串字是什麼、明文與加密怎麼選、常見錯誤怎麼辦），再照 [docs/TUTORIAL.md](docs/TUTORIAL.md) 一步一步做。
要架設與維運（管理者），或要寫程式接 llmop（整合者）：[docs/INTEGRATION_GUIDE.md](docs/INTEGRATION_GUIDE.md)（明文與加密各一條從零到上線的清單、維運手冊、整合設計建議與上線前檢查表）；
第一輪真機整合踩過的坑與最後走通的設定：[docs/FIELD_REPORT_2026-12.md](docs/FIELD_REPORT_2026-12.md)。
管理頁跟文件對不上（例如找不到「解密端」卡）多半是舊版：先看那份的[第 0 節](docs/GETTING_STARTED_PLAIN.md#0-先確認版本舊版畫面跟這份對不上時看這裡)確認版本與更新方式。

把自己電腦上的 **Ollama / LM Studio / vLLM / llama.cpp** 分享給少數親友或自己的 AI agent，透過 **Cloudflare 通道**對外，前面加上
**API key、每把 key 的用量上限與冷卻、排隊**。API 跟 OpenAI 相容。只有**一個模型**：請求裡的 `model` 一律換成 `config.yaml` 設定的那一個。

完整 CLI 指令說明：[docs/CLI.md](docs/CLI.md)　管理頁的 JSON API：[docs/ADMIN_API.md](docs/ADMIN_API.md)

交付物：

1. **伺服器**（`llmop serve`）：管理頁＋API＋內建的解密端（加密 key 用；解密端以前叫 worker），跑在有 GPU 的那台電腦上。
   **只有一個啟動指令**，同一台電腦不用另外開任何程式。
2. **用戶端外掛**（`llmop client`）：只有**加密模式**才需要，裝在使用者的電腦上。直連（明文）模式的使用者什麼都不用裝，
   用任何 OpenAI 相容工具即可。
3. **SDK**（`llmop.sdk`）：給別的程式用，處理 API 連結、API key 與加解密，只要 `[sdk]`（httpx＋cryptography）。
   見下面「給別的程式用（SDK）」與 [docs/SDK.md](docs/SDK.md)。

> 這是給少數人用的小型服務，不是商業級服務。只有一個管理員（你），沒有使用者帳號；你在管理頁發 API key。
> 狀態與待辦見 [docs/HANDOFF.md](docs/HANDOFF.md)。

## v0.4 有什麼不同

- **一個啟動指令**：`llmop serve`（Windows：`Start.bat`）。以前分成「只在本機」與「加通道」兩種啟動，是因為通道只能在啟動時決定，
  而且 v0.2 還有一個給使用者登入的帳號網站要另外開通道。現在帳號網站拿掉了，通道變成執行中的開關。
- **本機 API 永遠開著**；**通道**在管理頁（或 `llmop tunnel on|off`）隨時開關，選擇會記住；`--tunnel`／`--no-tunnel` 只影響這一次啟動。
- **管理頁永遠不經過通道**：通道只指向公開入口（8782），公開入口根本沒有管理頁與 `/admin/api`。
- **公開 API 一律要 API key。**
- **每把 key 的上限**是為 AI agent 設計的（一次請求約 10 萬 input tokens），會告訴你還剩多少、什麼時候解除冷卻。

## 兩個入口

`llmop serve` 在同一個程式裡開兩個入口，**全部只綁 `127.0.0.1`**；對外只靠一個 Cloudflare 通道：

| 入口 | 位址 | 誰用 | 有什麼 |
|---|---|---|---|
| 本機（永遠開著） | `http://127.0.0.1:8781/` | 只有管理員（這台電腦） | 管理頁（API key、上限、用量、通道開關、設定）、`/admin/api/...`、`http://127.0.0.1:8781/v1`（`server.local_keyless: true` 時免 key） |
| 公開 API | 本機 `127.0.0.1:8782` → 通道的 `https://<api 主機>/<秘密路徑>` | 程式 | `/v1/*`（明文直連）、`/e2e/v1/*`（加密）、`/worker/ws`（遠端解密端）；**一律要 API key** |

- 秘密路徑是門牌，API key 另外帶（`Authorization: Bearer sk-llop-…`）。路徑不對一律 404。
- 通道只指向 8782；8781 **沒有任何通道指向它**，而且會拒絕帶轉送標頭的請求。
- 公開的 `/v1` 預設不串流（quick tunnel 對 SSE 不穩）：`stream: true` 會收到一個裝著完整回答的 SSE chunk。要開真串流設
  `server.public_stream: true`。本機 `/v1` 一律可以串流。

## 架設

> 每個指令的完整說明見 [docs/CLI.md](docs/CLI.md)。

### Windows 免安裝版（推薦）

不需要先裝 Python。

1. 準備好 LLM：Ollama（`ollama pull qwen3.5:9b`）或 LM Studio（載入模型、開啟本機伺服器）。
2. 從 GitHub Release 下載最新版的 `llmop-<版本>-windows-x64-portable.zip`（例如 `llmop-0.4.0a4-windows-x64-portable.zip`），解壓縮到任意資料夾。
3. 雙擊 `Start.bat`。第一次會問：用哪一種 LLM 伺服器、模型名稱、管理頁密碼，然後建立 `config.yaml`，打開管理頁。
4. 在管理頁 `http://127.0.0.1:8781/` 登入，建立 API key；要對外時打開「通道」開關（沒有 cloudflared 的話，
   `Start-With-Tunnel.bat` 會問要不要用 winget 安裝）。

| 檔案 | 用途 |
|---|---|
| `Start.bat` | 唯一的啟動檔：啟動 llmop，打開管理頁（通道照上次的選擇；`Start.bat --tunnel` 這次直接開） |
| `Start-With-Tunnel.bat` | 等於 `Start.bat --tunnel`，另外檢查並協助安裝 cloudflared |
| `Rotate-API-Link.bat` | 更換 API 連結（可加 `--change-host`、`--grace 600`） |
| `Check.bat` | 檢查設定與 LLM 連線 |
| `Start-Worker.bat` | 加密模式：只跑解密端的另一台電腦 |
| `Start-Client-Proxy.bat` | 加密模式：使用者那一側的本機代理 |
| `Command-Prompt.bat` | 可以直接打 `llmop …` 指令的視窗 |

> **警告：資料夾裡的 `data\` 含私鑰。** 資料庫（API key 雜湊、用量）在 `data\`，解密端與用戶端的**私鑰**在
> `data\llmop_home\`。不要上傳、分享、放進雲端同步資料夾；更新版本時把 `config.yaml` 與整個 `data\` 複製到新資料夾。

### 已經有 Python（3.11 以上）

```bash
pip install "localllm_outsider_provider-<版本>-py3-none-any.whl[server,secure]"
```

```bash
llmop init --backend-type ollama --model qwen3.5:9b
```

```bash
llmop serve --open
```

`llmop init` 建立 `config.yaml` 並設定管理頁密碼（之後用 `llmop set-password` 改）。用 LM Studio 的話：

```bash
llmop init --backend-type lmstudio --backend-url http://localhost:1234 --model <模型名稱>
```

LM Studio 的埠號以 LM Studio 自己顯示的為準（預設 1234，也可能是別的，例如 1235），所以 `--backend-url` 要照實填；
不填會用預設值，之後 `llmop check` 連不上就是埠號不對。通道：管理頁的開關、`llmop tunnel on`／`llmop tunnel off`（對執行中的 llmop），
或啟動時 `llmop serve --tunnel`／`--no-tunnel`（只影響這一次）。`[server]` 是伺服器本體；
`[secure]` 是加密模式要的套件，只用直連可以省略。
解密端與用戶端的私鑰放在 `$LLMOP_HOME`（預設 `~/.llmop`），同樣不能外流。

### 啟動後換後端、換模型（不用重啟）

在管理頁的設定區：改類型（ollama／lmstudio／vllm／llamacpp／openai）與網址 → 列出模型 → 選一個 → 儲存。
它會用保留註解的方式寫進 `config.yaml`，立刻生效，不必重啟（API：`PATCH /admin/api/settings`、`GET /admin/api/backend/models`）。
「載入模型」會請 Ollama／LM Studio 現在就把選的模型載入記憶體；vLLM、llama.cpp 在啟動時就決定模型，不能從這裡載入。

### 直連模式（明文）

使用者拿 **API 連結＋API key** 就能用任何 OpenAI 相容工具：

```python
from openai import OpenAI
client = OpenAI(base_url="https://<api 主機>/<秘密路徑>/v1", api_key="sk-llop-...")
print(client.chat.completions.create(model="any", messages=[{"role": "user", "content": "你好"}]).choices[0].message.content)
```

端點：`GET /v1/models`（這把 key 能用的模型；設了 `model` 時只有那一筆；後端知道時帶 `context_length`，LM Studio 是**目前載入**的 context）、`POST /v1/chat/completions`、`POST /v1/completions`、`POST /v1/embeddings`、`GET /v1/me`
（這把 key 的等級、上限、剩餘量與冷卻時間）。錯誤格式跟 OpenAI 一樣，429 會帶 `Retry-After` 與 `x-ratelimit-*`。
直連的內容閘道與 Cloudflare 都看得到。

### 加密模式

內容在使用者的電腦上加密，只有解密端解得開；閘道與 Cloudflare 只看得到中繼資料。

1. **同一台電腦什麼都不用做**：`llmop init`（有 `[secure]` 時）已經把內建的解密端開好（`roles: [gateway, decryptor]`、金鑰、
   後端**沿用 `config.yaml`**）。舊安裝在管理頁「連線 → 解密端」打開開關即可；改了設定會自動重新載入，不用重開 `llmop serve`。
   解密端公布 0 個模型、跟閘道接不同的模型軟體時，啟動視窗與管理頁都會紅字警告並給一鍵修正。
   模型在另一台電腦時，才在那台跑 `llmop decryptor init --backend-type … --backend-url … --gateway-url wss://<API 連結>/worker/ws`
   ＋ `llmop decryptor run --reg-token …`（免安裝版 `Start-Worker.bat`），見 [docs/GETTING_STARTED_PLAIN.md](docs/GETTING_STARTED_PLAIN.md) 第 5 節。
2. 記下解密端的指紋（管理頁「連線 → 解密端」卡可以複製；或 `llmop decryptor show-key`），用閘道以外的管道交給使用者。
3. 使用者：`llmop client prepare --profile home` 印出簽章公鑰 → 交給你 → 你在管理頁建立 key，「加密」選「必須加密」
   （`encryption: required`）並貼上公鑰 → 把 API 連結與 key 交給使用者 →
   `llmop client add --profile home --api-link <API 連結> --fingerprint <解密端指紋>`。
   舊的單一設定檔＋代理（`llmop client keygen`、`llmop client proxy`）也照樣可用。
4. 程式用 SDK，或指向代理 `http://127.0.0.1:8788/v1`。

細節、金鑰輪替與錯誤碼：[docs/secure/README.md](docs/secure/README.md)、[docs/secure/DEPLOY.md](docs/secure/DEPLOY.md)。

## 怎麼發 key

- 管理頁的「API 金鑰」：名稱、等級（tier）、可選的自訂上限、加密（可選／必須加密）、到期時間。key **只顯示一次**。
  也可以用指令：`llmop create-key bob --tier standard`、`llmop keys`、`llmop set-key`、`llmop revoke-key ID`。
- 每把 key 可以暫停（`enabled: false`，回 403 `key_disabled`）、改等級、改上限、重設用量、撤銷。
- **可用模型**（0.4.0a2，選填）：每把 key 可以限制只能用哪些模型（管理頁「可用模型」、`--models a,b`、admin API `models`）。
  留空＝全部（預設；舊 key 都是這樣，行為不變）。兩種模式由 `config.yaml` 的 `model` 決定：
  - **固定單一模型**（`model: qwen3.5:9b`）：所有請求都改送這個模型；key 的清單沒有它就什麼都不能用（404 `model_not_found`）。
  - **直通**（`model: ""`）：照請求的 `model` 轉送；`GET /v1/models` 只列這把 key 能用、後端真的有的模型；
    不在清單內 → 404 `model_not_found`；請求沒帶 `model` → 用 key 清單的第一個。
  列模型（`GET /v1/models`）不扣 token，但算進每分鐘請求數。細節見 [docs/ADMIN_API.md](docs/ADMIN_API.md)「Model allowlist」。
- 把 **API 連結＋key** 交給對方；對方用 `GET <API 連結>/v1/me` 查剩餘量與冷卻。

## 每把 key 的上限與冷卻

上限以「每把 key」計，在 5 小時的滑動視窗內計算（`limits.window_hours`），input 與 output tokens 分開算：

| 等級 | 每分鐘請求 | 同時 | input / 5 小時 | output / 5 小時 | 排隊順位 |
|---|---|---|---|---|---|
| light | 10 | 1 | 2,000,000 | 200,000 | 4 |
| **standard**（預設） | 30 | 2 | 8,000,000 | 600,000 | 3 |
| vip | 60 | 4 | 30,000,000 | 2,000,000 | 2 |
| unlimited | 不限 | 不限 | 不限 | 不限 | 1 |

- 為什麼是這些數字：AI agent 每次請求會重送整段 context，約 **10 萬 input tokens**、只有 1–2 千 output tokens；
  忙碌的 agent 每小時 30–100 次請求。standard 在 5 小時內約可送 80 次滿 context 的請求。本機 GPU 每秒約產生 30–60 tokens，
  5 小時不停約 50–100 萬 output tokens，所以 output 上限比 input 小得多（讀 prompt 比產生 token 快很多）。完整理由見
  [docs/ADMIN_API.md](docs/ADMIN_API.md)「Limits and cooldown」。
- 超過上限：429，`code` 是 `tokens_limit_exceeded` 或 `rate_limit_exceeded`，`Retry-After` 告訴你幾秒後解除；
  管理頁與 `/v1/me` 顯示剩餘量與解除時間（cooldown `until`）。
- 等級在 `config.yaml` 的 `limits.tiers` 改；單一把 key 的例外用管理頁的自訂上限。全域同時名額 `queue.slots` 要配合 LLM 伺服器真正的平行數。

## 通道與更換 API 連結

- 只有一個通道，指向公開入口 8782。在管理頁或 `llmop tunnel on|off` 開關；`llmop tunnel status` 看狀態。
- quick tunnel 的網址在每次啟動 cloudflared 時都會變。要固定網址，設 `tunnel.mode: named`、`tunnel.token`、`tunnel.public_url`。
- `llmop serve` 啟動時主控台只印**遮罩過的** API 連結（主機名＋秘密路徑前 3 個字）；主控台的輸出常被導進紀錄檔，所以完整連結不出現在那裡。
  看完整的 API 連結：

```bash
llmop tunnel show-api
```

- 更換（舊連結立刻失效，**API key 不受影響**；程式改一個 `base_url` 即可）：

```bash
llmop tunnel rotate-api
```

```bash
llmop tunnel rotate-api --change-host --grace 600
```

  `--change-host` 連主機名一起換（要有執行中的 `llmop serve`）；`--grace 600` 讓舊連結再通 10 分鐘。
  管理頁與 `Rotate-API-Link.bat` 做的是同一件事；管理頁也可以設定自動定期更換。每次更換都會留稽核紀錄。

## 給別的程式用（SDK）

別的程式（例如 agent、聊天工具）要用這台伺服器時，裝 SDK 就好，不用裝伺服器的套件：

```bash
pip install "localllm-outsider-provider[sdk] @ https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/download/v0.4.0a4/localllm_outsider_provider-0.4.0a4-py3-none-any.whl"
```

這個套件不在 PyPI 上，所以一定要寫 GitHub Release 的 wheel 網址（只寫套件名會裝不到）。

使用者先在自己的電腦用終端機建一個設定檔（key 是提示輸入）：

- 加密：`llmop client prepare --profile home`（印出簽章公鑰，交給管理員建立「必須加密」的 key）→
  `llmop client add --profile home --api-link https://<api 主機>/<秘密路徑> --fingerprint <解密端指紋>`。
- 明文：`llmop client add-plain --profile tiny --api-link https://<api 主機>/<秘密路徑>`。

程式裡：

```python
from llmop.sdk import Client
with Client.from_profile("home") as client:
    print(client.chat({"messages": [{"role": "user", "content": "你好"}]})["choices"][0]["message"]["content"])
```

錯誤一律是 `SdkError`，`kind_hint` 分成 quota／auth／rate／link_changed／offline／timeout／trust／bad_request／server／unknown。
API 連結換了會回 `link_changed`（「API 連結已更換，請向服務提供者拿新連結」），拿到新連結後
`llmop client set-link --profile home <新連結>`。完整說明與公開介面：[docs/SDK.md](docs/SDK.md)。

## 讓 SYNOX 使用（在 SYNOX 那一側設定）

本專案不改 SYNOX。以下是擁有者在 SYNOX 設定裡要做的事，三種擇一：

1. **同一台電腦**：SYNOX 的 LLM 設定 `kind: local`、`server: other`、`base_url: http://127.0.0.1:8781`
   （要求含 `/v1` 時填 `http://127.0.0.1:8781/v1`）。`server.local_keyless: true` 時 API key 欄位隨便填（用量記在「local」）；
   否則填一把 key，用量與上限就算在那把 key 上。
2. **直連，經 API 連結**：用 `openai_compat`，`base_url: https://<api 主機>/<秘密路徑>/v1`，API key 填一把「加密：可選」的
   `sk-llop-…`。更換 API 連結後要改 `base_url`。公開入口預設不串流，SYNOX 若要求串流會收到一個完整的 chunk。
3. **加密，經用戶端外掛**：在 SYNOX 那台電腦跑 `llmop client proxy`（設定見上面「加密模式」），SYNOX 設
   `kind: local`、`server: other`、`base_url: http://127.0.0.1:8788`，`model` 填 `llmop client models` 列出的名稱。
   更換 API 連結時只改代理的 `gateway_url`，SYNOX 不用動。

## 常用指令

| 指令 | 用途 |
|---|---|
| `llmop init` | 建立 `config.yaml` 和管理頁密碼（`--backend-type`、`--backend-url`、`--model`） |
| `llmop serve` | 唯一的啟動指令（`--tunnel`／`--no-tunnel`、`--decryptor`／`--no-decryptor`、`--open`） |
| `llmop set-password` | 改管理頁密碼 |
| `llmop check` | 檢查設定和 LLM 是否連得上 |
| `llmop keys` / `llmop create-key NAME` / `llmop set-key` / `llmop revoke-key ID` | 管理 API key（跟管理頁一樣） |
| `llmop usage` | 每把 key 的用量與冷卻 |
| `llmop tunnel on` / `off` / `status` | 開關執行中 llmop 的通道 |
| `llmop tunnel show-api` / `llmop tunnel rotate-api` | 看、更換 API 連結 |
| `llmop audit exposure` / `llmop audit canary` | 對外公開前的自我檢查：該擋的都擋住、對話內容沒有進資料或紀錄（[docs/CLI.md](docs/CLI.md)） |
| `llmop decryptor init` / `llmop decryptor run` | 加密模式的解密端 |
| `llmop client keygen` / `llmop client proxy` | v0.2 的舊用戶端（單一設定檔＋本機代理）；新的設定檔用下一列的 `prepare` |
| `llmop client prepare` / `add` / `add-plain` / `profiles` / `set-link` / `pin` / `self-check` / `forget` | SDK 的設定檔（[docs/SDK.md](docs/SDK.md)） |

全域選項 `-c PATH` 指定設定檔（預設 `$LLMOP_CONFIG` 或 `config.yaml`）。範例設定見 [config.example.yaml](config.example.yaml)。

## 一定要知道的限制

- **非串流請求超過約 100 秒會被 Cloudflare 回 524。** 加密模式自動改用輪詢；直連的長回答請開 `server.public_stream` 或縮短 `max_tokens`。
- **Ollama 預設 context 很小**（顯示卡 24 GB 以下多半是 4096），超過會靜默截斷前面的內容（通常是 agent 的系統提示）。
  在 `config.yaml` 的 Ollama 後端設 `context_size`（例如 16384；新的 `llmop init` 預設就是它），閘道每筆聊天請求都會帶給 Ollama
  （0.4.0a5 起聊天改走 Ollama 原生的 `/api/chat`，因為 Ollama 的 `/v1` 不吃這個設定）。數字越大越吃顯示卡記憶體，而且 Ollama
  每個平行處理名額（`OLLAMA_NUM_PARALLEL`）各佔一份；設好後用 `ollama ps` 看 CONTEXT 欄與「100% GPU」。`keep_alive` 決定模型閒置多久後
  卸載。`/v1/completions` 與 `/v1/embeddings` 仍走 Ollama 的 `/v1`，只吃 `OLLAMA_CONTEXT_LENGTH`。
  LM Studio 回「Context size has been exceeded」時，閘道轉成 400 `context_length_exceeded`。
- **加密模式不做真串流**（代理送一個完整的 chunk）。
- **不要把 LLM 伺服器（11434、1234，或你的 LM Studio 埠號）或本機入口（8781）對外。** 只用 llmop 自己的通道。
- **`image_url` 沒有過濾（排在 v0.3 之後處理）。** 閘道原樣轉送訊息裡的 `image_url`；如果你的後端（例如 vLLM、部分 LM Studio
  版本）會自己去下載網址，持有 key 的人就能讓後端去連你內網的網址（SSRF）。請用不會抓遠端圖片的後端，或只發 key 給信任的人。
- **快速通道的網址每次重開（含斷線自動重連）都會換主機名稱**，秘密路徑不變。管理頁複製過網址之後，網址一換就會紅字提醒；
  用戶端 `llmop client set-link` 換上新的即可，key 與指紋不用動。要固定網址請用具名通道（`tunnel.mode: named`）。
- **設定去哪改**：管理頁「設定」與「連線」，存檔就生效；只有連接埠（`listeners`）與資料夾（`server.data_dir`）要重開 `llmop serve`，
  管理頁會提醒。完整表格見 [docs/GETTING_STARTED_PLAIN.md](docs/GETTING_STARTED_PLAIN.md) 5.7。
- **更換 API 連結後，別台電腦的解密端要改設定。** 它們的 `gateway_url` 是 `wss://<API 連結>/worker/ws`；經由舊連結連入的解密端在舊連結失效時會被切斷（本機的解密端不受影響）。
- Docker 檔案還沒有為 v0.4 更新（[docs/HANDOFF.md](docs/HANDOFF.md)）。

## 安全邊界

以下是加密模式的安全邊界（與 [docs/secure/SECURITY.md](docs/secure/SECURITY.md) 一字不差）：

> **安全邊界**
>
> 本系統的端對端加密保護的是「內容」：對話訊息、工具定義與模型的回覆，從用戶端加密後才送出，只有持有解密端私鑰的那台機器能解開。閘道（gateway）的營運者、閘道的紀錄檔、Cloudflare 以及網路路徑上的任何人，都看不到內容，也無法竄改而不被發現。
>
> 以下是本系統**不**保護、也無法保護的部分：
>
> - **直連（明文）的請求。** 送到 `/v1`（API 連結或本機入口）的請求沒有端對端加密，閘道與 Cloudflare 都看得到內容。只有經用戶端外掛送到 `/e2e/v1` 的請求受上面的保護；要讓一把 key 只能加密使用，建立時選「必須加密」（`encryption: required`）。
> - **解密端機器本身。** 模型必須看到明文才能推論。能控制解密端機器的人（或該機器上的惡意程式）看得到全部內容。請只把請求送給你信任的解密端。閘道與解密端在同一台機器時（`roles: [gateway, decryptor]`），閘道的營運者也就看得到內容。
> - **中繼資料。** 閘道與 Cloudflare 看得到：哪一把 API 金鑰、哪個模型、哪一台解密端、什麼時候、`max_tokens`、用掉的 token 數，以及密文大小（以 1 KiB 為單位）。
> - **請求沒有前向保密。** 請求是用解密端的長期公鑰加密的。若有人先錄下密文，日後又取得該解密端的私鑰，就能解開當時錄下的請求。多輪對話的請求裡會帶著先前的回覆，所以那些回覆也會跟著曝光。回覆本身用一次性金鑰加密，單獨來看不受長期金鑰外洩影響。請定期輪替解密端金鑰並刪除舊私鑰。
> - **金鑰的來源。** 用戶端必須用解密端主控台顯示的指紋來釘選公鑰。若直接相信閘道提供的公鑰，惡意的閘道可以換成自己的金鑰。
> - **可用性。** 閘道或 Cloudflare 可以丟棄、延遲請求，本系統不防阻斷服務。
> - **被入侵的閘道可以佔用解密端的運算資源**（除非解密端設定了 `pinned_clients`），但仍然讀不到任何人的內容。
>
> 用戶端與解密端的時鐘誤差必須在五分鐘以內，否則請求會被當成過期而拒絕。

## 開發

```bash
python -m venv .venv
```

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

文件：[交接文件](docs/HANDOFF.md)（狀態、待辦、發版方式）· [管理頁 API](docs/ADMIN_API.md) · [加密模式](docs/secure/README.md)

## License

MIT
