# 整合指南：管理者怎麼架、整合者怎麼接

這份寫給兩種人：

| 你是 | 你要做的事 | 看哪裡 |
|---|---|---|
| **管理者（manager）** | 架設與維運 llmop：有模型的那台電腦是你的，key 是你發的 | [第一部分](#第一部分管理者-runbook) |
| **整合者（integrator）** | 寫程式或專案去接別人（或自己）的 llmop | [第二部分](#第二部分整合者設計指南) |

llmop 有**兩種用法**，兩部分都照這個分：

| 用法 | 一句話 | 用戶端用什麼接 |
|---|---|---|
| **明文（plain，直連）** | OpenAI 相容的 `/v1`。閘道把請求直接交給模型後端；內容閘道與 Cloudflare 都看得到 | 任何 OpenAI 相容工具，或 `llmop` 的 SDK |
| **加密（e2e，端對端）** | 內容在用戶端加密，只有**解密端（decryptor）**解得開；閘道與 Cloudflare 只看得到「誰、哪個模型、多大」 | 只能用 `llmop` 的 SDK 設定檔 |

這份**不重複**逐步教學。名詞、每一步的畫面與指令輸出在 [GETTING_STARTED_PLAIN.md](GETTING_STARTED_PLAIN.md)（下面簡稱「新手文件」），
這裡給的是**檢查清單、順序、判斷與設計建議**，每一項都連到新手文件的對應小節。
為什麼會有這些建議：[FIELD_REPORT_2026-12.md](FIELD_REPORT_2026-12.md)（第一輪真機整合踩過的坑）。

本文的網址、key、指紋、公鑰**全是假的**：`<API_LINK>` 代表 `https://api.example.test/<secret-path>`，
`<API_KEY>` 代表 `sk-llop-EXAMPLE…`，`<FINGERPRINT>` 代表 22 個字元的解密端指紋，`<SIG_PUBLIC_KEY>` 代表 43 個字元的簽章公鑰。

**先認四個角色**（完整的圖在[新手文件第 1 節](GETTING_STARTED_PLAIN.md#1-一張圖看懂角色)）：

| 角色 | 是什麼 |
|---|---|
| 閘道（gateway） | `llmop serve`：對外的大門，檢查 key、算用量、排隊；管理頁也在這裡 |
| 解密端（decryptor，以前叫 worker） | 握有解密鑰匙的那一部分；同一台電腦時內建在 `llmop serve` 裡 |
| 模型後端（backend） | 真正跑模型的軟體：LM Studio、Ollama… |
| 用戶端（client） | 拿著 key 來用模型的人或程式 |

目錄：
[1.1 明文](#11-明文從零到上線) ·
[1.2 加密](#12-加密從零到上線) ·
[1.3 日常維運](#13-日常維運) ·
[2.1 選介面](#21-選介面) ·
[2.2 逾時與思考型模型](#22-逾時與思考型模型) ·
[2.3 沒有工具的來源](#23-誠實處理沒有工具的來源) ·
[2.4 context window](#24-context-window) ·
[2.5 錯誤分類](#25-錯誤分類對照) ·
[2.6 備援](#26-備援與失敗處理) ·
[2.7 網址會變](#27-網址會變) ·
[2.8 健康檢查](#28-健康檢查與監控) ·
[2.9 上線前檢查表](#29-整合者上線前檢查表)

---

# 第一部分：管理者 runbook

開始之前先確認版本（舊版的畫面與步驟不一樣）：

```
llmop --version
```

```
llmop 0.4.0a4
```

比這個舊就先更新：[新手文件第 0 節](GETTING_STARTED_PLAIN.md#0-先確認版本舊版畫面跟這份對不上時看這裡)。

## 1.1 明文：從零到上線

### 什麼時候選明文

| 情況 | 選明文嗎 |
|---|---|
| 用戶端是現成的 OpenAI 相容工具，不能裝外掛 | 是（只能明文） |
| 內容不敏感、回答短、想最快接起來 | 是 |
| 回答常常很長，或模型會先思考 | **否**，走加密（明文約 100 秒會被切斷，見下面「限制」） |
| 內容不想讓中間的網路服務看到 | **否**，走加密 |

### 需要什麼

- 一台跑得動模型的電腦，LM Studio 或 Ollama 開著、模型載入了。
- `llmop`（免安裝版或 `pip install "<wheel>[server]"`）。
- `cloudflared`（開通道用）。

### 檢查清單

- [ ] 模型軟體開著。**LM Studio 的埠號以它畫面上的為準**，不一定是 1234（[新手文件 4.2](GETTING_STARTED_PLAIN.md#42-先把模型打開)）
- [ ] `llmop init --backend-type lmstudio --backend-url http://127.0.0.1:<埠號> --model <模型名稱>`（[4.3](GETTING_STARTED_PLAIN.md#43-建立設定檔llmop-init)）
- [ ] `llmop check` 最後一行是 `All good.`（[4.4](GETTING_STARTED_PLAIN.md#44-檢查連不連得到模型)）
- [ ] `llmop serve --open`（免安裝版 `Start.bat`），管理頁 `http://127.0.0.1:8781/` 登得進去（[4.5](GETTING_STARTED_PLAIN.md#45-啟動)）
- [ ] 打開通道，`llmop tunnel show-api` 印出 `https://` 開頭的連結（[4.6](GETTING_STARTED_PLAIN.md#46-開通道讓外面連得到)）
- [ ] `llmop audit exposure` 最後一行是 `OK - nothing exposed that should not be.`（[4.9](GETTING_STARTED_PLAIN.md#49-對外之前檢查一次)）
- [ ] 建 key（下一小節），**自己先測一次**（再下一小節）
- [ ] 私下把「API 連結＋key」交給用戶端，並告訴他下面「要告訴用戶端的三件事」

### 怎麼建 key

管理頁「API Keys」→「建立 API Key」。每一格怎麼決定：

| 欄位 | 怎麼填 | 說明 |
|---|---|---|
| 名稱 | 誰＋哪個程式，例如 `alice-bot` | **每個人、每個程式各一把**。上限是每把 key 各算各的；兩個程式共用一把就共用同一桶額度，出事也只能一起撤銷 |
| 等級（tier） | 一般用 `standard`；輕量用 `light` | 各等級的數字在 [README「每把 key 的上限與冷卻」](../README.md#每把-key-的上限與冷卻)。超過回 429 |
| 端對端加密 | **可選**（`optional`） | 明文用的 key 選這個。「必須加密」的 key 不能走明文 |
| 可用模型 | 通常留空（全部） | 要限制才填。規則見 [ADMIN_API.md 的「Model allowlist」](ADMIN_API.md#model-allowlist-per-key-v040a2) |
| 到期時間（在「進階」裡） | 試用就設；長期用留空 | 到期後回 401 `key_expired`。**設了就記在行事曆上**，不然到期那天用戶端會突然全部失敗。指令 `llmop create-key` 沒有這個選項，只能在管理頁設 |

指令版（沒有到期時間）：

```
llmop create-key alice-bot --tier standard
```

```
[OK] created key_0123456789abcdef (alice-bot), tier standard
     API key: sk-llop-EXAMPLE…
     (shown only once - send it to the user privately)
```

key **只顯示這一次**。

### 怎麼確認（交出去之前自己測）

用另一個視窗（cmd；PowerShell 請把 `curl` 打成 `curl.exe`）：

```
curl -H "Authorization: Bearer <API_KEY>" <API_LINK>/v1/me
```

```json
{
  "object": "key",
  "key": {"id": "key_0123456789abcdef", "name": "alice-bot", "display": "sk-llop-...xxxx",
          "expires_at": null, "encryption": "optional"},
  "models": ["example-model"],
  "quota": { "…": "剩餘量、冷卻到什麼時候" }
}
```

`/v1/me` 不花 token 額度。看三件事：回 200、`expires_at` 是你要的、`models` 不是空的。

```
curl -H "Authorization: Bearer <API_KEY>" <API_LINK>/v1/models
```

```json
{"object": "list",
 "data": [{"id": "example-model", "object": "model", "context_length": 32768}]}
```

（節錄。`context_length` 只有後端知道時才有；LM Studio 給的是**目前載入**的長度。）

最後真的問一句，確認有字回來（思考型模型 `max_tokens` 要給大，見下面）：

```
curl -H "Authorization: Bearer <API_KEY>" -H "Content-Type: application/json" -d "{\"model\":\"any\",\"max_tokens\":8192,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}" <API_LINK>/v1/chat/completions
```

回應是 OpenAI 的 chat completion；`choices[0].message.content` 有字就通了。

### 限制（一定要告訴用戶端的三件事）

1. **約 100 秒上限。** 明文對外預設不串流；回答超過約 100 秒，Cloudflare 會切斷（HTTP 524）。
   實測一台約 46 token／秒的機器，大約 4600 個輸出 token 就是極限。長回答請走加密，或你開公開串流（`config.yaml` 的 `server.public_stream: true`，用戶端也要開串流）。
2. **思考型模型要大的輸出上限。** 會先思考的模型，簡單問題也要 1500–3500 個輸出 token 才開始寫答案；
   `max_tokens` 給 1024 或 4096 常常回**空白**。請用戶端給 **8192 以上**（[新手文件第 12 節](GETTING_STARTED_PLAIN.md#12-會先思考的模型thinkingreasoning)）。
   你在等級設了「單次回覆的輸出上限」（`max_output_tokens`）的話，用戶端要的值會被壓到那個數字，不要設得比 8192 小。
3. **快速通道的網址會變。** 見 [1.3](#13-日常維運)。

### 常見故障（明文）

| 用戶端看到 | 原因 | 你（管理者）做什麼 |
|---|---|---|
| 401 `key_expired` | key 到期了 | 「API Keys」展開那把 key 改「到期時間」，或建新的 |
| 401 `invalid_api_key` | key 貼錯、不完整 | 請他重貼；確認連結和 key 是同一台伺服器的 |
| 403 `key_disabled` | 你暫停了這把 key | 重新啟用（`llmop set-key <ID> --enable`） |
| 403 `encryption_required` | 他拿「必須加密」的 key 走明文 | 給他一把「可選」的 key，或請他改走加密（1.2） |
| 429＋`Retry-After` | 這把 key 的用量桶或每分鐘次數用完 | 等就會好；常常發生就調等級，或看是不是好幾個程式共用一把 key |
| 524，或約 100 秒斷掉 | 回答太久 | 請他走加密、縮小 `max_tokens`，或你開公開串流 |
| 回答空白 | 思考型模型＋輸出上限太小 | 請他把 `max_tokens` 調到 8192 以上；檢查等級的 `max_output_tokens` |
| 404 而且不是 JSON／「API 連結已更換」 | 通道網址換了 | 給他新連結（1.3） |
| 502 `backend_error`、504 `backend_timeout` | 模型軟體沒回應或關了 | 看 LM Studio／Ollama 是不是還開著、模型有沒有載入；`llmop check` |

完整對照：[新手文件第 8 節](GETTING_STARTED_PLAIN.md#8-常見錯誤對照表)。

## 1.2 加密：從零到上線

### 什麼時候選加密

- 內容不想讓 Cloudflare 與中間的網路看到。
- 回答很長、或模型會先思考：加密走「先收件、之後回來問好了沒」（輪詢），**不受 100 秒限制**。
- 用戶端可以裝 `llmop` 的 SDK（不能裝的工具只能用明文）。

注意：解密端與閘道在同一台電腦時，那台電腦的主人還是看得到內容（模型一定要看到原文）。加密擋的是中間的網路。
安全邊界全文：[secure/SECURITY.md](secure/SECURITY.md)。

### 解密端放哪裡

| | 同一台電腦（內建，建議） | 另一台電腦 |
|---|---|---|
| 什麼時候用 | 模型和 `llmop serve` 在同一台 | 模型在別台，或不想把解密鑰匙放在對外的那台 |
| 要做什麼 | 通常什麼都不用做：`llmop init` 已經開好。舊安裝在管理頁「連線 → 解密端」卡打開開關 | 在那台跑 `llmop decryptor init …` ＋ `llmop decryptor run --reg-token …` |
| 需要註冊碼嗎 | **不需要** | 需要（管理頁「設定 › 解密端 › 新增別台電腦的解密端」；一次性、1 小時過期） |
| 模型後端設定 | 沿用 `config.yaml`，不用另外設 | 那台電腦自己的後端 |
| API 連結換了 | 不受影響 | 要改它的 `gateway_url` 並重開 |
| 步驟 | [新手文件 5.2](GETTING_STARTED_PLAIN.md#52-最常見同一台電腦什麼都不用做) | [新手文件 5.4](GETTING_STARTED_PLAIN.md#54-模型在另一台電腦才需要註冊碼) |

**同一台電腦只留一個解密端。** 升級前另外開過 `llmop worker run`（或 `Start-Worker.bat`）的，改用內建之後要把那個視窗關掉；
兩個並存時實測舊的那個會不斷被斷線重連、公布 0 個模型（[事件 6](FIELD_REPORT_2026-12.md#6-舊的外部解密端程序沒關跟內建的打架)）。

**註冊碼不是指紋。** 註冊碼（`llmop_reg_` 開頭）只給「別台電腦的解密端」報到用，用戶端永遠不會拿到；
指紋是 22 個字元（[新手文件第 2 節](GETTING_STARTED_PLAIN.md#三樣最容易搞混的註冊碼--指紋--簽章公鑰)）。

### 每一位用戶端：誰交什麼給誰

| 方向 | 東西 | 長相 | 是祕密嗎 | 用什麼管道 |
|---|---|---|---|---|
| 用戶端 → 你 | **簽章公鑰** | 43 個字元 | 不是 | 一般訊息就可以；但要確定真的是他本人給的 |
| 你 → 用戶端 | **API 連結** | `https://…/<secret-path>` | **是** | 私訊（管道甲） |
| 你 → 用戶端 | **「必須加密」的 key** | `sk-llop-…` | **是**，只顯示一次 | 私訊（管道甲），可以跟連結一起 |
| 你 → 用戶端 | **解密端指紋** | 22 個字元 | 不是，但不能被掉包 | **另一個管道**（當面、電話、另一個通訊軟體），不要跟連結、key 放同一則訊息 |

為什麼指紋要走另一個管道：它是用戶端確認「幫我解密的真的是你那台」的唯一依據。跟連結走同一條路被人改掉，用戶端就會把內容加密給別人。

### 交付順序（不能換）

| 步 | 誰 | 做什麼 | 看到什麼算過 |
|---|---|---|---|
| 0 | 你 | 管理頁「連線 → 解密端」卡 | 徽章是「上線」、「公布的模型」**不是 0**、頁面最上面沒有紅字 |
| 1 | 用戶端 | `llmop client prepare --profile <名稱>` | 印出 `public_key:`（43 字元）與 `sig_key_id:`（22 字元） |
| 2 | 用戶端 → 你 | 把 `public_key` 交給你 | — |
| 3 | 你 | 「API Keys」→「建立 API Key」→「端對端加密」選**必須加密** → 貼公鑰 → 建立；抄下 key | 建好的視窗列出 API 連結、指紋與用戶端要打的指令 |
| 4 | 你 | 點那把 key 的名稱展開，看「簽章金鑰 ID」 | 跟用戶端第 1 步印的 `sig_key_id` **一字不差**（請他唸給你聽或貼給你） |
| 5 | 你 → 用戶端 | 管道甲：API 連結＋key；管道乙：指紋 | — |
| 6 | 用戶端 | `llmop client add --profile <名稱> --api-link <API_LINK> --fingerprint <FINGERPRINT> --test` | `Decryptor fingerprint matches; pinned: …`、`transport: e2e  status: ready` |
| 7 | 用戶端 | `llmop client self-check --profile <名稱>` | 全部 `PASS`，包含最後一項「簽章請求」 |
| 8 | 你 | 管理頁看這把 key 的用量 | 多了一筆極小的用量（第 7 步的 1 token 請求） |

第 0 步沒過不要往下做：解密端 0 個模型時，第 6 步一定失敗（`fingerprint_mismatch`）。修法在
[新手文件 5.3](GETTING_STARTED_PLAIN.md#53-解密端公布-0-個模型加密連不上的頭號原因)。

第 7 步的「簽章請求」是 0.4.0a4 之後才加的（目前在 `master-init`，尚未發版）。用戶端的 `llmop` 是 0.4.0a4 時沒有這一項，
改成請他用 [新手文件第 11 節第 8c 步](GETTING_STARTED_PLAIN.md#11-一台電腦同時當閘道解密端用戶端照這個順序測)的程式真的問一句。

**提醒用戶端兩件事**：

- **不要 `forget`。** 它會連簽章私鑰一起刪，交給你的公鑰就作廢。指紋沒對上用 `pin` 補；`bad_signature` 請你換綁。
- 輸出上限給 8192 以上（思考型模型）。

### 怎麼驗證

| 驗什麼 | 怎麼驗 | 預期 |
|---|---|---|
| 解密端在線、有模型 | 管理頁「連線 → 解密端」卡 | 「上線」、模型數 ≥ 1 |
| key 有效（不花額度） | `curl -H "Authorization: Bearer <加密 key>" <API_LINK>/v1/me` | **403** `encryption_required`＝有效而且只能走加密；401 `key_expired` 等＝有問題 |
| 簽章公鑰綁對了 | 用戶端 `llmop client self-check --profile <名稱>` | 最後一行 `PASS  簽章請求（用這台電腦的簽章金鑰送 1 token）…` |
| 真的問得到 | 用戶端程式 `client.chat(...)`，`max_tokens=8192` | 有回答 |

**明文會通不代表加密會通**，兩條路是分開的；每一條都要各自驗。

### 故障對照（加密）

| 用戶端看到 | 原因 | 你做什麼 | 用戶端做什麼 |
|---|---|---|---|
| `fingerprint_mismatch`：伺服器沒有公布這個指紋的金鑰 | 解密端沒上線；**上線但 0 個模型**；指紋打錯；把註冊碼當指紋 | 看「解密端」卡；0 個模型照新手文件 5.3 修 | 確認指紋是 22 個字元；修好後 `llmop client pin --profile <名稱> --fingerprint <FINGERPRINT>`。**不要 `forget`** |
| `fingerprint_mismatch`：指紋不符，可能被調包 | 伺服器給的公鑰跟指紋對不起來 | 用另一個管道重新核對指紋 | **停下來**，不要繼續 |
| `models()` 是空的 | 沒有解密端在線，或 0 個模型 | 同第一列 | 等你修好 |
| `models()` 會通、`chat()` 回 `bad_signature` | key 上綁的簽章公鑰不是他現在這一把（他 `forget` 過、你貼了舊的、換了電腦） | 「API Keys」→ 那把 key →「使用者的簽章公鑰」換成他現在的 `public_key` → 儲存 → 核對「簽章金鑰 ID」 | `llmop client prepare --profile <名稱>`（只印現有的，不會換掉）把 `public_key` 給你。步驟：[新手文件 6.7](GETTING_STARTED_PLAIN.md#67-加密送出去回-bad_signature簽章公鑰對不上) |
| `unauthorized` | 加密入口不細分：key 無效、**過期**、撤銷、暫停都回這個 | 管理頁看那把 key 的狀態 | `GET <API_LINK>/v1/me`：401 `key_expired` 就是過期 |
| 429 `quota_exceeded`＋`Retry-After` | 用量桶或每分鐘次數用完（加密入口的碼比較粗） | 常發生就調等級 | 等 `Retry-After` 秒 |
| `model_unavailable`：沒有任何已釘選的解密端在線上 | 解密端現在不在線，或換過金鑰 | 確認解密端開著；換過金鑰就給新指紋 | 用新指紋 `pin` |
| `stale_timestamp` | 兩邊時鐘差超過 5 分鐘 | 檢查這台的時間 | 打開「自動設定時間」 |
| `link_changed`：API 連結已更換 | 通道網址換了 | 給新連結（1.3） | 每個設定檔 `set-link`，重開長駐程式 |

## 1.3 日常維運

### 通道網址換了

**什麼時候會換**：快速通道（quick tunnel）每次 cloudflared 啟動都換主機名稱：重開 `llmop serve`、重開機、通道開關關了再開、
cloudflared 斷線被自動重啟都算。秘密路徑不變（除非你輪替）。

**怎麼知道換了**：管理頁「連線」最上面紅字「對外網址換了，之前給出去的已經失效」（你按過複製之後才會提醒）。

**換了之後照這張清單通知**：

- [ ] 管理頁「連線 → 公開通道」按複製（或 `llmop tunnel show-api`）拿到新連結
- [ ] 私下通知**每一位**用戶端：「連結換了，新的是 …；key、指紋、簽章金鑰都不用換」
- [ ] 提醒他們：**每個**設定檔各 `llmop client set-link --profile <名稱> <API_LINK>`；`.env` 的 Base URL 改成 `<API_LINK>/v1`；**長駐的程式要重開**
- [ ] 別台電腦的解密端：改 `gateway_url`（`llmop decryptor init --gateway-url wss://<新連結>/worker/ws`）並重開。同一台的內建解密端不受影響

**根本解法：具名通道（named tunnel）**。用自己的網域設 Cloudflare 具名通道，網址就固定了：`config.yaml` 的
`tunnel.mode: named`、`tunnel.public_url: https://llm.example.com`、`tunnel.token: env:CLOUDFLARE_TUNNEL_TOKEN`
（token 從環境變數讀，不寫進檔案）。快速通道只適合試用。細節：[新手文件 4.6](GETTING_STARTED_PLAIN.md#46-開通道讓外面連得到)。

### 換 key、撤銷、輪替連結

| 情況 | 做什麼 | 用戶端要做什麼 |
|---|---|---|
| 暫時不讓某人用 | 暫停：管理頁那把 key 關掉啟用，或 `llmop set-key <ID> --disable`（回 403 `key_disabled`，可以再開） | 沒有 |
| key 外流、或某人不用了 | 撤銷：`llmop revoke-key <ID>`（救不回來） | 要繼續用就拿新 key 重建設定檔 |
| key 快到期 | 展開那把 key 改「到期時間」（留空＝永不過期） | 沒有 |
| 額度不夠 | 改等級（`llmop set-key <ID> --tier vip`）或管理頁自訂上限；要立刻解除冷卻 `llmop set-key <ID> --reset-usage` | 沒有 |
| 用戶端換了簽章金鑰（`bad_signature`） | 換綁公鑰（管理頁，或 `llmop set-key <ID> --sig-key <SIG_PUBLIC_KEY>`）並核對「簽章金鑰 ID」 | 送一次確認 |
| **API 連結**外流 | `llmop tunnel rotate-api`（舊連結立刻失效；`--grace 600` 讓舊的再通 10 分鐘） | 照上面「通道網址換了」；key 不用換 |
| 解密端私鑰可能外流、或定期更換 | `llmop decryptor rotate-key` → 新指紋交給用戶端 → 都換好後 `llmop decryptor prune-keys` | `llmop client pin --profile <名稱> --fingerprint <新指紋>` |

### 監看

| 看什麼 | 在哪裡 | 正常的樣子 |
|---|---|---|
| 通道 | 管理頁「連線 → 公開通道」；`llmop tunnel status` | 開著；「自動重啟次數」沒有一直增加（每加 1，網址就換了一次） |
| 解密端 | 管理頁「連線 → 解密端」卡；啟動視窗 | 「上線」、模型數 ≥ 1、沒有 `announces 0 models` 的 WARNING |
| 模型後端 | 管理頁「連線 → LLM 後端」卡；`llmop check` | 列得出模型 |
| 每把 key 的用量與冷卻 | 管理頁「API Keys」；`llmop usage` | 沒有 key 長期卡在冷卻 |
| 程式要讀狀態 | `GET /admin/api/status`（只在本機，[ADMIN_API.md](ADMIN_API.md#get-adminapistatus)） | `tunnel.status` 是 `ready`；`decryptor` 沒有問題；`backend.ok` 是 `true` |
| 對外有沒有開錯東西 | `llmop audit exposure` | 最後一行 `OK` |

### 備份哪些檔

| 檔案／資料夾 | 裡面是什麼 | 沒了會怎樣 |
|---|---|---|
| `config.yaml` | 後端、等級、通道模式、管理密碼雜湊 | 要重新 `llmop init` |
| 整個 `data/`（`server.data_dir`） | 資料庫（key 的雜湊、用量）、秘密路徑 | **所有 key 作廢**、API 連結的秘密路徑換掉 |
| `$LLMOP_HOME/worker/`（免安裝版 `data\llmop_home\worker\`） | 解密端私鑰（`keys.json`）、註冊狀態（`state.json`） | **指紋換掉**，每位加密用戶端都要重新 `pin` |
| 具名通道的 token | 在環境變數裡 | 要到 Cloudflare 重拿 |

這些都含祕密或私鑰：備份放在只有你拿得到的離線位置，**不要**放雲端同步資料夾、不要 commit。

### 升級

1. 記下現在的版本（`llmop --version`）與解密端指紋（管理頁「解密端」卡）。
2. 關掉 `llmop serve`，以及任何另外開的解密端視窗。
3. 照安裝方式更新（免安裝版／pip／git 三種的指令在[新手文件 0.3](GETTING_STARTED_PLAIN.md#03-舊版先更新)）；
   免安裝版要把 `config.yaml` 與整個 `data` 複製到新資料夾。
4. `llmop --version` 是新版本；重開 `llmop serve`。
5. 確認：管理頁左下角的版本、解密端指紋**跟第 1 步一樣**、模型數 ≥ 1、`llmop audit exposure` 是 `OK`。
6. 快速通道的話，重開之後網址換了：照上面的清單通知。
7. 每一版改了什麼：[CHANGELOG.md](../CHANGELOG.md)。

---

# 第二部分：整合者設計指南

你要寫一個程式（bot、agent、桌面工具）去用 llmop。下面每一節先給**結論**，再給理由。

## 2.1 選介面

| 你要 | 用什麼 | 你的專案裡要存什麼 |
|---|---|---|
| **加密** | **只能**用 `llmop.sdk` 的設定檔：`Client.from_profile("<名稱>")`。**不要自己實作協定**（信封、簽章、輪詢、指紋核對都在 SDK 裡，自己寫錯了就是安全問題） | 只有**設定檔名稱** |
| **明文**，Python | `llmop.sdk`（建議：錯誤已經分類好），或任何 OpenAI 相容的函式庫 | 設定檔名稱；或 Base URL＋key（放環境變數） |
| **明文**，其他語言或現成工具 | 任何 OpenAI 相容工具：Base URL＝`<API_LINK>/v1`，API key＝`<API_KEY>` | Base URL＋key（放環境變數或工具自己的密碼欄） |
| 已經在用 ntu_easy_llm | 它的 `remote/api_key/llop` 來源，只寫設定檔名稱（例如 `"llop_profile": "home"`） | 只有設定檔名稱 |

**金鑰不進你的專案。** API key 與簽章私鑰存在使用者資料夾的 SDK 設定檔裡（`$LLMOP_HOME/client/<名稱>/`，`LLMOP_HOME` 沒設時是家目錄下的 `.llmop`），
不在你的專案資料夾、不在 `.venv`、**不進 repo**。你的設定檔與程式碼只寫設定檔名稱。

這個安排的幾個後果（設計時要知道）：

- 同一個作業系統使用者底下的所有程式**共用**同一份設定檔。
- 你的程式用**別的使用者**執行（例如 Windows 服務用系統帳號）會找不到設定檔（`profile_not_found`）。用同一個使用者執行，
  或替它設 `LLMOP_HOME` 環境變數。
- 沒有 `.venv` 也能用，只要 Python 環境裝了 `llmop` 套件（`[sdk]`）。
- 簽章私鑰只此一份。不要在你的程式裡替使用者呼叫 `forget()`。

最小的程式：

```python
from llmop.sdk import Client, SdkError

try:
    with Client.from_profile("home") as client:
        reply = client.chat({"messages": [{"role": "user", "content": "你好"}]}, max_tokens=8192)
        print(reply["choices"][0]["message"]["content"])
except SdkError as e:
    print(f"錯誤（{e.kind_hint}）{e.code}：{e.message}")
```

公開介面全表：[SDK.md 第 8 節](SDK.md#8-公開介面v03-凍結)。SDK 不支援串流（`stream: true` 會被拒）。

## 2.2 逾時與思考型模型

**結論：**

1. 回覆上限（`max_tokens`）**不要寫死 1024**。預設 **8192 以上**。
2. 收到**空白**而且 `finish_reason` 是 `length` → 用更大的上限**自動重試**，最多 2 次。
3. 明文重試前先**估時間**；估計會超過約 95 秒就不要重試，直接建議改走加密。
4. 逾時做成**使用者可以設定**，每個來源一個值，加密與明文的預設不同。
5. 錯誤訊息講**真正的原因**。

**為什麼**：會先思考的模型，回答前先「想」一大段，想的部分也算輸出 token。實測簡單的問題就用掉 1500–3500 個。
上限太小時 token 在思考階段用完，`content` 是空字串、`finish_reason` 是 `length`，沒有任何錯誤。
SDK 設定檔的預設是 4096，也常常不夠，所以**每次呼叫都明確給 `max_tokens`**。

**判斷「空白」**：以 `content` 去掉空白後是空的為主；`finish_reason` 是 `length` 表示被上限切掉。
（部分後端可能用別的值表示「還在思考就被切」，所以不要只認 `length` 一個字串；內容是空的就當成沒回答。）

**重試的做法（示意）**：

```python
LADDER = [8192, 16384, 32768]      # 第一次、重試 1、重試 2
CLOUDFLARE_LIMIT = 95              # 明文：留 5 秒餘裕

def ask(client, body, *, plain: bool, tokens_per_second: float):
    for max_tokens in LADDER:
        if plain and max_tokens / tokens_per_second > CLOUDFLARE_LIMIT:
            raise TooLongForPlain("這個回答明文來不及，請改用加密的來源")
        reply = client.chat(body, max_tokens=max_tokens)
        choice = reply["choices"][0]
        if (choice["message"].get("content") or "").strip():
            return reply
        # 空白：加大再試
    raise EmptyReply("模型一直沒有回出字")
```

- `tokens_per_second` 用你自己量到的值：`usage.completion_tokens ÷ 花掉的秒數`，每次成功都更新。還沒量到時保守估 30–40。
- 例：46 token／秒的機器，95 秒大約 4300 個 token；明文給 8192 就**可能**撞到 100 秒（要看這次實際寫多少）。
- **注意總時間**：三次加起來可能很久。告訴使用者「正在用更大的上限重試（第 2 次）」，並給他取消的方法。
- 伺服器的等級可能設了單次輸出上限：加大之後還是一樣的空白、`usage.completion_tokens` 沒有變多，就停止重試，
  告訴使用者「服務提供者限制了單次輸出」。

**逾時的預設值**：

| 來源種類 | 建議預設 | 為什麼 |
|---|---|---|
| 明文（經 Cloudflare） | **95 秒**，而且不讓使用者設超過 100 | 超過 100 秒 Cloudflare 一定切斷，設再長也沒有用 |
| 加密 | **600 秒**（可以調到 1800） | 輪詢不受 100 秒限制；SDK 的整體期限預設 1800 秒（`chat(..., deadline=…)`） |
| 同一台電腦的本機 `/v1`（不經通道） | 600 秒 | 沒有中繼站 |

把這個值放在**每個來源各自**的設定裡，不要全專案共用一個數字。

**錯誤訊息要分三種**，不要都寫成「超過 N 秒沒回」：

| 實際發生的事 | 怎麼認 | 訊息該怎麼說 |
|---|---|---|
| 中繼站切斷 | HTTP 524；SDK：`kind_hint == "timeout"` 而且 `status == 524` | 「回答太久，被中繼站（Cloudflare）在約 100 秒切斷。請改用加密的來源，或縮短回答。」**調長逾時沒有用** |
| 你自己的逾時到了 | 你的計時器先到 | 「等了 N 秒還沒好（這是本程式的設定，可以在設定裡調長）。」 |
| 伺服器那邊沒回 | 504 `backend_timeout`、502 `backend_error`；或 `offline` | 「服務提供者那邊的模型沒有回應，請通知他。」 |

## 2.3 誠實處理沒有工具的來源

**結論：這個來源不能用工具時，回覆不能看起來像動作成功了。**

你的程式如果會讓模型「做事」（記帳、建提醒、寄信…靠工具／function calling），就會遇到兩種情況：

- 模型後端不支援工具（或那個模型不會用）。
- 使用者在這個來源把工具關掉了。

這時把「幫我記一筆 120 元午餐」原樣丟給模型，它很可能回「好的，已經幫你記好了」。**其實什麼都沒做。**

三種做法，照可靠度排：

| 做法 | 怎麼做 |
|---|---|
| **A（建議）：動作類的請求不交給它** | 程式先判斷這句是不是要執行動作；是的話，這個來源沒有工具就直接告訴使用者「目前的來源（＜名稱＞）不能執行動作，這句沒有被處理」，並給換來源的選項（[2.6](#26-備援與失敗處理)） |
| **B：明講沒有執行** | 仍然讓它回答，但程式在回覆**最上面**加一行固定文字：「（這個來源不能執行動作：下面只是文字回覆，沒有記帳、沒有修改任何東西）」。這一行由**程式**加，不是叫模型自己說 |
| **C：靠提示詞叫模型別假裝** | 不夠。可以當輔助，不能當唯一的防線 |

檢查：關掉工具之後問一句動作類的話，畫面上**不可以**出現沒有但書的「已記帳／已完成／已送出」。

## 2.4 context window

**結論**：用 `GET /v1/models` 的 `data[].context_length`；沒有就保守猜、從錯誤學；**不要把這個參數丟給終端使用者設定**。

- 明文：`GET <API_LINK>/v1/models` 每個模型可能帶 `context_length`。SDK 是 `client.models()` 回傳的 `ModelEntry.context_length`。
- 這個欄位是**選填**的：後端是 LM Studio 時才有，值是 LM Studio **目前載入**的長度（不是模型的最大值）；管理者重新載入模型它就會變。
  沒載入、或後端不知道時沒有這個欄位（SDK 是 `None`）。
- **加密路線目前沒有**（`/e2e/v1/models` 不帶；SDK 回 `None`）。

沒有值的時候：

1. 保守猜一個（例如 8192 個 token），把輸入裁到這個數字以內，並留下輸出要用的空間。
2. 伺服器回 **400 `context_length_exceeded`** 就表示猜太大：把猜的值調小（例如減半）再裁一次重送，並記住新的值。
3. 每次啟動、或每隔一段時間重新讀一次 `/v1/models`（列模型不扣 token，但算進每分鐘請求數，不要每一輪對話都問）。

後端是 Ollama 時要特別小心：它的預設 context 很小，超過會**靜默截掉前面的內容**，不會報錯。這是管理者那邊要設定的事
（`config.yaml` 後端的 `context_size`，見 [README「一定要知道的限制」](../README.md#一定要知道的限制)）；設了之後 `/v1/models`
的 `context_length` 就是這個數字，整合者照它裁輸入即可。整合者能做的是不要假設 context 很大，並讓每一輪送出的開頭（系統提示、
工具定義、之前的對話）一字不差，後端才能重用已經算過的部分。

## 2.5 錯誤分類對照

用 SDK 的話，看 `SdkError.kind_hint`（十種之一）就夠決定怎麼辦；需要更細才看 `code`。直接打 HTTP 的話，看狀態碼與回應 JSON 的 `error.code`。

**規則：錯誤碼優先於 HTTP 狀態。** 同樣是 403，`key_disabled` 是 `auth`，`encryption_required` 是 `bad_request`。

| `kind_hint` | 常見的碼（HTTP） | 意思 | 自動重試？ | 換備援來源？ | 跟使用者說 |
|---|---|---|---|---|---|
| `auth` | `key_expired`、`key_revoked`、`invalid_api_key`（401）；`key_disabled`（403）；加密入口的 `unauthorized`（401） | key 不能用 | **不要** | 可以（照 2.6 問過） | 「key 過期／被停用，請聯絡服務提供者」。加密入口分不出原因時用 `client.me()` 查 |
| `rate` | `rate_limit_exceeded`、`tokens_limit_exceeded`（429＋`Retry-After`） | 太頻繁，或這個時段的 token 用完；時間過了就恢復 | 等 `retry_after` 秒再試；超過你願意等的時間就不要等 | 可以 | 「額度暫時用完，約 N 分鐘後恢復」 |
| `quota` | 加密入口的 `quota_exceeded`（429＋`Retry-After`） | 同上（加密入口的碼比較粗）。有 `retry_after` 就是等一下會好 | 同上 | 可以 | 同上 |
| `timeout` | Cloudflare 524；`backend_timeout`（504）；SDK 的整體期限 | 太久 | **不要原樣重試**（明文 524 再試一次還是 524）。可以縮小輸出再試，或改走加密 | 可以 | 見 2.2 的三種說法 |
| `offline` | 連不上；Cloudflare 530；非 JSON 的 502；`worker_disconnected`；`model_unavailable`（沒有解密端在線） | 伺服器沒開、通道沒開、解密端斷線 | 隔幾秒試 1–2 次 | 可以 | 「連不上服務，請通知服務提供者」 |
| `server` | `backend_error`（502）、`internal_error`（500）、佇列滿（503） | 伺服器那邊的錯 | 隔幾秒試 1 次 | 可以 | 「服務那邊出錯」 |
| `link_changed` | 秘密路徑回 404（不是 JSON） | API 連結換了 | **不要** | 可以 | 「API 連結已更換，請向服務提供者拿新連結」，並給換連結的入口（2.7） |
| `trust` | `bad_signature`、`fingerprint_mismatch`、`not_pinned`、`decrypt_failed` | 加密的信任問題 | **不要** | **不要自動換**（見下） | `bad_signature`：「簽章公鑰對不上，請服務提供者換綁」；指紋不符：「請停下來跟服務提供者核對指紋」 |
| `bad_request` | `encryption_required`（403）、`model_not_found`（404）、`context_length_exceeded`（400）、`stale_timestamp`、`profile_not_found` | 請求或設定有問題 | **不要**（`context_length_exceeded` 例外：裁短再送，見 2.4） | 不用 | 照碼說明：設定檔名稱打錯、key 只能走加密、電腦時間不準… |
| `unknown` | 其他 | — | 不要 | 可以（問過） | 把 `code` 與 `message` 原樣顯示 |

幾個容易做錯的地方：

- **`trust` 不可以自動換來源後默默繼續。** 它可能代表有人在中間動手腳。停下來，讓使用者知道。
  （最常見的 `bad_signature` 其實是公鑰綁錯，不是攻擊，但處理方式一樣是停下來請管理者換綁。）
- **`models()` 成功不代表 `chat()` 會成功。** 列模型不檢查簽章；綁錯公鑰時只有 `chat()` 失敗。
- **429 一定看 `Retry-After`**（SDK：`e.retry_after`）。可能是幾秒，也可能是幾十分鐘。不要用固定間隔狂試，那只會一直吃每分鐘的請求數。
- **同一把 key 的額度是共用的。** 你的程式開了好幾個 worker、或跟別的程式共用一把 key，會互相把桶吃空。
- **403 `encryption_required` 表示 key 是有效的**，只是不能走明文。不要把它報成「key 無效」。
- **502 與 524 不一樣。** 502 是模型後端出錯或通道沒通，等一下可能就好；524 是回答太久，等再久也一樣。

直接打 HTTP 時的最小對照：

| HTTP | `error.code` | 處理 |
|---|---|---|
| 401 | `key_expired`／`key_revoked`／`invalid_api_key` | 不重試，通知使用者 |
| 403 | `key_disabled` | 不重試，通知使用者 |
| 403 | `encryption_required` | 設定錯了：這把 key 要用 SDK 走加密 |
| 404（JSON） | `model_not_found` | 模型名稱不對，或這把 key 不能用這個模型 |
| 404（不是 JSON） | — | API 連結換了 |
| 400 | `context_length_exceeded` | 裁短輸入再送 |
| 429 | `tokens_limit_exceeded`／`rate_limit_exceeded` | 等 `Retry-After` 秒 |
| 502 | `backend_error` | 隔幾秒試 1 次，還不行就通知 |
| 504 | `backend_timeout` | 模型後端太久沒進展；通知 |
| 524 | （Cloudflare 的頁面，不是 JSON） | 回答太久：縮短或改走加密 |
| 530 | （Cloudflare 的頁面） | 通道沒在跑：通知服務提供者 |

SDK 的完整分類表：[SDK.md 第 4 節](SDK.md#4-錯誤)。加密入口的錯誤碼：[secure/PROTOCOL.md 3.5](secure/PROTOCOL.md#35-錯誤碼)。

## 2.6 備援與失敗處理

這一節是**設計建議**，llmop 本身不管你怎麼做備援。

**結論：**

1. **不要靜默換來源。** 使用者選了自己家裡的模型，多半就是不想把內容送到別的雲端。失敗時自動改送另一家，等於替他做了隱私決定。
2. 失敗時**把使用者那句話與對話留著**，給他兩個選擇：**重試**，或**換一個來源重問**（例如另一家的 AI）。
3. 主要來源與備援的**順序可以設定**；要不要「自動換」也是設定，而且預設是「問過才換」。
4. 探測健康用**輕量請求**，不要真的生成。
5. **探測失敗不能丟掉排隊中的使用者句子。**
6. 換來源之後，**對話前文不能直接帶過去**。

**失敗時的流程：**

```
使用者送出一句話
   │
   ├─ 先存起來（這句話＋這段對話的編號），標成「處理中」
   │
   ├─ 送給主要來源
   │     ├─ 成功 → 回覆，標成「完成」
   │     └─ 失敗 → 照 2.5 分類
   │            ├─ 該自動重試的（rate 有短的 retry_after、offline、server）→ 重試到上限
   │            └─ 還是失敗 → 標成「失敗，等使用者決定」
   │
   └─ 顯示：「＜來源名稱＞沒有回應（＜真正的原因＞）。你的這句話還留著。」
            [重試]   [改用＜備援來源＞重問]   [算了]
```

**每一點的理由與做法：**

| 建議 | 做法 |
|---|---|
| 句子先存再送 | 存到磁碟或資料庫，不要只放在記憶體；程式重開後「等使用者決定」的句子還在 |
| 給兩個選擇 | 「重試」＝同一個來源、同一句話再送一次。「換來源重問」＝使用者**明確按了**才把這句話送到另一個來源，按鈕上寫清楚是哪一個來源 |
| 選擇要有期限 | 等使用者決定的句子不要永遠掛著；過期了就明說「這句話沒有被處理」 |
| 順序可設定 | 一張有順序的來源清單。哪些來源**不准**當備援（例如使用者不想把內容送去的）也要能設 |
| 健康探測要輕 | 用列模型（`client.models()`、`GET /v1/models`）、`GET /v1/me`，或 1 個 token 的請求（`llmop client self-check` 的簽章請求就是這樣）。不要拿一句真的問題去探測：思考型模型一次要幾十秒，還花額度 |
| 探測不要太頻繁 | 列模型算進每分鐘請求數。平常幾分鐘一次就夠；剛失敗過才縮短間隔 |
| 探測失敗 ≠ 丟句子 | 探測只是「現在先不要送」的依據。句子留在佇列，等來源恢復或使用者決定 |
| 前文不能直接帶過去 | 各家的對話前文格式不同（工具呼叫的紀錄、思考內容、系統提示的位置、角色名稱）。換來源時只帶**純文字**的對話（使用者說了什麼、助理回了什麼），丟掉工具呼叫的中間紀錄；或乾脆只帶這一句，並告訴使用者「新的來源看不到前面的對話」 |
| 工具能力可能不同 | 備援來源能不能用工具跟主要來源不一定一樣；換過去之後照 [2.3](#23-誠實處理沒有工具的來源) 處理 |

**例外**：`trust` 類的錯誤（2.5）即使使用者設了「自動換」，也不要自動換，先停下來說明。

## 2.7 網址會變

**結論**：把「API 連結換了」當成**正常會發生的事**來設計，不要當成例外。

- 快速通道的網址在管理者每次重開時都會變，甚至 cloudflared 自己斷線重啟也會變。
- 收到 `link_changed`（或非 JSON 的 404）時，SDK **不會**自己去找新連結。使用者要向管理者拿新的。

你的程式要有的三樣東西：

| 要有 | 做法 |
|---|---|
| **換連結的入口** | 用 SDK 設定檔：告訴使用者執行 `llmop client set-link --profile <名稱> <API_LINK>`，或在你的程式裡呼叫 `llmop.sdk.set_link(url, profile="<名稱>")`／`client.set_link(url)`（會試連 `<連結>/health`）。**每個設定檔各換一次**（明文一個、加密一個就要換兩次）。key、指紋、簽章金鑰都不用動 |
| **重讀設定的做法** | 已經建好的 `Client` 物件不會自己重讀設定檔。長駐的程式二選一：(a) 不要長期握著 `Client`，每次（或每隔一段時間）`Client.from_profile(...)`；(b) 收到 `link_changed` 時丟掉舊的 `Client`、重新 `from_profile` 再試一次，還是 `link_changed` 才通知使用者 |
| **清楚的訊息** | 「API 連結已更換，請向服務提供者拿新連結」，並寫出要執行的指令。不要顯示成籠統的「連線失敗」 |

用 `.env` 存 Base URL 的（OpenAI 相容工具）：`.env` 只在程式啟動時讀一次，改完要**重開程式**。能做的話提供「重新載入設定」的指令，免得使用者為了換一個網址重開整個服務。

也可以直接建議管理者改用**具名通道**（固定網域），網址就不會再變（[1.3](#13-日常維運)）。

## 2.8 健康檢查與監控

**不花額度的檢查：**

| 方法 | 看得出什麼 |
|---|---|
| `GET <API_LINK>/v1/me`（SDK：`client.me()`） | key 有沒有效、什麼時候到期、是不是「必須加密」、剩多少用量、冷卻到什麼時候。**不花 token 額度** |
| `GET <API_LINK>/v1/models`（SDK：`client.models()`） | 連得到、這把 key 能用哪些模型、（明文）`context_length`。加密設定檔：列出已釘選解密端的模型，空的＝解密端不在線或沒有模型 |
| `llmop client self-check --profile <名稱> --no-send` | 檔案權限、設定檔完整、連結連得到、key 有效、明文與沒簽章的請求有沒有被拒 |

`/v1/me` 的回應怎麼讀：

| 回 | 意思 |
|---|---|
| 200 | key 有效，可以走明文 |
| 401 `key_expired`／`key_revoked`／`invalid_api_key` | key 過期／被撤銷／不對 |
| 403 `key_disabled` | key 被暫停 |
| 403 `encryption_required` | key **有效**，而且只能走加密 |
| 404（不是 JSON） | API 連結換了 |

SDK 的 `client.me()`：明文設定檔的 `account` 是上面那份資料；加密設定檔 key 有效時 `account` 是 `None`、
`account_error` 是 `"encryption_required"`；key 有問題時丟 `SdkError`。

**花極少額度、但測得最完整的檢查**（加密）：

```
llmop client self-check --profile <名稱>
```

最後一行：

```
PASS  簽章請求（用這台電腦的簽章金鑰送 1 token）　閘道與解密端都接受了這台電腦的簽章
```

它用真的簽章金鑰送一筆 1 token 的請求，是唯一抓得到「簽章公鑰綁錯」的檢查（0.4.0a4 之後才有，目前尚未發版；
程式裡的 `client.self_check()` 是唯讀的，不含這一項）。

**你自己的「連線測試」按鈕該測什麼**（照順序，前一項沒過就停，並說出是哪一項）：

| 順序 | 測什麼 | 怎麼測 | 沒過時說什麼 |
|---|---|---|---|
| 1 | 設定檔存在 | `Client.from_profile(...)` 不丟 `profile_not_found` | 「找不到設定檔＜名稱＞；請確認名稱，或程式是不是用同一個使用者執行」 |
| 2 | 連得到、連結沒換 | `client.link_ok()`，或 `client.models()` | `link_changed`：「連結換了」；`offline`：「連不上」 |
| 3 | key 有效 | `client.me()` | 照上表 |
| 4 | 有模型 | `client.models()` 不是空的 | 加密：「解密端不在線或沒有模型，請通知服務提供者」 |
| 5 | 真的送得出去 | 一筆 `max_tokens=1` 的 `chat()`（內容 `ping`）。**回空白算通過**：思考型模型 1 個 token 來不及回字 | `bad_signature`：「簽章公鑰對不上，請服務提供者換綁」 |

第 5 步會花一點點額度，先告訴使用者；也不要拿它當定時探測。

**平常要記錄的**（不記對話內容）：每次請求的來源名稱、花的秒數、`usage` 的 token 數、`finish_reason`、失敗時的 `kind_hint` 與 `code`。
有這些，才量得出 2.2 要用的 token／秒，也才分得出「常常空白」還是「常常 524」。

## 2.9 整合者上線前檢查表

介面與金鑰：

- [ ] 加密用的是 `llmop.sdk` 的設定檔，沒有自己實作協定
- [ ] 專案的設定檔與程式碼裡只有**設定檔名稱**；沒有 API key、沒有簽章私鑰、沒有寫死的 API 連結
- [ ] repo 裡搜不到 `sk-llop-`；`.env` 在 `.gitignore` 裡
- [ ] 程式不會替使用者呼叫 `forget()`
- [ ] 長駐服務用跟設定檔**同一個使用者**執行，或設了 `LLMOP_HOME`

輸出上限與逾時：

- [ ] 每次呼叫都明確給 `max_tokens`，預設 ≥ 8192，沒有任何地方寫死 1024
- [ ] 空白回覆（`finish_reason` 是 `length`）會用更大的上限自動重試，最多 2 次，重試時使用者看得到
- [ ] 明文重試前會估時間；超過約 95 秒不重試，建議改走加密
- [ ] 逾時每個來源各一個值、使用者可以改；明文預設 95 秒、加密預設 600 秒
- [ ] 逾時類的訊息分得出「中繼站切斷」「本程式逾時」「伺服器沒回」

工具與 context：

- [ ] 把工具關掉後問一句動作類的話，畫面上沒有不帶但書的「已完成」
- [ ] 有讀 `context_length`；沒有值時保守猜，收到 `context_length_exceeded` 會裁短重送
- [ ] 沒有把 context 長度丟給終端使用者設定

錯誤與備援：

- [ ] 照 `kind_hint` 分流：`auth`、`link_changed`、`trust`、`bad_request` 不自動重試
- [ ] 429 會看 `Retry-After`，不用固定間隔狂試
- [ ] `trust` 類錯誤不會自動換來源
- [ ] 失敗時使用者那句話還在，畫面有「重試」與「換來源重問」；沒有靜默換來源
- [ ] 來源的順序可以設定；預設是問過才換
- [ ] 健康探測用列模型或 `/v1/me`，不是真的生成；探測失敗不會丟掉排隊中的句子
- [ ] 換來源時前文只帶純文字，或明講新來源看不到前文

網址與監控：

- [ ] 收到 `link_changed` 的訊息有寫怎麼換連結；程式有換連結的入口
- [ ] 換了連結之後，長駐程序不用整個重開也讀得到（或文件明寫要重開）
- [ ] 有「連線測試」，照 2.8 的五步、說得出是哪一步沒過
- [ ] 紀錄裡有秒數、token 數、`finish_reason`、`kind_hint`；沒有對話內容、沒有 key

實測（各做一次）：

- [ ] 明文短回答、加密短回答、加密長回答（超過 100 秒）
- [ ] 故意給過期的 key、故意把連結的秘密路徑改錯、故意把模型軟體關掉，三種訊息都講對原因
