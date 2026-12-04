# 第一輪真機整合紀錄（2026-12）

- 日期：2026-12-05
- 狀態：事件與設定為實測紀錄（已查證）；標【推測】的是沒有再驗證的原因判斷，標【待實測】的是還沒有人重做過的事
- 用途：把第一輪整合踩過的坑照時間順序記下來，讓之後架設 llmop 的管理者、要接 llmop 的整合者不用再踩一次
- 讀完想照做：管理者與整合者各自的步驟在 [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md)；名詞與逐步教學在 [GETTING_STARTED_PLAIN.md](GETTING_STARTED_PLAIN.md)

本文的網址、key、指紋、公鑰**全是假的**，寫法跟 GETTING_STARTED_PLAIN 一樣：
`<API_LINK>` 代表 `https://api.example.test/<secret-path>`，`<API_KEY>` 代表 `sk-llop-EXAMPLE…`，
`<FINGERPRINT>` 代表 22 個字元的解密端指紋，`<SIG_PUBLIC_KEY>` 代表 43 個字元的簽章公鑰。
兩個接上來的用戶端專案，本文稱「Telegram 機器人專案」與「個人 agent 專案」。

目錄：
[名詞](#先認識幾個名詞) ·
[事件 1–10](#事件照時間順序) ·
[最後走通的設定](#這次最後走通的設定一覽全部是假值) ·
[一頁總結](#一頁總結下次先做這幾件事)

---

## 先認識幾個名詞

| 名詞 | 一句話 |
|---|---|
| 閘道（gateway） | `llmop serve` 這個程式：對外的大門，檢查 key、算用量、排隊 |
| 解密端（decryptor，以前叫 worker） | 握有解密鑰匙的那一部分；同一台電腦時內建在 `llmop serve` 裡。只有加密才用得到 |
| 模型後端（backend） | 真正跑模型的軟體，這次是 LM Studio |
| 用戶端（client） | 拿著 key 來用模型的程式，這次是兩個專案 |
| 明文（plain，直連） | OpenAI 相容的 `/v1`；內容閘道與 Cloudflare 都看得到 |
| 加密（e2e，端對端） | 內容在用戶端加密、只有解密端解得開；要用 `llmop` 的 SDK |
| 快速通道（quick tunnel） | Cloudflare 的免費通道，網址每次啟動都會換 |
| SDK 設定檔（profile） | 用戶端電腦上幫「一組 API 連結＋key」取的名字，程式只寫這個名字 |
| 思考型模型（thinking／reasoning） | 回答前會先「想」一大段的模型；想的部分也算輸出 token |

完整的名詞表與「五串字怎麼分辨」見 [GETTING_STARTED_PLAIN 第 2 節](GETTING_STARTED_PLAIN.md#2-名詞對照表哪一串字是什麼)。

---

## 事件（照時間順序）

每一件都用同一個格式：**症狀 → 原因 → 怎麼解 → 之後文件／程式怎麼改了**。

### 1. 架設：一台電腦全包，兩個專案接上來

**配置**（不是問題，是後面所有事件的背景）：

```
 兩個用戶端專案              Cloudflare 快速通道            同一台電腦
 ┌────────────────────┐     ┌──────────────────┐     ┌──────────────────────────────────┐
 │ Telegram 機器人專案 │ ──► │  https://<隨機>   │ ──► │ 閘道（llmop serve）               │
 │ 個人 agent 專案     │ ◄── │  .trycloudflare   │ ◄── │  └ 內建解密端 ──► LM Studio       │
 └────────────────────┘     │  .com             │     │ （後端埠不是預設的 1234）          │
                            └──────────────────┘     └──────────────────────────────────┘
```

- 閘道、解密端、LM Studio 都在同一台電腦。
- LM Studio 的本機伺服器埠**不是預設的 1234**，`config.yaml` 的後端網址要照 LM Studio 畫面上的埠號填。
- 對外用 Cloudflare 快速通道；兩個用戶端專案各自接。

**之後怎麼改了**：README 與新手文件都寫明「埠號以 LM Studio 畫面為準」，`llmop check` 連不上多半就是埠號
（[GETTING_STARTED_PLAIN 4.4](GETTING_STARTED_PLAIN.md#44-檢查連不連得到模型)）。

### 2. 明文先通了，但回答是空白

**症狀**：明文連得上、沒有錯誤，回答卻是空字串。

**原因**：模型是思考型模型。實測簡單的問題也要 **1500–3500 個輸出 token**（約 17–60 秒，那台機器約 46 token／秒）。
用戶端給的輸出上限太小（1024；SDK 設定檔預設 4096），token 在「想」的階段就用完，還沒輪到寫答案，
回應的 `finish_reason` 是 `length`。

**怎麼解**：`max_tokens` 給 **8192 以上**。

**之後怎麼改了**：

- 新手文件加了[第 12 節](GETTING_STARTED_PLAIN.md#12-會先思考的模型thinkingreasoning)（思考型模型）；SDK.md 第 3 節建議 8192 以上。
- `llmop client add --test` 的測試請求回空白不算失敗，會印「連上了，但模型這次沒回出字」。
- 給整合者的做法（預設值、空白時自動加大重試）寫在 [INTEGRATION_GUIDE 的「逾時與思考型模型」](INTEGRATION_GUIDE.md#22-逾時與思考型模型)。

### 3. 長回答在約 100 秒被切斷，錯誤訊息還講錯原因

**症狀**：明文、非串流的長回答大約 100 秒就斷。用戶端專案的錯誤訊息寫成「超過 120 秒沒回」。

**原因**：切斷的是 **Cloudflare（中繼站）**，不是用戶端自己的 120 秒逾時：非串流的 HTTP 請求超過約 100 秒，
Cloudflare 回 524。以那台機器的速度，明文一次大約 **4600 個輸出 token** 就是極限。
用戶端把「中繼站切斷」當成「自己逾時」來報，使用者看了以為把逾時調長就好，其實沒有用。

**怎麼解**：

- 長回答改走**加密**。加密是「先收件、之後回來問好了沒」（輪詢），不受 100 秒限制（SDK 預設最多等 30 分鐘）。
- 明文要留著用，就把輸出上限控制在「估計 95 秒內寫得完」的量，或由管理者開公開串流（`server.public_stream`）。

**之後怎麼改了**：

- SDK 把 524 歸類成 `timeout`，訊息寫明「Cloudflare 524：伺服器太久沒回應（長回答請改用加密模式或縮短 max_tokens）」。
- 整合者的錯誤訊息要講真正的原因（中繼站切斷／自己逾時／伺服器沒回是三件事），見
  [INTEGRATION_GUIDE 的錯誤分類對照](INTEGRATION_GUIDE.md#25-錯誤分類對照)。

### 4. key 的四個坑

| 症狀 | 原因 | 怎麼解 |
|---|---|---|
| 明文回 401 `key_expired` | key 設了到期時間，時間到了 | 管理頁「API Keys」展開那把 key 改到期時間，或建新的 |
| 回 429，等一下又好了 | 這把 key 的用量桶空了。上限是**每把 key** 在滑動時段內計算；同一把 key 給好幾個程式用，它們共用同一桶 | 看回應的 `Retry-After`（幾秒後可以再試），不要馬上重試。每個程式各發一把 key 就不會互相吃額度 |
| 明文回 403，訊息 `This API key only works through the encrypted relay (/e2e/v1).` | 手上其實有**兩把不同的 key**：「可選加密」那把給明文用，「必須加密」那把只能走加密入口。把「必須加密」的拿去打明文就會這樣 | 兩把 key 各進各的設定檔（明文一個、加密一個），不要混用。這個 403 同時表示「key 本身有效」 |
| 改了環境變數沒有效果 | 用戶端的 key 存在 **SDK 設定檔**（使用者資料夾裡的檔案），不是環境變數 | 換 key 要重建設定檔（或換一個設定檔名稱），見事件 10 |

**之後怎麼改了**：錯誤表補了 `key_expired`、`encryption_required` 與「`GET /v1/me` 不花額度，可以拿來查 key 的狀態」
（[GETTING_STARTED_PLAIN 第 8 節](GETTING_STARTED_PLAIN.md#8-常見錯誤對照表)、[第 9 節](GETTING_STARTED_PLAIN.md#9-已知行為2026-12-實測版本-040a3)第 2 點）。

### 5. 加密：「worker 在線」，但 0 個模型

**症狀**：管理頁寫「上線的 worker 1 台」，明文一切正常；加密卻列不出模型，用戶端建加密設定檔時回 `fingerprint_mismatch`。

**原因**（一共四個，疊在一起）：

1. 當時的解密端（還叫 worker）讀的是**它自己的另一份 `config.json`**，預設後端是 Ollama；閘道接的卻是 LM Studio。
   `llmop init` 沒有把後端設定帶過去。解密端連上了閘道，但問不到任何模型。
2. 「0 個模型」只在紀錄裡輕輕印一行，管理頁不警告。
3. **註冊碼被誤當成指紋**。註冊碼（`llmop_reg_` 開頭）是給「別台電腦的解密端」第一次報到用的，一次性、1 小時過期；
   指紋是 22 個字元。兩個長得都像亂碼。
4. 舊版管理頁沒有「解密端」卡片，使用者找不到開關在哪。

**怎麼解**（當時）：手動把解密端 `config.json` 的後端改成 LM Studio 的埠號，重開。

**之後怎麼改了**（0.4.0a4）：

- 同一台電腦的解密端**內建**在 `llmop serve` 裡，`llmop init` 預設開好；不用另開程式、不用註冊碼。
- 解密端的後端**沿用 `config.yaml`**（`"backends": "gateway"`），不用維護兩份。
- 公布 0 個模型時，啟動視窗印 WARNING，管理頁紅字並附「改成沿用閘道的後端」按鈕。
- 管理頁「連線」多了「解密端」卡：狀態、公布的模型、指紋（可複製）、開關。
- 管理頁貼錯東西（註冊碼、指紋、API key 貼進「使用者的簽章公鑰」）會當場說貼成了什麼。
- 文件：[GETTING_STARTED_PLAIN 5.3](GETTING_STARTED_PLAIN.md#53-解密端公布-0-個模型加密連不上的頭號原因)、
  [5.8](GETTING_STARTED_PLAIN.md#58-舊版040a3-以前上線的-worker-1-台但加密列不出模型)；設計取捨在
  [design/20261204-decryptor-config-and-ui.md](design/20261204-decryptor-config-and-ui.md)。

### 6. 舊的外部解密端程序沒關，跟內建的打架

**症狀**：升級後內建解密端已經開了，但以前另外開的解密端程序（舊的 `llmop worker run` 視窗）還在跑。
那個舊程序大約每 4 秒被閘道斷線一次（WebSocket close code 1000）再重連，而且公布 0 個模型。

**原因**：【推測】兩個程序用同一份金鑰檔、搶同一個解密端身分，閘道每接受一邊就把另一邊踢掉。沒有另外驗證。

**怎麼解**：關掉舊的外部程序，同一台電腦只留內建的那一個。之後就穩定了。

**之後怎麼改了**：新手文件的更新步驟寫明「先關掉另外開的 `llmop worker run` 視窗」「同一台電腦只留一個解密端」
（[GETTING_STARTED_PLAIN 0.3](GETTING_STARTED_PLAIN.md#03-舊版先更新)）。程式目前**不會**主動偵測或警告這種並存【待實測：重現並確認原因】。

### 7. `bad_signature`：列模型會通，送對話才失敗

**症狀**：加密設定檔 `models()` 正常列出模型，舊版 `self-check` 也全部 PASS；只有真的 `chat()` 才失敗，回 `bad_signature`
（`簽章公鑰與標頭的 sig_key_id 不符`）。

**原因**：管理頁那把加密 key 上綁的簽章公鑰，跟用戶端**現在**的簽章金鑰不是同一組。
用戶端之前執行過 `llmop client forget`：它會把簽章私鑰一起刪掉，重新 `prepare` 出來的是一把全新的，
先前交給管理員的公鑰就作廢了。列模型不檢查簽章，所以看起來都正常。

**怎麼解**：

1. 用戶端：`llmop client prepare --profile <名稱>`。已經有金鑰時它只印出現有的那一把，不會換掉：

   ```
   Reusing the signing key of profile '<名稱>' (the private key never leaves this computer).
   public_key: <SIG_PUBLIC_KEY>
   sig_key_id: <22 個字元>
   ```

2. 管理員：管理頁「API Keys」→ 點那把 key 展開 →「使用者的簽章公鑰」換成上面的 `public_key` →「儲存變更」。
3. 核對：管理頁那把 key 的「簽章金鑰 ID」要跟用戶端印的 `sig_key_id` 一字不差。
4. 用戶端直接再送一次；設定檔不用動，**不要 `forget`**。

**之後怎麼改了**（master-init 上、尚未發版，CHANGELOG「Unreleased」）：

- `llmop client self-check` 對加密設定檔預設多送一筆 1 token 的**簽章請求**，綁錯時最後一行直接說明並印出本機的 `sig_key_id`
  （`--no-send` 可以不送）。
- 再跑一次 `add` 碰到已經可用的設定檔時，`profile_exists` 的訊息不再建議 `forget`。
- 文件：[GETTING_STARTED_PLAIN 6.7](GETTING_STARTED_PLAIN.md#67-加密送出去回-bad_signature簽章公鑰對不上)。

### 8. 通道網址換了好幾次

**症狀**：昨天還能用的用戶端，今天回「API 連結已更換」（`link_changed`）或連不上。

**原因**：快速通道的主機名稱在**每次 cloudflared 啟動**時都會換（重開 `llmop serve`、重開機、通道開關關了再開、
cloudflared 斷掉被自動重啟都算）。秘密路徑不變，key、指紋、簽章金鑰也都不受影響，只有網址要換。

**怎麼解**：

- 管理者：管理頁「連線」複製新的 API 連結（或 `llmop tunnel show-api`），私下通知每個用戶端。
- 用 SDK 設定檔的用戶端，**每個設定檔各換一次**：

  ```
  llmop client set-link --profile <名稱> <API_LINK>
  ```

  ```
  已換成新的 API 連結：https://api.example.test/…
  ```

- 用 `.env` 存 Base URL 的專案：改成 `<API_LINK>/v1`。
- **長駐的程序要重開**才讀得到新設定（`.env` 只在啟動時讀；已經建好的 `Client` 物件也不會自己重讀設定檔）。

**之後怎麼改了**：管理頁在「複製過之後網址變了」會紅字提醒；文件加了
[用戶端要改的地方一覽](GETTING_STARTED_PLAIN.md#64-連結換了set-link)。長期使用建議改用**具名通道**（固定網域），
見 [INTEGRATION_GUIDE 的日常維運](INTEGRATION_GUIDE.md#13-日常維運)。

### 9. 結果

| 路線 | 結果 |
|---|---|
| 加密，SDK 直接測 | 一問一答約 9 秒 |
| 加密，兩個用戶端專案 | 各約 15–40 秒（含各自的前後處理） |
| 明文 | 短回答可以；長回答不穩（會撞到事件 3 的 100 秒） |

結論：**這種配置（思考型模型＋快速通道）建議以加密為主**，明文只留給短回答或不能裝 SDK 的工具。

數字是那一台機器、那一個模型的；換顯示卡或模型會不同。

### 10. 「`.venv` 裡的 llmop」跟設定檔是什麼關係

**疑問**：每個專案的 `.venv` 都裝了 llmop，那設定檔是不是每個專案各一份？

**答案**：不是。

| 東西 | 在哪裡 | 說明 |
|---|---|---|
| `llmop` 這個程式（套件） | 各專案的 `.venv`，或任何裝了它的 Python 環境 | 只是程式，不存任何 key |
| SDK 設定檔 | **使用者資料夾**：`$LLMOP_HOME/client/<名稱>/`（`LLMOP_HOME` 沒設時是家目錄下的 `.llmop`） | `config.json`：API 連結、API key、釘選的解密端；`signing_key.json`：簽章私鑰（加密設定檔才有） |

所以：

- **同一個作業系統使用者底下的所有專案，共用同一份設定檔。** A 專案 `set-link` 之後，B 專案（重開後）也讀到新連結。
- **簽章私鑰只此一份。** 弄丟了（或 `forget`）就得重新 `prepare`、請管理員換綁（事件 7）。
  要備份就備份到只有自己拿得到的離線位置，不要放進雲端同步資料夾或程式碼庫。
- **長駐服務（例如 Windows 服務）必須用同一個使用者執行**才找得到設定檔；用別的帳號跑（例如系統帳號）會回 `profile_not_found`。
  做不到就替那個服務設 `LLMOP_HOME` 環境變數，指到設定檔所在的資料夾。
- **沒有 `.venv` 也能用**：只要那個 Python 環境裝了 `llmop` 套件（`[sdk]`）就可以。
- 免安裝版的 `.bat` 會把 `LLMOP_HOME` 設成解壓縮資料夾裡的 `data\llmop_home`，所以它的設定檔跟 Python 版**不是同一份**。

**之後怎麼改了**：這一節就是補上的說明；SDK.md 2.3 有檔案位置表。

---

## 這次最後走通的設定一覽（全部是假值）

### 閘道：`config.yaml` 的重點

```yaml
roles: [gateway, decryptor]        # 同一台電腦內建解密端
model: "example-model"             # 固定單一模型；"" = 直通（照請求的 model）
backends:
  - name: lmstudio
    type: lmstudio
    base_url: http://127.0.0.1:1235   # 照 LM Studio 畫面上的埠號，不一定是 1234
listeners: {local: 8781, public: 8782}
tunnel: {enabled: true, mode: quick}  # 長期使用建議 named
server:
  public_stream: false             # 明文對外不串流（預設）
```

其他欄位維持 `llmop init` 產生的預設。完整範例見 [config.example.yaml](../config.example.yaml)。

### 解密端

| 項目 | 值 |
|---|---|
| 在哪 | 內建在 `llmop serve`（管理頁「連線 → 解密端」卡的開關是開的） |
| 後端 | 沿用 `config.yaml`（解密端 `config.json` 的 `"backends": "gateway"`） |
| 公布的模型 | 1 個（`example-model`） |
| 指紋 | `<FINGERPRINT>`（卡片上複製；用另一個管道交給用戶端） |
| 另外開的 `llmop worker run`／`llmop decryptor run` | **沒有**（事件 6） |

### 兩把 key

| | 明文用的 key | 加密用的 key |
|---|---|---|
| 名稱（例） | `bot-plain` | `bot-e2e` |
| 端對端加密 | 可選（`optional`） | **必須加密**（`required`） |
| 使用者的簽章公鑰 | 不用 | `<SIG_PUBLIC_KEY>`（用戶端 `prepare` 印的那一串；「簽章金鑰 ID」核對過） |
| 等級 | `standard` | `standard` |
| 可用模型 | 留空（全部） | 留空（全部） |
| 到期時間 | 有設（例：`2027-01-31`）；到期回 `key_expired` | 同左；加密入口到期只回 `unauthorized`，用 `GET /v1/me` 才看得出是過期 |
| 能走的入口 | `/v1`（這次只拿它走明文） | 只有 `/e2e/v1`（打 `/v1` 回 403 `encryption_required`） |

### 用戶端：兩個 SDK 設定檔

| 設定檔 | 走哪條路 | 建立指令 |
|---|---|---|
| `plain` | 明文 | `llmop client add-plain --profile plain --api-link <API_LINK> --max-tokens 8192`（提示時貼上明文用的 key） |
| `e2e` | 加密 | `llmop client prepare --profile e2e` → 把 `public_key` 交給管理員 → `llmop client add --profile e2e --api-link <API_LINK> --fingerprint <FINGERPRINT> --test`（提示時貼上加密用的 key） |

建好之後 `llmop client profiles` 會看到（中間是 Tab）：

```
e2e	e2e	ready	https://api.example.test/…	釘選 1
plain	plain	ready	https://api.example.test/…	釘選 0
```

`llmop client self-check --profile e2e` 全部 `PASS`，包含最後一項「簽章請求」（尚未發版的改動；0.4.0a4 沒有這一項）。

### 用戶端專案的設定（以「Telegram 機器人專案」為例）

這個專案透過 ntu_easy_llm 的 `remote/api_key/llop` 來源使用 llmop。下表是它那一側的設定**各自的意義**；
欄位的實際名稱與寫法以那個專案與 ntu_easy_llm 的文件為準，llmop 這邊不管它。

| 設定 | 假值 | 意義 |
|---|---|---|
| 來源路徑 | `llop/e2e/example-model` | 格式是 `llop/<設定檔>/<模型>`：`llop` 是來源種類，中間是 SDK 設定檔名稱，最後是模型名稱。**專案裡只出現設定檔名稱，沒有 key、沒有網址** |
| `transport` | `e2e`（明文是 `plain`） | 走加密還是明文。要跟設定檔的種類一致 |
| `tools` | `false` | 要不要把工具（function calling）交給這個來源。模型後端不支援工具、或不想讓它執行動作時關掉；關掉之後的行為見 [INTEGRATION_GUIDE 2.3](INTEGRATION_GUIDE.md#23-誠實處理沒有工具的來源) |
| `timeout` | 加密 `600` 秒；明文 `95` 秒 | 用戶端自己願意等多久。明文設超過 100 秒沒有意義（事件 3） |
| `max_tokens` | `8192` | 單次回覆的輸出上限。思考型模型不能小（事件 2） |

「個人 agent 專案」的接法相同，只是設定檔案的格式是它自己的。

---

## 一頁總結：下次先做這幾件事

- [ ] 先確認版本是 0.4.0a4 以上，同一台電腦只留**內建的**解密端（事件 5、6）
- [ ] LM Studio 的埠號照畫面填；`llmop check` 過了再往下（事件 1）
- [ ] 思考型模型：輸出上限 8192 起跳（事件 2）
- [ ] 長回答走加密；明文只給短回答（事件 3、9）
- [ ] 明文與加密各一把 key、各一個設定檔，不要混（事件 4）
- [ ] 加密 key 建好就核對「簽章金鑰 ID」；用戶端不要 `forget`（事件 7）
- [ ] 能用具名通道就用；用快速通道就要有「網址換了通知誰、誰要重開」的清單（事件 8）
- [ ] 長駐服務用跟設定檔同一個使用者執行，或設 `LLMOP_HOME`（事件 10）
