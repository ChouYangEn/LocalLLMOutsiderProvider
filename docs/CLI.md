# llmop 指令參考（CLI）

`llmop` 是 LocalLLMOutsiderProvider 的命令列工具：把你電腦上的本機 LLM（Ollama、LM Studio、vLLM、llama.cpp 等）
分享給少數親友或 AI agent，附帶管理頁、API 金鑰、每把 key 的上限與冷卻，以及可隨時開關的 Cloudflare 通道。
v0.4 只有一個管理員、沒有使用者帳號；管理頁的 JSON API 見 [ADMIN_API.md](ADMIN_API.md)。本文件列出**每一個**指令與參數，
內容以 `src/llmop/cli.py`、`src/llmop/worker/cli.py`、`src/llmop/client/cli.py` 與實際 `--help` 為準。

執行方式（三種等價）：

```bat
llmop <指令> ...                         :: 已啟用 venv 或已安裝到 PATH
.venv\Scripts\llmop.exe <指令> ...        :: 直接呼叫 venv 內的執行檔
.venv\Scripts\python.exe -m llmop <指令>  :: .bat 檔實際用的方式
```

> 免安裝版（portable zip）可雙擊 `Command-Prompt.bat`，開出的視窗裡直接打 `llmop ...` 即可。

---

## 1. 常見流程（快速上手）

以下指令都在專案根目錄（有 `config.yaml` 的資料夾）執行。

### 1.1 第一次設定：Ollama

```bat
:: 先確認 Ollama 已啟動並拉好模型：ollama pull qwen3.5:9b
llmop init --backend-type ollama --model qwen3.5:9b
llmop check
llmop serve --open
```

`llmop init` 會詢問管理頁密碼（輸入時不顯示字元），建立 `config.yaml`。Ollama 預設網址 `http://127.0.0.1:11434`，通常不用指定 `--backend-url`。

### 1.2 第一次設定：LM Studio

LM Studio 的埠號以**它自己畫面上顯示的為準**（程式內建預設值是 1234，但常被改成別的，例如 1235）。
請務必用 `--backend-url` 明確指定：

```bat
:: 先在 LM Studio 載入模型並開啟本機伺服器，記下它顯示的網址
llmop init --backend-type lmstudio --backend-url http://localhost:1235 --model <LM Studio 顯示的模型名稱>
llmop check
llmop serve --open
```

`llmop check` 會實際連線測試後端；連不上就先檢查埠號與模型名稱。

### 1.3 啟動（只有一個啟動指令）

```bat
llmop serve                    :: 管理頁＋本機 API 永遠開著；通道照上次在管理頁的選擇（沒選過就看 tunnel.enabled）
llmop serve --tunnel --open    :: 這次直接開通道（不記住），並開啟管理頁
llmop serve --no-tunnel        :: 這次不開通道（不記住）
llmop tunnel on                :: 對執行中的 llmop 打開通道（會記住；等於管理頁的開關）
llmop tunnel off               :: 關掉通道（會記住）
llmop tunnel status            :: 看通道狀態
```

為什麼以前分兩種啟動：v0.2 的通道只能在啟動時決定（`Start-With-Tunnel.bat` 就是 `Start.bat` 加 `--tunnel`），
而且還有一個給使用者登入的帳號網站要另外開通道。v0.4 拿掉了帳號網站，通道只有一條、只指向公開入口（8782），
變成執行中的開關。管理頁（8781）永遠不經過通道；公開 API 一律要 API key。

開通道需要 `cloudflared`：`winget install --id Cloudflare.cloudflared`。快速通道的網址每次啟動 cloudflared 都會變，
顯示在管理頁（`http://127.0.0.1:8781/`）。視窗裡的 API 連結是遮罩版（`https://<api 主機>/k7Q…/v1`），
完整連結用 `llmop tunnel show-api` 看。關掉視窗即停止。

### 1.4 發 API key

```bat
llmop create-key bob --tier standard                    :: 印出 key（只顯示這一次）
llmop create-key bot --models qwen3.5:9b,fast           :: 只能用這些模型（省略＝全部）
llmop set-key <ID> --tier vip                           :: 改等級
llmop set-key <ID> --disable                            :: 暫停（403 key_disabled）
llmop set-key <ID> --reset-usage                        :: 重設這個視窗的用量（解除冷卻）
llmop revoke-key <ID>                                   :: 撤銷
```

一般在管理頁做就好（同樣的功能）。等級與上限見 [ADMIN_API.md](ADMIN_API.md)「Limits and cooldown」。

### 1.5 更換 API 連結

API 連結含秘密路徑（`https://....trycloudflare.com/<秘密>/v1`），外流時要換掉：

```bat
llmop tunnel show-api                                    :: 看目前連結
llmop tunnel rotate-api                                  :: 立刻換新連結，舊的馬上失效
llmop tunnel rotate-api --grace 600 --reason "外流"      :: 舊連結再保留 10 分鐘
llmop tunnel rotate-api --change-host --grace 600        :: 連主機名一起換（需有執行中的 llmop serve）
```

### 1.6 檢查

```bat
llmop check                   :: 檢查設定、列出等級、測試 LLM 後端
llmop usage --days 7          :: 每把 key 的用量與冷卻
llmop keys                    :: 列出 API 金鑰（不顯示秘密部分）
```

### 1.7 加密模式（端對端加密：解密端 + client）

需要安裝 `secure` 額外套件（`pip install "localllm-outsider-provider[secure]"`；免安裝版已包含）。

解密端（decryptor）以前叫 worker；舊指令 `llmop worker …` 仍可用（會多印一行「已改名」）。

**伺服器端（有 GPU 的電腦）：通常什麼都不用做。** `llmop init` 已經把內建的解密端設好（`roles: [gateway, decryptor]`、金鑰、
`config.json` 的 `backends: "gateway"`＝沿用 `config.yaml` 的後端）。舊安裝在管理頁「連線 → 解密端」打開開關，或：

```bat
:: config.yaml 的 roles 改成 [gateway, decryptor]（存檔後 llmop serve 自動跟上）
llmop decryptor init              :: 建立金鑰；找得到 config.yaml 時後端寫成 "gateway"
llmop decryptor init --follow-gateway   :: 舊的 config.json 改成沿用 config.yaml 的後端
llmop decryptor show-key          :: 指紋（key_id），以「閘道以外」的管道交給使用者
```

解密端若放在另一台電腦（模型在那台）：

```bat
llmop decryptor init --backend-type lmstudio --backend-url http://127.0.0.1:1234 --gateway-url wss://<API 連結>/worker/ws
llmop decryptor run --reg-token llmop_reg_...    :: 第一次需要註冊碼（管理頁「設定 › 解密端」→ 新增）
```

**使用者端：**

```bat
llmop client keygen            :: 建立簽章金鑰，印出 public_key 與 sig_key_id
:: 把 public_key 交給管理員；管理員在管理頁建立 key，「加密」選「必須加密」，貼上簽章公鑰
:: 建立 client 的 config.json（見 4.3 節範例）：gateway_url、api_key、pinned_workers
:: （SDK 的做法：llmop client prepare，再 llmop client add，見 4.2）
llmop client models            :: 列出已釘選 worker 提供的模型
llmop client chat --model <名稱> "你好"
llmop client proxy             :: 在 127.0.0.1:8788 啟動 OpenAI 相容代理，其他程式連它
```

---

## 2. 指令總表

| 指令 | 一句話用途 |
|---|---|
| `llmop init` | 由範本建立 `config.yaml`、設定管理頁密碼與 LLM 後端 |
| `llmop hash-password` | 印出密碼雜湊，可手動貼進 `config.yaml` |
| `llmop set-password` | 修改管理頁密碼 |
| `llmop serve` | 唯一的啟動指令（管理頁＋本機 API、公開 API、通道開關、解密端） |
| `llmop tunnel on` / `off` / `status` | 開關、查看執行中 llmop 的通道 |
| `llmop tunnel show-api` | 印出目前的 API 連結 |
| `llmop tunnel rotate-api` | 產生新的秘密 API 連結 |
| `llmop check` | 驗證設定、列出等級、測試 LLM 後端 |
| `llmop usage` | 每把 key 的用量與冷卻 |
| `llmop keys` | 列出 API 金鑰 |
| `llmop create-key` / `set-key` | 建立 / 修改 API 金鑰 |
| `llmop revoke-key` | 以 ID 撤銷 API 金鑰 |
| `llmop audit exposure` / `audit canary` | 檢查有沒有不該對外的入口；對話內容有沒有落在資料或紀錄 |
| `llmop gateway run` / `gateway init` | `serve` / `init` 的別名 |
| `llmop decryptor init` | 建立解密端金鑰與設定範本（加密模式） |
| `llmop decryptor show-key` | 印出目前與仍接受的解密端金鑰 |
| `llmop decryptor rotate-key` | 產生新解密端金鑰 |
| `llmop decryptor prune-keys` | 永久刪除舊解密端私鑰 |
| `llmop decryptor run` | 連到閘道並開始服務 |
| `llmop client keygen` | 建立用戶端簽章金鑰（v0.2 單一設定檔；SDK 設定檔用 `llmop client prepare`） |
| `llmop client proxy` | 本機 OpenAI 相容加密代理 |
| `llmop client chat` | 送一筆請求並印出回覆 |
| `llmop client models` | 列出已釘選解密端的模型 |

### 全域選項（節點類指令）

| 參數 | 說明 |
|---|---|
| `--config PATH`、`-c PATH` | 設定檔路徑。預設 `$LLMOP_CONFIG`，否則 `config.yaml`（相對於目前資料夾）。可放在指令前或後。 |
| `--version` | 顯示版本（只能放在指令之前：`llmop --version`）。 |
| `-h`、`--help` | 說明。 |

> `decryptor`（舊名 `worker`）與 `client` 是獨立的子 CLI，設定在 `$LLMOP_HOME`（見第 4 節）。
> `llmop decryptor init`／`run` 另外有自己的 `--config`，只用來找「沿用的 config.yaml」。

---

## 3. 節點指令

### 3.1 `llmop init`

**用途**：由內建範本建立 `config.yaml`，設定 admin 密碼，並可一併設定第一個 LLM 後端與模型。

**語法**
```
llmop init [--force] [--admin-password PW] [--backend-type TYPE] [--backend-url URL] [--model NAME] [--no-decryptor]
```

| 參數 | 意義 / 預設 / 何時用 |
|---|---|
| `--force` | 覆寫已存在的 `config.yaml`（舊檔會備份成 `config.yaml.bak`）。沒加此參數且檔案已存在時，指令直接失敗、不改任何東西。 |
| `--admin-password PW` | admin 密碼。預設讀環境變數 `LLMOP_ADMIN_PASSWORD`，沒有就互動詢問（不顯示輸入）。給腳本用；寫在命令列會留在歷史紀錄，一般手動執行建議用互動輸入。 |
| `--backend-type TYPE` | LLM 伺服器種類，可選 `ollama`、`vllm`、`lmstudio`、`llamacpp`、`openai`。未指定時沿用範本（Ollama）。 |
| `--backend-url URL` | LLM 伺服器網址。預設依種類：ollama `http://127.0.0.1:11434`、vllm `http://127.0.0.1:8000`、lmstudio `http://127.0.0.1:1234`、llamacpp `http://127.0.0.1:8080`、openai `http://127.0.0.1:8000`。**LM Studio 請務必以它畫面顯示的埠號指定**。 |
| `--model NAME` | 所有請求共用的那一個模型，例如 `qwen3.5:9b`。 |
| `--no-decryptor` | 不設定內建的解密端。預設（有 `[secure]` 時）會把 `roles` 寫成 `[gateway, decryptor]`、建立解密端金鑰與沿用 `config.yaml` 後端的 `config.json`，並印出指紋；同一台電腦的加密 key 就能直接用，不用另外開程式或註冊碼。 |

**範例**
```bat
llmop init --backend-type ollama --model qwen3.5:9b
llmop init --backend-type lmstudio --backend-url http://localhost:1235 --model my-model
llmop init --force
```

**注意**
- 會寫入 `config.yaml`（admin 密碼以雜湊存放，不存明碼）。
- 只指定 `--backend-url` 而不給 `--backend-type` 時，種類視為 `ollama`。
- 之後要改密碼用 `llmop set-password`（或管理頁），不要重跑 `init --force`。

### 3.2 `llmop hash-password`

**用途**：算出密碼雜湊，手動貼進 `config.yaml` 的 `password_hash`。

**語法**：`llmop hash-password [--password PW]`

| 參數 | 說明 |
|---|---|
| `--password PW` | 要雜湊的密碼；預設互動詢問（不顯示）。 |

**範例**：`llmop hash-password`

**注意**：只印出雜湊（貼到 `admin.password_hash`），不改任何檔案。一般情況直接用 `set-password` 即可。

### 3.3 `llmop create-key` / `llmop set-key`

**用途**：建立、修改 API 金鑰（跟管理頁同一套資料）。

```
llmop create-key NAME [--tier NAME] [--note TEXT] [--encryption {optional,required}] [--sig-key B64]
                 [--models A,B]
llmop set-key ID [--name TEXT] [--tier NAME | --default-tier] [--note TEXT] [--encryption ...]
                 [--sig-key B64] [--models A,B] [--enable | --disable] [--reset-usage]
```

| 參數 | 說明 |
|---|---|
| `NAME` | 名稱（給你自己看）。 |
| `--tier NAME` | 等級（`light`、`standard`、`vip`、`unlimited`，或 `limits.tiers` 裡自訂的）；省略＝預設等級。 |
| `--encryption required` + `--sig-key B64` | 只能走加密路徑；`B64` 是使用者 `llmop client prepare`（或 `keygen`）印出的簽章公鑰。 |
| `--models A,B` | 這把 key 可用的模型（逗號分隔，`GET /v1/models` 看得到的名稱，含 `model_aliases`）。省略＝不變（新 key＝全部）；`set-key ID --models ""`＝改回全部。見 [ADMIN_API.md](ADMIN_API.md)「Model allowlist」。 |
| `--disable` / `--enable` | 暫停 / 恢復。 |
| `--reset-usage` | 忘掉目前視窗的用量（解除冷卻）。 |

**範例**：`llmop create-key bob --tier standard`、`llmop set-key <ID> --tier vip`

**注意**：key 只在建立時顯示一次。每把 key 的自訂上限（例如每分鐘請求數）在管理頁設定。

### 3.4 `llmop set-password`

**用途**：修改管理頁密碼（寫進 `config.yaml` 的 `admin.password_hash`）。

**語法**：`llmop set-password [--password PW | --generate]`

**範例**：`llmop set-password`、`llmop set-password --generate`

### 3.5 `llmop serve`

**用途**：唯一的啟動指令。同時提供：
- 本機入口 `http://127.0.0.1:8781`（永遠開著，只在這台電腦）：管理頁、`/admin/api`、`/v1`（`server.local_keyless: true` 時免 key）、`/worker/ws`；
- 公開入口 `http://127.0.0.1:8782/<秘密路徑>`：`/v1`、`/e2e/v1`、`/worker/ws`，**一律要 API key**；
- 通道（只指向公開入口），可在執行中開關；
- （若 `roles` 含解密端）解密端。

**語法**
```
llmop serve [--tunnel | --no-tunnel] [--decryptor | --no-decryptor] [--open] [--log-level LEVEL]
```

| 參數 | 意義 / 預設 / 何時用 |
|---|---|
| `--tunnel` / `--no-tunnel` | 這次啟動開 / 不開通道（不記住）。預設：管理頁或 `llmop tunnel on|off` 上次的選擇，沒選過就看 `tunnel.enabled`。 |
| `--decryptor` / `--no-decryptor` | 是否在此程序內執行解密端（舊名 `--worker`／`--no-worker` 仍可用）。預設依 `roles` 是否含 `decryptor`（或舊寫法 `worker`）。 |
| `--open` | 啟動後用瀏覽器開啟管理頁。 |
| `--log-level` | `critical` `error` `warning` `info`（預設）`debug` `trace`。 |

**範例**
```bat
llmop serve
llmop serve --tunnel --open
llmop serve --no-tunnel --log-level debug
```

**注意**
- 前景執行，關閉視窗或 Ctrl+C 即停止。
- 只有連接埠（`listeners`）與資料夾（`server.data_dir`）改了要重啟（管理頁會提醒）；後端、模型、等級、佇列、通道模式、
  `roles` 的解密端開關都由設定檔熱載入或在管理頁改。內建解密端在 `config.yaml`、它的 `config.json` 或金鑰改了時會自動重新載入。
- 啟動畫面有一行 `Decryptor  : …` 說明內建解密端的狀態；它公布 0 個模型、跟閘道接不同的後端、或有加密 key 卻沒有解密端上線時，
  會印 `WARNING: …`（同樣的內容與一鍵修正在管理頁「連線」）。
- 會在 `data\`（`server.data_dir`，或環境變數 `LLMOP_DATA_DIR` 覆寫）建立資料庫、API 連結的秘密等狀態；加密模式的解密端私鑰在 `$LLMOP_HOME\worker\`。這些都不可外流。
- 快速通道網址每次啟動 cloudflared 都不同；想固定網址設 `tunnel.mode: named`、`tunnel.token`、`tunnel.public_url`（見 `config.example.yaml`）。
- 啟動畫面印：管理頁、本機 `/v1`、通道狀態、設定檔與資料位置、怎麼停止。公開 API 連結只印**遮罩版**
  （主機名＋秘密路徑前 3 個字＋`…`），完整的用 `llmop tunnel show-api`。所以把輸出存成紀錄檔也不會留下秘密路徑。
- 對應 `.bat`：`Start.bat`（`serve`）、`Start-With-Tunnel.bat`（`serve --tunnel`，另外檢查 cloudflared）。

### 3.6 `llmop tunnel`

**用途**：開關執行中 llmop 的通道（`on` / `off` / `status`），以及管理 API 連結（`show-api` / `rotate-api`）。
`on` / `off` 會記住，下次啟動照這個選擇；需要有執行中的 `llmop serve`（它在幾秒內收到）。
自動定期更換 API 連結在管理頁設定（`PUT /admin/api/tunnel/rotation`）。

**語法**
```
llmop tunnel [on | off | status | show-api | rotate-api] [--change-host] [--grace SECONDS] [--reason TEXT]
```

| 參數 | 意義 / 預設 / 何時用 |
|---|---|
| `on` / `off` | 打開 / 關掉通道，並記住。 |
| `status` | 通道狀態與網址。 |
| `show-api` | 印出目前的完整 API 連結（含秘密路徑，不要貼到公開處）。 |
| `rotate-api` | 產生新的秘密 API 連結。舊連結預設立刻失效。 |
| `--change-host` | 僅 `rotate-api`：連同通道主機名一起換。需有執行中的 `llmop serve`。 |
| `--grace SECONDS` | 僅 `rotate-api`：舊連結再保留多少秒，預設 `0`。 |
| `--reason TEXT` | 僅 `rotate-api`：寫進稽核紀錄的原因。 |

**範例**
```bat
llmop tunnel on
llmop tunnel status
llmop tunnel show-api
llmop tunnel rotate-api --grace 600 --reason "link leaked"
```

**注意**
- `rotate-api` 換完後，所有使用者與加密模式解密端的 `gateway_url`（`wss://<API 連結>/worker/ws`）都要跟著更新。
- 對應 `.bat`：`Rotate-API-Link.bat`（portable 版，會轉給 `tunnel rotate-api`）。

### 3.7 `llmop check`

**用途**：驗證 `config.yaml`、列出等級、實際測試 LLM 後端是否連得上。**唯讀**，沒有自己的參數（只有全域 `--config`）。

**範例**：`llmop check`

**注意**：第一次設定完、換模型或換埠號後都先跑一次。對應 `.bat`：`Check.bat`。

### 3.8 `llmop usage`

**用途**：每把 key 在目前視窗、24 小時、N 天內的用量，以及正在冷卻的 key 與解除時間。唯讀。

| 參數 | 說明 |
|---|---|
| `--days N` | 統計最近 N 天，預設 `7`。 |

### 3.9 `llmop keys`

**用途**：列出 API 金鑰（**永不顯示秘密部分**）。唯讀。`--all` 連已撤銷的一起列。

### 3.10 `llmop revoke-key`

**用途**：以 ID 撤銷一把 API 金鑰（ID 從 `llmop keys` 取得）。立即失效，無法復原。

**語法**：`llmop revoke-key ID`

### 3.11 `llmop gateway run` / `llmop gateway init`

**用途**：舊稱的別名。`gateway run` 等同 `serve`，`gateway init` 等同 `init`，其後的參數原樣轉交。
`llmop gateway` 不帶或帶其他動作會印出用法。

### 3.12 `llmop audit`

**用途**：在跑 `llmop serve` 的那台電腦上，自己檢查「外面用不到不該用的東西」。全部通過才把 API 連結交給別人。
結束代碼：沒有 FAIL 是 `0`，有 FAIL 是 `1`；`--json` 印成 JSON。

`llmop audit exposure [--public] [--with-key] [--json]`

| 檢查 | 預期 |
|---|---|
| 兩個入口（8781／8782）在這台電腦的區網 IP 上 | 連不上（只試連，不開埠、不送資料） |
| LLM 伺服器的埠（11434、1234、設定裡本機後端的埠）在區網 IP 上 | 連不上；連得上是 WARN（例如 LM Studio 開了「在區網提供服務」） |
| 通道的目標 | 只有公開入口，絕不是本機入口（管理頁）或 LLM 伺服器 |
| 不帶憑證打公開入口（127.0.0.1；加 `--public` 也經通道網址） | 根路徑、錯的秘密路徑 404；`/v1` 沒 key 或假 key 401；`/e2e/v1` 送垃圾 4xx；`/admin/api` 不存在 |
| `--with-key`：臨時發一把「必須加密」的 key（10 分鐘自動到期） | 走明文 `/v1` 403 `encryption_required`；不是這把 key 的簽章 403；撤銷後 401。做完一定撤銷 |

`llmop audit canary [--scan PATH ...] [--fingerprint KEY_ID] [--timeout 秒] [--json]`

經跑著的節點送一筆**加密**請求，內容含一段隨機測試字串（臨時 key，做完撤銷），再到資料夾
（`server.data_dir`）、`$LLMOP_HOME` 與每個 `--scan` 路徑（例如存下來的紀錄檔）找這段字串：應該找不到。
需要這台電腦有解密端（`llmop decryptor init`、`roles: [gateway, decryptor]`），或用 `--fingerprint` 指定線上解密端的 key_id。
模型伺服器自己（LM Studio、Ollama）的紀錄不在檢查範圍：跑模型的那台本來就必須解開內容。

**範例**：`llmop audit exposure --with-key`、`llmop audit exposure --public`、`llmop audit canary --scan serve.log`

**注意**：`--with-key` 與 `canary` 會在資料庫寫入一把臨時 key 並撤銷它（`llmop keys --all` 看得到，名稱 `llmop-audit (temporary)`）。

---

## 4. 加密模式指令（需要 `secure` 額外套件）

沒有安裝 `secure` 套件時，`llmop decryptor ...` / `llmop client keygen|proxy|chat|models` 會印出一行安裝提示（`pip install "localllm-outsider-provider[secure]"`）而不是錯誤堆疊。
`llmop client` 的 SDK 子指令（4.2 的第二張表）只需要 `[sdk]`。v0.3 起節點指令（`serve`、`init`…）需要 `[server]`，沒裝會印 `pip install "localllm-outsider-provider[server]"`。
這兩組指令的狀態都放在 `$LLMOP_HOME`（見第 5 節），**包含私鑰與 API 金鑰，不可外流或放進雲端同步資料夾**。

### 4.1 `llmop decryptor`

在本機 LLM 伺服器旁執行的解密端。檔案位置：`$LLMOP_HOME\worker\`（`config.json`、`keys.json`、`state.json`）。

| 子指令 | 用途與注意 |
|---|---|
| `init [--backend-type T --backend-url URL] [--gateway-url URL] [--follow-gateway] [--config PATH]` | 建立第一把金鑰（`keys.json`）與 `config.json`，印出 `key_id`（指紋）與 `public_key`。金鑰已存在則不換。`config.json` 不存在時：找得到 `config.yaml`（`--config`、`$LLMOP_CONFIG`、目前資料夾）就寫 `"backends": "gateway"`（沿用它的後端）；給了 `--backend-type/--backend-url` 就寫那個後端（別台電腦用；LM Studio、vLLM、llama.cpp 對應 `openai`，只准本機迴圈位址）；都沒有才寫舊的 Ollama 範本。`config.json` 已存在時，這些選項只更新對應欄位（`--follow-gateway` 改成沿用閘道）。`--gateway-url wss://<API 連結>/worker/ws` 給別台電腦的解密端。 |
| `show-key` | 印出目前金鑰與仍接受的舊金鑰（`key_id`、`public_key`、建立時間）。用戶端釘選的就是這裡的值。 |
| `rotate-key` | 產生新金鑰並設為目前金鑰；舊金鑰仍被接受直到 `prune-keys`。之後要通知用戶端更新釘選值。內建在 `llmop serve` 裡的解密端會自動換上；獨立執行的要**重啟** `llmop decryptor run`。 |
| `prune-keys [--yes]` | **永久刪除**目前金鑰以外的舊私鑰（用它們加密的請求再也解不開）。預設會要求輸入 `yes` 確認；`--yes` 略過確認。內建的自動重新載入；獨立執行的要重啟。 |
| `run [--reg-token TOKEN] [--config PATH]` | 連到閘道並開始服務（模型在別台電腦時用；同一台電腦 `llmop serve` 已內建）。第一次執行（尚無 `state.json`）必須帶 `--reg-token llmop_reg_...`（向閘道管理員索取）；已註冊後會忽略此參數。`backends` 是 `"gateway"` 時讀 `--config`（預設 `$LLMOP_CONFIG` 或 `./config.yaml`）的後端。公布 0 個模型時會印 WARNING 說明怎麼修。 |

```bat
llmop decryptor init
llmop decryptor show-key
llmop decryptor run --reg-token llmop_reg_xxxxxxxx
llmop decryptor rotate-key
llmop decryptor prune-keys --yes
```

對應 `.bat`（portable 版）：`Start-Worker.bat`（檔名沿用舊的；首次自動 `llmop decryptor init` 並開啟編輯 `config.json`，之後 `llmop decryptor run`）。若 `roles` 含解密端，`llmop serve` 會自己帶起解密端，不需另外執行。

### 4.2 `llmop client`

使用者電腦上的加密用戶端。全域選項：`-v` / `--verbose` 輸出除錯紀錄。檔案位置：`$LLMOP_HOME\client\`（`config.json`、`signing_key.json`）。

| 子指令 | 用途與注意 |
|---|---|
| `keygen` | （v0.2 單一設定檔＋代理用；SDK 設定檔改用 `prepare`，見 [SDK.md](SDK.md)）建立簽章金鑰（已存在就沿用），印出 `public_key` 與 `sig_key_id`。把 `public_key` 交給管理員，貼到管理頁該 API 金鑰的「簽章公鑰」欄位，並用 `sig_key_id` 核對。 |
| `proxy` | 在 `127.0.0.1`（預設埠 `8788`，可由 `config.json` 的 `proxy_port` 改）啟動本機 OpenAI 相容代理；其他程式把 `base_url` 指到 `http://127.0.0.1:8788` 即可。 |
| `chat --model NAME [--max-tokens N] PROMPT` | 送出一筆請求並印出回覆。`--model` 必填；`--max-tokens` 預設取 `config.json` 的 `default_max_tokens`（1024）。 |
| `models` | 列出已釘選解密端提供的模型（`模型<TAB>key_id`）；沒有在線解密端時以代碼 1 結束。 |

```bat
llmop client keygen
llmop client models
llmop client chat --model qwen3.5:9b "請用一句話介紹你自己"
llmop client proxy
```

**SDK 的設定檔子指令**（v0.3，只需要 `[sdk]`；每個設定檔在 `$LLMOP_HOME\client\<名稱>\`；`--profile` 預設 `default`；
key 一律在終端機提示輸入、不收命令列參數）。說明見 [SDK.md](SDK.md)。

| 子指令 | 用途與注意 |
|---|---|
| `prepare [--profile P]` | 第一步（加密）：在本機建立這個設定檔的簽章金鑰（已存在就沿用：印 `Reusing the signing key …`，**不會換掉**），印出 `public_key`（43 字元）與 `sig_key_id`（22 字元）；把 `public_key` 交給管理員。之後隨時可以再跑一次看「現在是哪一把」（例如對 `bad_signature` 時） |
| `add --api-link URL [--fingerprint FP] [--encryption required\|optional] [--test] [--profile P]` | 第二步：存下管理員建立的 key（提示輸入）、核對並釘選解密端指紋。指紋對不上就停、不釘選，但連結和 key **已經存下**（`incomplete`），之後用 `pin` 補，不要 `forget` |
| `add-plain --api-link URL [--profile P] [--max-tokens N]` | 明文 key：建明文設定檔 |
| `profiles` | 列出設定檔（API 連結只顯示主機） |
| `set-link [--profile P] [--no-check] URL` | API 連結換了：換成服務提供者給的新連結。**每個設定檔各換一次**；長駐的程式要重開才讀得到 |
| `pin --fingerprint FP [--profile P]` / `unpin KEY_ID [--profile P]` | 核對並釘選／取消釘選解密端公鑰。`add` 在指紋那步失敗後用 `pin` 補（成功印 `已釘選：<指紋>（模型：…）`，`profiles` 變成 `ready`） |
| `self-check [--profile P] [--fix] [--no-send]` | 檔案權限、連結、key、明文與沒簽章的請求是否被拒；**加密設定檔**最後多一項「簽章請求」：先印 `這一步會送出一個 1 token 的請求…`，再用這台電腦真的簽章金鑰送一筆 `max_tokens=1` 的請求（花極少額度），抓得到「管理頁綁的簽章公鑰跟這台不同」（`FAIL  簽章請求…　這把 key 在管理頁綁的簽章公鑰，跟這台電腦的簽章金鑰不同…`，並印出本機的 `sig_key_id`）；額度、過期、連不上等其他錯誤印 `FAIL  簽章請求…　<分類>: <代碼>（說明）`；模型回空白也算通過。`--no-send` 只做唯讀檢查、不送（抓不到綁錯）。明文設定檔不送。有 FAIL 以代碼 1 結束 |
| `forget [--profile P] [--yes]` | 刪掉本機設定檔與簽章私鑰（不撤銷伺服器上的 key；撤銷由管理員在管理頁做） |

### 4.3 用戶端 `config.json` 範例

路徑：`$LLMOP_HOME\client\config.json`（免安裝版為 `data\llmop_home\client\config.json`）。以下全是佔位符：

```json
{
  "gateway_url": "https://<名稱>.trycloudflare.com/<gate>",
  "api_key": "sk-llop-...",
  "pinned_workers": ["<worker 的 public_key（b64u）>"],
  "proxy_port": 8788,
  "default_max_tokens": 1024
}
```

`gateway_url` 是管理員給的 API 連結（含秘密路徑，視同密碼）。API 連結更換後要同步更新。
`pinned_workers` 的值必須由**閘道以外的管道**取得（`llmop decryptor show-key`），這是防止被中間人冒充的關鍵。

---

## 5. 環境變數與 `.bat` 對照

### 環境變數

| 變數 | 作用 |
|---|---|
| `LLMOP_CONFIG` | 預設的 `config.yaml` 路徑（等同全域 `--config` 的預設值）。`.bat` 檔會設成專案根目錄的 `config.yaml`。 |
| `LLMOP_HOME` | 解密端 / client 的狀態根目錄，預設 `~/.llmop`（Windows 即使用者資料夾下的 `.llmop`）。其下 `worker\`、`client\` 放私鑰與設定。免安裝版 `.bat` 會設成 `data\llmop_home`。 |
| `LLMOP_DATA_DIR` | 覆寫 `config.yaml` 的 `server.data_dir`（Docker 映像設為 `/data`）。 |
| `LLMOP_ADMIN_PASSWORD` | `llmop init` 的管理頁密碼預設來源（免互動）。 |
| `LLMOP_IN_CONTAINER` | 程式內有定義（Docker 環境旗標），一般使用者不用設。 |
| `LLMOP_BACKEND_TYPE`、`LLMOP_MODEL` | 僅 portable 版 `_first_run.bat` 讀取，用來預填首次設定問題。 |

### 哪些指令碰到私鑰 / 機敏資料

| 指令 | 讀寫的機敏資料 |
|---|---|
| `init`、`set-password`、`hash-password` | `config.yaml`（含密碼雜湊） |
| `serve`、`tunnel`（含 `rotate-api`）、`keys`、`create-key`、`set-key`、`revoke-key`、`usage` | `data\` 資料庫、API 連結秘密 |
| `worker init/rotate-key/prune-keys/run` | `$LLMOP_HOME\worker\keys.json`（解密端私鑰）、`state.json` |
| `client keygen/proxy/chat/models` | `$LLMOP_HOME\client\signing_key.json`（簽章私鑰）、`config.json`（API 金鑰） |

### `.bat` 對照（`scripts\windows\`；portable 版另有 `scripts\windows\portable\`）

| `.bat` | 實際執行 |
|---|---|
| `Setup.bat` | 建 `.venv`、安裝 llmop、`llmop init`、`llmop check` |
| `Start.bat` | 唯一的啟動檔：`llmop serve`（額外參數會轉傳，例如 `--open`、`--tunnel`）；portable 版固定加 `--open` |
| `Start-With-Tunnel.bat` | `llmop serve --tunnel`，另外檢查並協助安裝 cloudflared（portable 版再加 `--open`） |
| `Check.bat` | `llmop check` |
| `Rotate-API-Link.bat`（portable） | `llmop tunnel rotate-api %*` |
| `Start-Worker.bat`（portable） | 首次 `llmop decryptor init`，之後 `llmop decryptor run %*` |
| `Start-Client-Proxy.bat`（portable） | 首次 `llmop client keygen`，之後 `llmop client proxy` |
| `Command-Prompt.bat`（portable） | 開一個可直接輸入 `llmop ...` 的命令視窗 |

---

## 6. 常見問題

- **`llmop check` 連不上 LM Studio**：埠號不對。以 LM Studio 畫面為準，重新 `llmop init --force --backend-type lmstudio --backend-url http://localhost:<埠號> --model <名稱>`，或直接編輯 `config.yaml` 的 `backends`。
- **`init` 說檔案已存在**：加 `--force`（會留 `.bak`），或改用 `set-password` 改密碼。
- **舊的 `add-user` 去哪了**：v0.4 沒有使用者帳號。舊設定檔的 `accounts` 會被忽略（admin 的密碼雜湊沿用）；在管理頁或用 `create-key` 發 key。
- **加密模式報 `needs the secure extra`**：`pip install "localllm-outsider-provider[secure]"`。
- **`llmop serve` 報 `needs the server extra`**（v0.3 起）：`pip install "localllm-outsider-provider[server,secure]"`。
- **API 連結外流**：立刻 `llmop tunnel rotate-api`，並通知使用者與遠端解密端更新連結。
- **管理頁沒有「解密端」卡、看到的是「佇列與加密」卡**：那是 0.4.0a3 以前的舊版。`llmop --version` 確認後更新，見
  [GETTING_STARTED_PLAIN.md 第 0 節](GETTING_STARTED_PLAIN.md#0-先確認版本舊版畫面跟這份對不上時看這裡)。
- **加密的 `chat` 回 `bad_signature`（`簽章公鑰與標頭的 sig_key_id 不符`）**：管理頁那把 key 綁的簽章公鑰不是用戶端現在那一把。
  用戶端 `llmop client prepare --profile P`（只印出現有的）→ 管理員 `llmop set-key <ID> --sig-key <公鑰>` 或在管理頁換綁 →
  管理頁的「簽章金鑰 ID」要等於用戶端的 `sig_key_id`。見 [GETTING_STARTED_PLAIN.md 6.7](GETTING_STARTED_PLAIN.md#67-加密送出去回-bad_signature簽章公鑰對不上)。
- **會先思考的模型回空白**：`max_tokens` 太小（SDK 預設 4096），建議 8192 以上；明文約 100 秒會被切斷，長回答走加密。
