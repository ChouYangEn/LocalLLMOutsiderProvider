# 先看這份：用人話把 llmop 接起來

這份寫給**不是工程師、只想把東西接起來的人**。先看懂「誰是誰、哪串字是什麼」，再照清單做。
以 **0.4.0a3**（預發布版）為準。

- 想要每一步都有畫面說明的完整版：[TUTORIAL.md](TUTORIAL.md)。
- 每個指令的全部選項：[CLI.md](CLI.md)。寫程式用：[SDK.md](SDK.md)。

本文的網址、key、指紋**全是假的**：`<API_LINK>` 代表 `https://api.example.test/<secret-path>`，
`<API_KEY>` 代表 `sk-llop-EXAMPLE…`，`<FINGERPRINT>` 代表 22 個字元的指紋。照做時換成你自己拿到的。

目錄：
[1 角色](#1-一張圖看懂角色) ·
[2 名詞](#2-名詞對照表哪一串字是什麼) ·
[3 明文或加密](#3-明文還是加密怎麼選) ·
[4 管理員](#4-管理員篇從零到有人能連) ·
[5 worker](#5-worker-篇在跑模型的電腦上) ·
[6 用戶端](#6-用戶端篇拿到-key-的人) ·
[7 清單](#7-逐步清單照著打勾) ·
[8 錯誤對照](#8-常見錯誤對照表) ·
[9 已知行為](#9-已知行為2026-12-實測版本-040a3) ·
[10 安全](#10-安全小提醒)

---

## 1. 一張圖看懂角色

一共四個角色。前三個都是 `llmop` 這個程式的不同用法，第四個是你本來就有的模型軟體。

```
   用戶端的電腦                 網路                      管理員的電腦（有顯示卡、跑模型的那台）
 ┌──────────────┐       ┌────────────────┐       ┌───────────────────────────────────────────────┐
 │  用戶端       │       │  Cloudflare     │       │  閘道 gateway      worker 工作端     模型後端   │
 │  client      │ ────► │  通道 tunnel    │ ────► │  （llmop serve）   （解密、叫模型）   LM Studio │
 │  拿著 key 的人│ ◄──── │  （只是路過）   │ ◄──── │  收件、驗 key、 ──►  接工作去做   ──►  或 Ollama │
 └──────────────┘       └────────────────┘       │  算用量、排隊                                  │
                                                  └───────────────────────────────────────────────┘
```

| 角色 | 是什麼 | 誰在操作 |
|---|---|---|
| **管理員（閘道 gateway）** | `llmop serve` 這個程式。對外的大門：檢查 key、算用量、排隊。管理頁也在這裡 | 有模型的那個人 |
| **worker（工作端）** | 一個小程式，待在模型旁邊。只有「加密」才用得到 | 同一個人（通常同一台電腦） |
| **用戶端（client）** | 拿著 key 來用模型的人，或他的程式 | 朋友、你自己的另一台電腦、你的 AI 工具 |
| **模型後端（backend）** | 真正跑模型的軟體：LM Studio、Ollama… | 有模型的那個人 |

### 為什麼叫 worker

把它想成一家店：

- **閘道是櫃台**：收件、看會員卡（API key）、記帳、叫號。
- **worker 是後面的師傅**：從櫃台接工作單去做，做完交回櫃台。
- **模型後端是師傅用的機器**。

**明文**時，櫃台自己把單子拿去機器做，不需要師傅。

**加密**時，客人把單子**鎖在盒子裡**才交出來。鑰匙只有師傅（worker）有。
櫃台和路上的快遞（Cloudflare）只看得到盒子外面寫的「誰寄的、要哪個模型、多大」，打不開盒子。
所以加密一定要有 worker：沒有師傅，就沒有人打得開盒子。

> 師傅和櫃台在同一台電腦時，那台電腦的主人當然還是看得到內容（模型一定要看到原文才能回答）。
> 加密擋的是**中間的網路和 Cloudflare**。

---

## 2. 名詞對照表：哪一串字是什麼

這次實測最多人搞混的就是這裡。**五樣東西長得都像亂碼，但完全不是同一種。**

| 名詞 | 一句人話 | 長相 | 誰產生 → 交給誰 | 是祕密嗎 |
|---|---|---|---|---|
| **API 連結**（Base URL） | 大門的地址。中間那段「秘密路徑」等於密碼的一部分 | `https://api.example.test/<secret-path>` | 管理員 → 用戶端 | **是** |
| **API key** | 會員卡。證明「我是誰」，用量算在它頭上 | `sk-llop-` 開頭的一長串 | 管理員 → 用戶端 | **是**（只顯示一次） |
| **註冊碼**（registration token） | 讓**一台新的 worker** 第一次向閘道報到用的一次性通行證 | `llmop_reg_` 開頭的一長串 | 管理員 → 跑 worker 的那台電腦 | **是**（用一次就失效，1 小時過期） |
| **worker 指紋**（fingerprint，`key_id`） | worker 的身分證號碼。用戶端用它確認「我連到的是真的那台」 | **22 個字元**，沒有固定開頭 | worker 那台電腦 → 用戶端（用別的管道給） | 不是祕密，但**不能被掉包** |
| **簽章公鑰**（signing public key） | 用戶端自己做的印章的「印鑑證明」。管理員把它綁在 key 上，之後只有蓋對印章的請求才算數 | **43 個字元**，沒有固定開頭 | **用戶端** → 管理員 | 不是祕密（對應的私鑰才是） |

### 三樣最容易搞混的：註冊碼 ≠ 指紋 ≠ 簽章公鑰

| | 註冊碼 | worker 指紋 | 簽章公鑰 |
|---|---|---|---|
| 怎麼認 | `llmop_reg_` 開頭 | 22 個字元 | 43 個字元 |
| 誰做出來的 | 管理頁（設定 → Workers → 新增 worker） | worker 那台電腦（`llmop worker init`） | 用戶端那台電腦（`llmop client prepare`） |
| 用在哪 | `llmop worker run --reg-token …` | `llmop client add --fingerprint …` | 管理頁建 key 時貼進「使用者的簽章公鑰」 |
| 用幾次 | 一次 | 一直用，直到 worker 換金鑰 | 一直用，直到用戶端換金鑰 |
| 用戶端需要嗎 | **不需要，永遠不會拿到** | 需要 | 自己產生的 |

記三句話就好：

1. **註冊碼只給 worker 那台電腦用。** 用戶端不會用到它。它不是指紋，也不是 key。
2. **指紋是 worker 的，在 worker 那台電腦上看**（`llmop worker show-key`）。
3. **簽章公鑰是用戶端的，在用戶端那台電腦上產生**（`llmop client prepare`）。

還有一個小陷阱：`llmop worker show-key` 也會印一行 43 個字元的 `public_key`。
那是 **worker 的加密公鑰**，不是用戶端的簽章公鑰。管理頁建 key 時要貼的是**用戶端 `prepare` 印出來的那一串**。

---

## 3. 明文還是加密，怎麼選

| | 明文（直連） | 加密（端對端，e2e） |
|---|---|---|
| 對話內容誰看得到 | 用戶端、**Cloudflare、閘道**、模型那台 | 用戶端、模型那台（worker）。Cloudflare 和閘道只看得到「誰、哪個模型、多大、幾個 token」 |
| 用戶端要裝東西嗎 | 不用。任何 OpenAI 相容工具都能接 | 要裝 `llmop` 的 SDK |
| 管理員要多做什麼 | 沒有 | 要有一台**上線、而且看得到模型**的 worker |
| 用戶端要拿到 | API 連結 ＋ key | API 連結 ＋「必須加密」的 key ＋ worker 指紋 |
| 用戶端要交出 | 沒有 | 自己的簽章公鑰（先交，管理員才建得了 key） |
| 回答要很久（超過約 100 秒） | Cloudflare 會切斷（錯誤 524）。要縮短回答，或請管理員開串流 | **不受影響**：SDK 自動改成「先收件、之後回來問好了沒」（輪詢） |
| 串流（一個字一個字出來） | 對外預設關閉（管理員可開） | 沒有，一次給完整回答 |

**怎麼選：**

| 你的情況 | 選 |
|---|---|
| 只是試試看、內容不敏感、想最快接起來 | 明文 |
| 要接現成的 OpenAI 相容工具，而且它不能裝外掛 | 明文 |
| 內容不想讓中間的網路服務看到 | 加密 |
| 回答常常很長（長文、寫程式、會先思考的模型） | 加密（不會被 100 秒切斷） |

**會先思考的模型（thinking／reasoning 模型）要注意：** 這類模型會先花掉很多 token「想」，想完才開始寫答案。
回答上限（`max_tokens`）給太小，token 在思考階段就用光，你會拿到**一片空白**。至少給 `4096`。
思考也讓回答變慢，明文更容易撞到 100 秒。

---

## 4. 管理員篇：從零到有人能連

「打在哪裡」：**免安裝版**雙擊資料夾裡的 `Command-Prompt.bat`，在跳出的黑色視窗打指令。
**Python 版**在啟用了虛擬環境的終端機打。細節見 [TUTORIAL.md 的步驟 A1](TUTORIAL.md#步驟-a1安裝兩種擇一)。

### 4.1 安裝並確認

**做什麼**：把 `llmop` 裝起來。免安裝版解壓縮就好；Python 版照 TUTORIAL 步驟 A1 的安裝指令。

**指令：**

```
llmop --version
```

**會看到：**

```
llmop 0.4.0a3
```

**出錯怎麼辦**：`python\python.exe is missing` → 壓縮檔沒有整個解開，重新「解壓縮全部」。

### 4.2 先把模型打開

**做什麼**：讓 LM Studio 或 Ollama 在這台電腦跑著一個模型。

- **LM Studio**：載入模型 → 開發者（Developer）分頁 → 打開本機伺服器。記下**埠號**（預設 `1234`）。
  **不要**開「在區網提供服務」。
- **Ollama**：`ollama pull <模型名稱>`，再 `ollama list` 確認看得到。

### 4.3 建立設定檔（`llmop init`）

**做什麼**：建立 `config.yaml`，設定管理頁密碼，告訴 llmop 模型在哪。
（免安裝版第一次雙擊 `Start.bat` 會用問答幫你做這一步。）

**指令**（擇一；埠號與模型名稱換成你的）：

```
llmop init --backend-type lmstudio --backend-url http://127.0.0.1:1234 --model example-model
```

```
llmop init --backend-type ollama --model example-model
```

它會問兩次密碼。**打字時畫面不會出現任何字，這是正常的。** 至少 8 個字。

**會看到：**

```
Creating config.yaml
[OK] created config.yaml
     admin page login: the password you just typed
     LLM backend: lmstudio at http://127.0.0.1:1234
```

**出錯怎麼辦**：`config.yaml already exists` → 已經建過。要重來加 `--force`；只想改密碼用 `llmop set-password`。

### 4.4 檢查連不連得到模型

**指令：**

```
llmop check
```

**會看到**（最後幾行）：

```
Backends:
  [OK] lmstudio (lmstudio) http://127.0.0.1:1234  models: 1  15 ms
       example-model

All good.
```

**出錯怎麼辦**：`NOT reachable` → 模型軟體的伺服器沒開，或埠號不對。對照 LM Studio 畫面上的埠號。

### 4.5 啟動

**做什麼**：啟動服務。**這個視窗要一直開著**，關掉就停止。

**指令**：免安裝版雙擊 `Start.bat`；Python 版：

```
llmop serve --open
```

**會看到**：瀏覽器打開管理頁 `http://127.0.0.1:8781/`（只有這台電腦打得開），用剛才的密碼登入。視窗裡有一個框：

```
==================================================================
  llmop 0.4.0a3 - Local LLM Outsider Provider

  Admin page : http://127.0.0.1:8781/   (this computer only)
  Local API  : http://127.0.0.1:8781/v1   (API key optional)
  Tunnel     : off  (switch it on from the admin page)
  ...
==================================================================
```

**出錯怎麼辦**：`cannot listen on 127.0.0.1:8781` → 已經有另一個視窗在跑，關掉那一個。

### 4.6 開通道（讓外面連得到）

**做什麼**：通道（tunnel）是 Cloudflare 的免費服務，讓外面連得到你的 API，**不用改路由器、不用動防火牆**。
需要先裝 `cloudflared`（[TUTORIAL 步驟 A5](TUTORIAL.md#步驟-a5安裝-cloudflared開通道用)）。

**指令**：管理頁左邊「連線」→ 打開**通道**開關。或在第二個視窗打：

```
llmop tunnel on
```

等幾秒到一分鐘。然後看完整的 API 連結：

```
llmop tunnel show-api
```

**會看到：**

```
API link : https://api.example.test/<secret-path>/v1
Encrypted: https://api.example.test/<secret-path>/e2e/v1
Keep it private: anyone with the link can try API keys against it.
```

第一行就是要給用戶端的 **API 連結**。這裡印的結尾已經帶 `/v1`；`llmop client` 的指令帶不帶 `/v1` 都收。

**出錯怎麼辦**：網址是 `http://127.0.0.1:8782/…` 開頭 → 通道還沒通，等一下再打一次。

> **快速通道（quick tunnel）的網址每次重開都會變。** 重開 `llmop serve`、重開機、通道斷掉重連，都會換一個新網址。
> 換了之後：
>
> 1. 再打一次 `llmop tunnel show-api`，把新連結私下給每一位用戶端。**key 不用換。**
> 2. 用戶端執行 `llmop client set-link --profile <名稱> <新的 API 連結>`（見 [6.4](#64-連結換了set-link)）。
> 3. 放在**別台電腦**的 worker 要改它設定檔的 `gateway_url`（見 [5.4](#54-worker-在另一台電腦才需要註冊碼)）。
>
> 快速通道只適合試用。要長期用、網址固定，請用自己的網域設 Cloudflare 具名通道（README「通道與更換 API 連結」）。

### 4.7 建一把明文的 key

**做什麼**：替每位用戶端（或每台裝置）建一把 key。

**指令**：管理頁「API Keys」→「建立 API Key」→ 填名稱、選等級 →「建立金鑰」。或：

```
llmop create-key alice --tier light
```

**會看到：**

```
[OK] created key_0123456789abcdef (alice), tier light
     API key: sk-llop-EXAMPLE…
     (shown only once - send it to the user privately)
```

**key 只顯示這一次。** 把 **API 連結 ＋ key** 私下交給對方。

到期時間（選填）在管理頁建立視窗的「進階」裡設；`llmop create-key` 指令沒有到期時間的選項。

### 4.8 建一把「必須加密」的 key

加密的 key 比明文多三個前提，**缺一個就會卡住**：

| 前提 | 沒有會怎樣 |
|---|---|
| ① 這台伺服器裝了加密套件（免安裝版已內含；Python 版安裝時要有 `[server,secure]`） | 管理頁「設定 → Workers」顯示「這台伺服器沒有啟用加密模式」 |
| ② 有一台 worker **上線、而且看得到模型**（[第 5 節](#5-worker-篇在跑模型的電腦上)） | key 建得出來，但用戶端 `llmop client add` 會失敗（`fingerprint_mismatch`），因為沒有 worker 可以核對 |
| ③ 用戶端**先**把他的簽章公鑰交給你（[6.2](#62-加密prepare--交公鑰--add)） | 建立視窗選了「必須加密」卻沒貼公鑰 → 被拒絕：`A key with encryption 'required' needs the user's 'sig_public_key'.` |

**為什麼一定要先拿到公鑰**：「必須加密」的 key 規定「每一筆請求都要有這位用戶端的印章」。
你不先告訴閘道印章長什麼樣（公鑰），閘道就沒辦法驗。所以順序固定是：**用戶端先 `prepare` → 你再建 key**。

**指令**：管理頁「API Keys」→「建立 API Key」→「端對端加密」選**必須加密** →
在「使用者的簽章公鑰」貼上用戶端給你的 43 個字元 →「建立金鑰」。或：

```
llmop create-key alice --encryption required --sig-key <用戶端的簽章公鑰>
```

**出錯怎麼辦**：

- `'sig_public_key' must be a base64url Ed25519 public key (32 bytes)` → 貼錯東西了。
  最常見是貼成**註冊碼**（`llmop_reg_…`）或**指紋**（22 個字元）。要貼的是用戶端 `llmop client prepare` 印出的 `public_key`（43 個字元）。
- 用戶端之後換了簽章金鑰（例如他執行過 `forget`）：在「API Keys」頁點那把 key → 編輯 → 把簽章公鑰換成他新的那一串。

然後交給用戶端三樣東西：**API 連結 ＋ 這把 key ＋ worker 指紋**。
指紋請用**另一個管道**給（當面、電話、另一個通訊軟體），不要跟連結和 key 放在同一則訊息。

### 4.9 對外之前檢查一次

```
llmop audit exposure
```

最後一行是 `OK - nothing exposed that should not be.` 才把連結給別人。有 `[FAIL]` 先照那一行修。

---

## 5. worker 篇：在跑模型的電腦上

### 5.1 什麼時候需要 worker

| 情況 | 需要 worker 嗎 | 需要註冊碼嗎 |
|---|---|---|
| 只發明文的 key | 不需要，整節跳過 | — |
| 要發「必須加密」的 key，模型和 `llmop serve` 在**同一台電腦** | 需要（[5.2](#52-最常見worker-跟閘道在同一台電腦)） | **不需要**，`llmop serve` 自己處理 |
| 要發「必須加密」的 key，模型在**另一台電腦** | 需要（[5.4](#54-worker-在另一台電腦才需要註冊碼)） | **需要** |

### 5.2 最常見：worker 跟閘道在同一台電腦

**做什麼**：讓 `llmop serve` 啟動時順便把 worker 帶起來。

**步驟：**

1. 用記事本打開 `config.yaml`，把 `roles: [gateway]` 改成 `roles: [gateway, worker]`，存檔。
2. 建立 worker 的金鑰與設定檔（只做一次）：

   ```
   llmop worker init
   ```

   **會看到：**

   ```
   已建立金鑰檔 …keys.json（權限 0600）。
   目前的金鑰（請把 key_id 與 public_key 釘選到用戶端設定）：
     key_id     : <FINGERPRINT>
     public_key : <43 個字元>
     建立時間   : 2026-01-01 00:00:00 UTC
   已建立設定檔 …config.json；請確認 gateway_url 與 backends 後再執行 llmop worker run。
   ```

   **`key_id` 那 22 個字元就是指紋。**
3. **用 LM Studio 的人一定要做 [5.3](#53-確認-worker-真的看得到模型最常踩的雷)**（預設是 Ollama）。
4. 關掉 `llmop serve` 的視窗，重新啟動。

**會看到**：啟動視窗多一行：

```
  Worker    : in-process, key_id <FINGERPRINT> (clients pin this key)
```

接著幾秒內出現（重點是最後的模型數量**不能是 0**）：

```
… 已連上閘道：worker_id=…，1 把金鑰，1 個模型
```

（每一行最前面還有時間之類的字，這裡用 `…` 省略。）這種同一台的 worker **不用自己跑 `llmop worker run`，也不用註冊碼**。

**出錯怎麼辦**：

- `WARNING: worker not started: no keys yet; run once:  llmop worker init` → 還沒做第 2 步。
- `WARNING: worker not started (ConfigError); run once:  llmop worker init`，但你明明做過 init →
  worker 的設定檔**寫壞了**（少逗號、少括號、`kind` 打錯）。照 [5.3](#53-確認-worker-真的看得到模型最常踩的雷) 的範例修正。
  再跑一次 `init` 沒有用，它看到檔案已經在就不會動它。
- `llmop worker needs the secure extra` → Python 版安裝時漏了 `secure`。

### 5.3 確認 worker 真的看得到模型（最常踩的雷）

**症狀**（2026-12 實測遇到）：啟動視窗出現這兩行——

```
… 無法取得 ollama http://127.0.0.1:11434 的模型清單（…）
… 已連上閘道：worker_id=…，1 把金鑰，0 個模型
```

**意思**：worker 連上閘道了，但它**去問 Ollama 有哪些模型，而你跑的是 LM Studio**，所以一個模型都拿不到。
結果是：明文照常能用（明文不經過 worker），加密卻完全不通，用戶端 `llmop client add` 會回 `fingerprint_mismatch`。

**為什麼**：有**兩份**設定檔，各管各的。

| 設定檔 | 誰用 | 怎麼設模型後端 |
|---|---|---|
| `config.yaml` | 閘道（明文） | `llmop init --backend-type …`，或管理頁「設定 → 後端與模型」 |
| worker 的 `config.json` | worker（加密） | **要自己用記事本改**；`llmop worker init` 寫出來的預設是 Ollama |

你在 `llmop init` 選了 LM Studio，**不會**自動帶到 worker 那一份。

**worker 設定檔在哪：**

| 版本 | 位置 |
|---|---|
| 免安裝版 | 解壓縮資料夾裡的 `data\llmop_home\worker\config.json` |
| Python 版（Windows） | `%USERPROFILE%\.llmop\worker\config.json` |
| Python 版（macOS／Linux） | `~/.llmop/worker/config.json` |

（一般規則：`$LLMOP_HOME/worker/config.json`；沒設 `LLMOP_HOME` 就是家目錄下的 `.llmop`。）

**怎麼改成 LM Studio：**

1. 打開它。免安裝版在 `Command-Prompt.bat` 的視窗打：

   ```bat
   notepad data\llmop_home\worker\config.json
   ```

   Python 版（PowerShell）：

   ```powershell
   notepad $HOME\.llmop\worker\config.json
   ```

2. 找到 `"backends"` 那一段。改之前：

   ```json
     "backends": [
       {
         "kind": "ollama",
         "base_url": "http://127.0.0.1:11434"
       }
     ],
   ```

   改之後（`1234` 換成 LM Studio 畫面上的埠號）：

   ```json
     "backends": [
       {
         "kind": "openai",
         "base_url": "http://127.0.0.1:1234"
       }
     ],
   ```

   `kind` 寫 `openai` 不是打錯：LM Studio 用的是「OpenAI 相容」的介面，worker 只認 `ollama` 和 `openai` 這兩種寫法。

3. 改完的整個檔案長這樣（其他行不要動）：

   ```json
   {
     "gateway_url": "ws://127.0.0.1:8781/worker/ws",
     "backends": [
       {
         "kind": "openai",
         "base_url": "http://127.0.0.1:1234"
       }
     ],
     "expose_models": [],
     "max_concurrency": 2,
     "request_timeout": 1800,
     "pinned_clients": []
   }
   ```

4. 存檔，**關掉 `llmop serve` 再重開**（worker 只在啟動時讀這個檔）。

**改對了會看到**：`已連上閘道：…，1 把金鑰，1 個模型`（數字是你載入的模型數），而且沒有「無法取得…模型清單」那一行。
管理頁「設定 → Workers」那一列的「模型」欄也會列出模型名稱，狀態是上線。

**規則**（寫錯 worker 會拒絕啟動）：

- `base_url` 只能是這台電腦自己：`http://127.0.0.1:<埠號>` 或 `http://localhost:<埠號>`。不能填別台電腦的位址，也不能用 `https://`。
- `base_url` 只寫到埠號，後面**不要**加 `/v1`。
- 每個後端只能有 `kind`、`base_url`；`openai` 類型可以多一個 `api_key`（後端自己要密碼時才填）。多打別的欄位會被拒絕。
- 兩種都有的話可以列兩個，用逗號隔開：
  `{"kind": "ollama", "base_url": "http://127.0.0.1:11434"}, {"kind": "openai", "base_url": "http://127.0.0.1:1234"}`。

**如果只是模型軟體晚一點才開**：不用重啟。worker 每 60 秒重新問一次，問到了會印 `模型清單已更新：…`。
要重啟的只有「改了設定檔」這種情況。

### 5.4 worker 在另一台電腦（才需要註冊碼）

閘道在 A 電腦、模型在 B 電腦時，B 電腦要自己跑 worker，並且用**註冊碼**向閘道報到一次。

**在 A（閘道）：**

1. 管理頁「設定」→「Workers」→「新增 worker」→ 取個名字。
2. 跳出「Worker 註冊 token」視窗，裡面是 `llmop_reg_…`。**只顯示這一次、只能用一次、1 小時內要用掉。** 複製起來，私下交給 B。
3. `llmop tunnel show-api` 看 API 連結，也交給 B。

**在 B（跑模型的電腦）：**

1. 建立金鑰與設定檔：

   ```
   llmop worker init
   ```

2. 打開 worker 的 `config.json`（位置見 5.3），改兩個地方：
   - `gateway_url`：改成 `wss://api.example.test/<secret-path>/worker/ws`
     （就是 API 連結把 `https` 換成 `wss`、去掉結尾的 `/v1`、再接 `/worker/ws`）。
   - `backends`：指到 B 自己的模型軟體（做法同 5.3）。
3. 第一次啟動，帶上註冊碼：

   ```
   llmop worker run --reg-token llmop_reg_…
   ```

   免安裝版：`Start-Worker.bat --reg-token llmop_reg_…`。

**會看到：**

```
目前的金鑰（用戶端應釘選這個值）：
  key_id     : <FINGERPRINT>
  public_key : <43 個字元>
  建立時間   : 2026-01-01 00:00:00 UTC
… INFO llmop.worker.link: 已向閘道註冊，worker_id=…
… INFO llmop.worker.link: 已連上閘道：worker_id=…，1 把金鑰，1 個模型
```

**之後每次啟動都不用再帶註冊碼**：

```
llmop worker run
```

（帶了也沒關係，它會說 `已經註冊過（state.json 存在），忽略 --reg-token。`）

**出錯怎麼辦：**

| 看到 | 意思 | 怎麼辦 |
|---|---|---|
| `這台 worker 尚未註冊：第一次執行請加上 --reg-token（向閘道管理員索取）。` | 第一次啟動沒帶註冊碼 | 加上 `--reg-token` |
| `worker 已停止：閘道拒絕了註冊權杖（可能已使用過或已過期）。…` | 註冊碼用過了，或超過 1 小時 | 見下面「註冊碼過期」 |
| `worker 已停止：閘道拒絕了這台 worker 的憑證。…` | 這台 worker 在管理頁被撤銷了 | 刪掉 worker 資料夾裡的 `state.json`，請管理員新增一台 worker、拿新的註冊碼，重新註冊 |
| `與閘道的連線失敗：…`，然後 `… 秒後重新連線` 一直重複 | 連不上閘道 | `gateway_url` 打錯、API 連結換了、或閘道沒開 |
| `gateway_url 必須是 wss://…` | 寫成 `https://` 或 `ws://` | 連到別台一律 `wss://` |

**註冊碼過期怎麼辦**：管理頁目前沒有「重新發註冊碼」的按鈕。
到「設定 → Workers」，把那一列還在「等待註冊」的 worker **撤銷**，再「新增 worker」拿一組新的註冊碼。
B 電腦上的金鑰不用重做，指紋也不會變。

### 5.5 怎麼看指紋

在**跑 worker 的那台電腦**上：

```
llmop worker show-key
```

**會看到：**

```
目前的金鑰：
  key_id     : <FINGERPRINT>
  public_key : <43 個字元>
  建立時間   : 2026-01-01 00:00:00 UTC
```

`key_id` 那 22 個字元就是指紋。管理頁「設定 → Workers」的「指紋」欄也看得到，兩邊應該**一字不差**。
把指紋交給用戶端時，用**另一個管道**（不要跟 API 連結、key 同一則訊息）。

為什麼要這麼麻煩：指紋是用戶端用來確認「幫我解密的真的是你那台」的唯一依據。
如果指紋跟連結走同一條路被人改掉，用戶端就會把內容加密給別人。

### 5.6 怎麼換 worker

| 想做的事 | 怎麼做 | 用戶端要做什麼 |
|---|---|---|
| **換一台電腦跑 worker** | 新電腦照 5.4 做一次（新的註冊碼、新的指紋）；確認新的上線後，在管理頁撤銷舊的 | 用新指紋執行 `llmop client pin --profile <名稱> --fingerprint <新指紋>` |
| **同一台 worker 換金鑰**（定期更換，或懷疑私鑰外流） | `llmop worker rotate-key` → 重啟 worker → 把新指紋給用戶端 → 都換好後 `llmop worker prune-keys` 刪舊私鑰、再重啟 | 同上；舊指紋可以 `llmop client unpin --profile <名稱> <舊指紋>` 拿掉 |
| **不要某台 worker 了** | 管理頁「設定 → Workers」那一列按撤銷。立刻斷線，而且連不回來 | 沒有別的 worker 時，加密請求會失敗 |

換金鑰的完整步驟：[secure/DEPLOY.md 第 6 節](secure/DEPLOY.md#6-worker-金鑰輪替)。

---

## 6. 用戶端篇：拿到 key 的人

你**不需要**模型、不需要顯示卡。先分清楚管理員給你的是哪一種：

| 管理員給你 | 你走哪條路 |
|---|---|
| API 連結 ＋ key | 明文：[6.1](#61-明文add-plain) |
| 他說「要加密」，並跟你要一串「公鑰」 | 加密：[6.2](#62-加密prepare--交公鑰--add) |

只用明文、而且手上的工具本身就支援「OpenAI 相容」的話，連 `llmop` 都不用裝，直接看 [6.6](#66-不裝-llmop直接用-openai-相容工具只限明文)。

**安裝**（需要 Python 3.11 以上；詳細步驟見 [TUTORIAL 步驟 B1–B3](TUTORIAL.md#步驟-b1打開-powershell確認-python)）：

```
python -m pip install "localllm-outsider-provider[sdk] @ https://github.com/ChouYangEn0401/LocalLLMOutsiderProvider/releases/download/v0.4.0a3/localllm_outsider_provider-0.4.0a3-py3-none-any.whl"
```

下面一直出現的 `--profile <名稱>`：**設定檔（profile）**＝在你電腦上幫「這一組連結＋key」取的名字，例如 `home`。
之後程式只要寫這個名字，不用再碰 key。名字只能用英文、數字、底線、連字號。

### 6.1 明文：`add-plain`

**做什麼**：把 API 連結和 key 存成一個設定檔。

**指令：**

```
llmop client add-plain --profile tiny --api-link <API_LINK>
```

它會問 key。**貼上後畫面不會出現任何字，這是正常的**，按 Enter：

```
API key（不會顯示）：
```

**會看到：**

```
已建立明文設定檔「tiny」（sk-llop-…xxxx，https://api.example.test/…）
```

key 和秘密路徑只顯示一小部分，是故意的。

**出錯怎麼辦：**

- `API key 必須以 sk-llop- 或 llmop_sk_ 開頭` → 貼錯了（是不是貼成註冊碼或指紋？），或前後多了空白。
- `API 連結必須是 https://…` → 連結要 `https://` 開頭。
- `設定檔「tiny」已存在…` → 見[第 8 節 `profile_exists`](#8-常見錯誤對照表)。

### 6.2 加密：`prepare` → 交公鑰 → `add`

加密要來回一趟，順序不能換：

```
 你（用戶端）                                管理員
 ① llmop client prepare
    印出 public_key  ───── 交給他 ─────►   ② 建「必須加密」的 key，貼上你的 public_key
                                              
 ④ llmop client add   ◄──── 交給你 ─────   ③ API 連結 ＋ key ＋ worker 指紋
```

#### 簽章公鑰是怎麼來的（零基礎版）

加密模式下，光有 key 還不夠。key 會經過 Cloudflare，萬一被看到，別人就能冒用。
所以多加一道：**每一筆請求都要蓋你的印章**。

- `llmop client prepare` 在**你的電腦上**做出一對鑰匙（技術名稱是 Ed25519 金鑰對）：
  - **私鑰**＝印章本體。留在你的電腦，哪裡都不去。
  - **公鑰**＝印鑑證明。可以給別人看；別人拿它只能「驗印」，沒辦法「蓋印」。
- 你把**公鑰**交給管理員，他把它綁在你的 key 上。
- 之後你的每一筆請求，SDK 都自動用私鑰蓋印。閘道和 worker 用公鑰驗，印不對就拒絕。

所以公鑰**不是**管理員給你的，也**不是**從網站下載的：**是你自己的電腦當場做出來的。**

#### ① 產生簽章金鑰

**指令：**

```
llmop client prepare --profile home
```

**會看到：**

```
Created the signing key of profile 'home' (the private key never leaves this computer).
public_key: <43 個字元>
sig_key_id: <一小串字>
Send the public_key to the owner; they create your API key with it (encryption: required).
```

把 `public_key:` 後面那 43 個字元**交給管理員**。（`sig_key_id` 只是它的簡稱，不用給。）

再執行一次同樣的指令不會做新的，第一行會變成 `Reusing the signing key …`，印出**同一把**公鑰。忘記抄的時候可以放心再跑。

**私鑰存在哪：**

| 檔案 | 內容 |
|---|---|
| `$LLMOP_HOME/client/<名稱>/signing_key.json` | 簽章**私鑰**。永遠不離開這台電腦 |
| `$LLMOP_HOME/client/<名稱>/config.json` | API 連結、API key、釘選的 worker（`add` 之後才有） |

`$LLMOP_HOME` 沒設定時是家目錄下的 `.llmop`（Windows：`%USERPROFILE%\.llmop`；免安裝版：資料夾裡的 `data\llmop_home`）。
資料夾和檔案都會被設成**只有你這個使用者帳號讀得到**。

**為什麼私鑰不能外流**：拿到你的 key ＋ 私鑰的人，就能冒用你的額度送加密請求。
不要把這個資料夾分享、上傳、放進雲端同步、或 commit 進程式碼庫。

#### ② ③ 等管理員

管理員建好 key 後，會交給你三樣：**API 連結、key、worker 指紋**（22 個字元）。

#### ④ 存起來並核對指紋

**指令：**

```
llmop client add --profile home --api-link <API_LINK> --fingerprint <FINGERPRINT> --test
```

它會問 key（畫面不顯示），貼上按 Enter：

```
API key (hidden):
```

**會看到：**

```
Saved profile 'home' (sk-llop-…xxxx)
Worker fingerprint matches; pinned: <FINGERPRINT>
transport: e2e  status: ready  API link: https://api.example.test/…
test reply: …
```

- `Worker fingerprint matches; pinned` ＝ 指紋對上了，以後只加密給這一台。
- `transport: e2e` ＝ 走加密。
- `test reply:` 後面是模型回的一句話。**會先思考的模型可能沒回出字**：`--test` 只給 256 個 token 的回答上限，可能全被思考用掉，這時這一行會印「連上了，但模型這次沒回出字（思考型模型常見，不是錯誤）」。
  只要前三行都對、沒有「錯誤」，就算成功；用 [6.5](#65-在程式裡用python-sdk) 的程式再問一次確認。

**出錯怎麼辦**（很重要，請看完再動手）：

| 看到 | 意思 | 怎麼辦 |
|---|---|---|
| `no signing key for this profile yet: run llmop client prepare first …` | 沒做第 ① 步，或 `--profile` 名字跟 ① 不一樣 | 用同一個名字先 `prepare` |
| `伺服器沒有公布這個指紋的金鑰（worker 沒上線，或指紋打錯）；沒有釘選` | 見[第 8 節 `fingerprint_mismatch`](#8-常見錯誤對照表) | **不要 `forget`。** 問題排除後用下面的 `pin` 補上 |
| `指紋不符，可能被調包，沒有釘選` | 伺服器給的資料跟指紋對不起來 | **停下來**，用別的管道跟管理員重新核對指紋 |
| 再跑一次 `add` 出現 `設定檔「home」已存在…` | 上一次 `add` 其實已經把連結和 key 存好了，只差指紋沒對上 | **不要 `forget`。** 用下面的 `pin` |

**`add` 在指紋那一步失敗時，連結和 key 已經存好了**（設定檔處於「還沒完成」的狀態）。這時要做的是**補釘指紋**，不是重來：

```
llmop client pin --profile home --fingerprint <FINGERPRINT>
```

**會看到：**

```
已釘選：<FINGERPRINT>（模型：example-model）
```

#### 小心 `forget`：它會把簽章私鑰一起刪掉

```
llmop client forget --profile home --yes
```

這個指令刪掉**整個設定檔資料夾**：API 連結、key、釘選的指紋，**還有簽章私鑰**。

後果（實測踩過）：

1. 私鑰沒了 → 之前交給管理員的那把**公鑰作廢**。
2. 再 `prepare` 會做出**一把全新的**公鑰，跟管理員那邊綁的不一樣。
3. 這時用舊 key 送加密請求，會被拒絕（簽章不對，`bad_signature`）。

**所以 `forget` 之後一定要：**

1. `llmop client prepare --profile home` → 拿到**新的** `public_key`。
2. 把新公鑰交給管理員，請他在那把 key 上**換綁**（管理頁「API Keys」→ 編輯 → 簽章公鑰），或重建一把 key。
3. `llmop client add --profile home --api-link <API_LINK> --fingerprint <FINGERPRINT> --test`。

`forget` **不會**撤銷伺服器上的 key；要讓 key 失效得請管理員撤銷。

#### 換電腦、重灌怎麼辦

私鑰跟著電腦走。新電腦上沒有舊私鑰，就等於上面 `forget` 之後的狀況：
在新電腦 `prepare` → 新公鑰交給管理員換綁 → `add`。

每台電腦最好**各用各的 key、各做各的 `prepare`**，不要把私鑰檔案複製來複製去。這樣哪一台掉了，請管理員撤銷那一把就好。

### 6.3 檢查設定

**指令：**

```
llmop client profiles
```

**會看到**（一行一個設定檔：名稱、走明文或加密、狀態、連結、釘了幾台 worker）：

```
home	e2e	ready	https://api.example.test/…	釘選 1
tiny	plain	ready	https://api.example.test/…	釘選 0
```

狀態是 `incomplete` 表示加密的設定檔還沒釘指紋（用 `pin` 補上）。

進一步檢查（不會送出任何對話內容）：

```
llmop client self-check --profile home
```

**會看到**每一項一行，全部 `PASS` 就沒問題：

```
PASS  檔案權限：config.json　只有本人
PASS  檔案權限：signing_key.json　只有本人
PASS  設定檔完整
PASS  API 連結連得到
PASS  API key 有效（e2e）　1 個模型
PASS  明文被拒（必須加密的 key）　encryption_required
PASS  沒有簽章的請求被拒　bad_signature
```

`FAIL  檔案權限…` → 加 `--fix` 再跑一次。其他 `FAIL` 對照[第 8 節](#8-常見錯誤對照表)。

### 6.4 連結換了：`set-link`

管理員說「網址換了」，或你看到 `link_changed`：

```
llmop client set-link --profile home <新的 API 連結>
```

**會看到：**

```
已換成新的 API 連結：https://api.example.test/…
```

**key、簽章金鑰、指紋都不用動。** 多一行 `（試連失敗：…已經存下，稍後再試）` 表示新連結存好了，只是現在連不上。

### 6.5 在程式裡用（Python SDK）

**問一句話、列出模型：**

```python
from llmop.sdk import Client, SdkError

try:
    with Client.from_profile("home") as client:
        # 列出這個設定檔用得到的模型
        for m in client.models():
            print("模型：", m.id)

        # 問一句。思考型模型 max_tokens 至少給 4096。
        reply = client.chat(
            {"messages": [{"role": "user", "content": "用一句話介紹你自己"}]},
            max_tokens=4096,
        )
        print(reply["choices"][0]["message"]["content"])
except SdkError as e:
    print(f"錯誤（{e.kind_hint}）{e.code}：{e.message}")
```

**會看到**：先印出模型名稱，等一下印出回答。

- `client.models()`：加密的設定檔**只列你釘選的那台 worker** 提供的模型；一個都沒有＝worker 沒上線或沒有模型。
- `client.chat(...)`：回傳的形狀跟 OpenAI 的 chat completion 一樣。不支援串流。
- 要指定模型：`client.chat({...}, model="example-model")`。
- `client.me()`：這個設定檔的資訊（連結和 key 都遮住）。明文的 key 還會帶伺服器上的剩餘用量。

**用程式建立設定檔**（跟上面的指令做同一件事）：

```python
import getpass
from llmop.sdk import prepare_key, add_key, add_plain, list_profiles

# 明文：等於 llmop client add-plain
add_plain("<API_LINK>", getpass.getpass("API key: "), profile="tiny")

# 加密第 ① 步：等於 llmop client prepare
public_key, sig_key_id, created = prepare_key("home")
print("把這一串交給管理員：", public_key)

# 加密第 ④ 步：等於 llmop client add（管理員建好 key 之後才做）
result = add_key("<API_LINK>", getpass.getpass("API key: "), profile="home",
                 worker_fingerprint="<FINGERPRINT>", test=True)
print(result.transport, result.status, result.pinned)

print(list_profiles())   # ['home', 'tiny']
```

**key 用 `getpass` 當場輸入，不要直接寫在程式裡。**

### 6.6 不裝 llmop：直接用 OpenAI 相容工具（只限明文）

任何支援「OpenAI 相容」的工具，填這兩格就能用：

| 欄位 | 填什麼 |
|---|---|
| Base URL | **API 連結 ＋ `/v1`**，例如 `https://api.example.test/<secret-path>/v1` |
| API key | `<API_KEY>` |

Python 的例子（key 從環境變數讀，不寫死在程式裡）：

```python
import os
from openai import OpenAI

client = OpenAI(base_url="https://api.example.test/<secret-path>/v1", api_key=os.environ["LLOP_API_KEY"])
print([m.id for m in client.models.list()])
reply = client.chat.completions.create(
    model="any", max_tokens=4096,
    messages=[{"role": "user", "content": "你好"}],
)
print(reply.choices[0].message.content)
```

注意：

- 「必須加密」的 key 走這條路會被拒絕（403 `encryption_required`）。
- 回答超過約 100 秒會被 Cloudflare 切斷（524）。
- 內容 Cloudflare 和閘道都看得到。

---

## 7. 逐步清單（照著打勾）

### 給管理員

**我要準備：** 一台跑得動模型的電腦、LM Studio 或 Ollama、`llmop`、`cloudflared`。

明文（每個人都要做）：

- [ ] 模型軟體開著，模型載入了（4.2）
- [ ] `llmop init` 完成，設好管理頁密碼（4.3）
- [ ] `llmop check` 最後一行是 `All good.`（4.4）
- [ ] `llmop serve` 開著，管理頁登得進去（4.5）
- [ ] 通道打開，`llmop tunnel show-api` 印出 `https://` 開頭的連結（4.6）
- [ ] `llmop audit exposure` 最後一行是 `OK`（4.9）
- [ ] 替對方建一把 key，當下把 key 抄下來（4.7）
- [ ] **私下**把「API 連結 ＋ key」交給對方

要發加密的 key，再加：

- [ ] `config.yaml` 的 `roles` 有 `worker`，做過 `llmop worker init`（5.2）
- [ ] 用 LM Studio 的話，worker 的 `config.json` 已改成 `"kind": "openai"`（5.3）
- [ ] 重啟後看到 `已連上閘道：…，N 個模型`，**N 不是 0**（5.3）
- [ ] `llmop worker show-key` 抄下指紋（5.5）
- [ ] **先**收到對方的簽章公鑰（43 個字元）
- [ ] 建 key 時選「必須加密」並貼上那把公鑰（4.8）
- [ ] 私下交給對方「API 連結 ＋ key」；**另一個管道**交「指紋」

之後要記得：

- [ ] 快速通道網址換了 → 把新連結通知每個人（4.6）
- [ ] 有人不用了、或 key 可能外流 → `llmop revoke-key <ID>`

### 給用戶端

**我會從管理員拿到：**

| | 明文 | 加密 |
|---|---|---|
| API 連結 | ✔ | ✔ |
| API key（`sk-llop-…`） | ✔ | ✔（「必須加密」的） |
| worker 指紋（22 個字元） | — | ✔ |
| 註冊碼（`llmop_reg_…`） | **不會拿到，也不需要** | **不會拿到，也不需要** |

**我要交給管理員：** 明文＝沒有。加密＝我的簽章公鑰（43 個字元）。

明文：

- [ ] 裝好 SDK（或決定直接用 OpenAI 相容工具，6.6）
- [ ] `llmop client add-plain --profile <名稱> --api-link <API_LINK>`，貼上 key（6.1）
- [ ] `llmop client self-check --profile <名稱>` 全部 `PASS`（6.3）
- [ ] 用 6.5 的程式問一句，有回答

加密：

- [ ] 裝好 SDK
- [ ] `llmop client prepare --profile <名稱>`（6.2 ①）
- [ ] 把印出的 `public_key` 交給管理員
- [ ] 等管理員交回：API 連結、key、指紋
- [ ] `llmop client add --profile <名稱> --api-link <API_LINK> --fingerprint <FINGERPRINT> --test`（6.2 ④）
- [ ] 看到 `Worker fingerprint matches; pinned` 和 `transport: e2e`
- [ ] `llmop client self-check --profile <名稱>` 全部 `PASS`（6.3）
- [ ] 用 6.5 的程式問一句，有回答
- [ ] 記住：**不要隨便 `forget`**；指紋沒對上用 `pin` 補

---

## 8. 常見錯誤對照表

`llmop client …` 指令出錯時印 `錯誤（<分類>）：<說明>`；自己寫程式時，[6.5](#65-在程式裡用python-sdk) 的範例會印 `錯誤（<分類>）<代碼>：<說明>`。
下表用**代碼**（或說明裡的關鍵字）找。直接打 API 的工具，代碼在回應 JSON 的 `error.code`。

### key 的問題

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| `key_expired`（HTTP 401） | 這把 key 有設到期時間，時間到了 | 請管理員延長到期時間，或建一把新的 |
| `key_disabled`（HTTP 403） | 管理員**暫停**了這把 key（不是刪掉，可以再打開） | 請管理員重新啟用 |
| `key_revoked`（HTTP 401） | 管理員**撤銷**了這把 key（救不回來） | 請管理員建一把新的 |
| `invalid_api_key`（HTTP 401） | key 打錯、貼不完整，或根本不是這台伺服器的 key | 重新貼一次；確認連結和 key 是同一位管理員給的 |
| `encryption_required`（HTTP 403） | 這是「必須加密」的 key，卻拿去走明文（例如直接填進 OpenAI 相容工具） | 用 `llmop client prepare` → `add` 建加密設定檔（6.2） |
| `unauthorized`（**加密**入口） | 加密入口不細分原因：key 無效、**過期**、被撤銷、被暫停，都回這一個 | 用下面第 9 節的 `/v1/me` 檢查，或請管理員在管理頁看這把 key 的狀態 |
| `bad_signature`（**加密**入口） | 印章不對：這把 key **沒綁簽章公鑰**，或綁的是**別把**公鑰（例如你 `forget` 之後重新 `prepare` 過、換了電腦、或 `--profile` 名字用錯） | `llmop client prepare --profile <名稱>` 再印一次公鑰，請管理員對照、換綁（4.8） |

### 設定檔的問題（用戶端本機）

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| `profile_exists`：`設定檔「…」已存在` | 這個名字已經有設定檔了。最常見：上一次 `add` 在核對指紋時失敗，但連結和 key 其實已經存好 | **加密的設定檔**：先試 `llmop client pin --profile <名稱> --fingerprint <指紋>`，通常這樣就好。真的要整個重來才 `llmop client forget --profile <名稱> --yes`——**它會連簽章私鑰一起刪**，之後要重新 `prepare` 並請管理員換綁公鑰（6.2）。**明文的設定檔**：`forget` 後重新 `add-plain` 即可，或換一個名字 |
| `profile_incomplete`：`no signing key for this profile yet` | 要建加密設定檔，但這個名字還沒做過 `prepare`（或 `forget` 把私鑰刪了） | `llmop client prepare --profile <名稱>` → 公鑰交給管理員 → 再 `add` |
| `profile_not_found`：`找不到設定檔「…」` | 名字打錯，或還沒建 | `llmop client profiles` 看有哪些 |
| `key_revoked`：`設定檔「…」的 API key 已撤銷` | 設定檔裡的 key 被標成已撤銷或是空的 | 請管理員給新 key，重新建設定檔 |

### 加密連不上

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| `fingerprint_mismatch`：`伺服器沒有公布這個指紋的金鑰（worker 沒上線，或指紋打錯）` | 伺服器現在公布的 worker 裡，沒有一台是這個指紋。四種可能：**① worker 沒上線**；**② worker 上線了但 0 個模型**（伺服器是「每個模型列一筆」，沒有模型就一筆都沒有）；**③ 指紋打錯或少字**；**④ 把註冊碼（`llmop_reg_…`）或別的東西當成指紋** | 用戶端：確認是 22 個字元、不是 `llmop_reg_` 開頭。管理員：看啟動視窗有沒有 `已連上閘道：…N 個模型` 而且 N 不是 0（5.3）。修好後用戶端 `llmop client pin` 補上，**不用 `forget`** |
| `fingerprint_mismatch`：`指紋不符，可能被調包` | 伺服器給的公鑰算出來的指紋跟你手上的不一樣 | **停下來。** 用別的管道跟管理員核對指紋 |
| 加密入口的模型清單（`/e2e/v1/models`）回 0 筆；`client.models()` 是空的 | 沒有 worker 在線，或 worker 沒有模型，或你釘選的那台不在線 | 管理員照 5.3 檢查。**明文正常不代表加密正常**，兩條路是分開的 |
| `model_unavailable`：`沒有任何已釘選的 worker 在線上` | 你釘選的 worker 現在不在線（或它換了金鑰） | 請管理員確認 worker 開著；換過金鑰就用新指紋 `pin` |
| `not_pinned`：`這個設定檔不能走加密` | 設定檔沒有簽章金鑰，或還沒釘選任何 worker | 加密設定檔：`pin` 補上。明文設定檔本來就不能走加密 |
| `stale_timestamp` | 你的電腦時間跟伺服器差超過 5 分鐘 | 打開作業系統的「自動設定時間」 |
| `worker_disconnected` | 回答到一半 worker 斷線 | 再送一次；常發生就請管理員看 worker |

### 用量、太慢、連不到

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| HTTP 429，`rate_limit_exceeded` | 這把 key 每分鐘的請求次數用完了 | 回應裡的 `Retry-After` 是「幾秒後可以再試」，等那麼久。SDK 裡是 `e.retry_after` |
| HTTP 429，`tokens_limit_exceeded`（加密入口是 `quota_exceeded`） | 這把 key 在這個時段的 token 額度（用量桶）空了 | 同上，看 `Retry-After`。舊的用量會隨時間慢慢退出去，不用等整個時段。常常不夠就請管理員調等級 |
| HTTP **524**，或大約 100 秒後斷掉、`timeout` | 明文的回答太久，Cloudflare 等不到就切斷 | 把 `max_tokens` 調小；或改用加密（不受這個限制）；或請管理員開公開串流（`server.public_stream`） |
| 回答是**空白**（沒有錯誤） | 會先思考的模型：`max_tokens` 太小，全花在思考上，還沒開始寫答案 | `max_tokens` 至少 `4096`。`llmop client add --test` 的 `test reply:` 空白也是這個原因，不算失敗 |
| `link_changed`：`API 連結已更換` | 通道網址換了，或管理員換了秘密路徑 | 跟管理員拿新連結 → `llmop client set-link --profile <名稱> <新連結>`（6.4）。key 不用換 |
| `network_error`／分類是 `offline` | 連不上：管理員的 `llmop serve` 沒開、通道沒開，或你的網路有問題 | 請管理員確認視窗還開著、通道是開的 |

### worker 那台電腦

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| `閘道拒絕了註冊權杖（可能已使用過或已過期）` | 註冊碼只能用一次、1 小時過期 | 管理頁撤銷那台「等待註冊」的 worker，新增一台，拿新的註冊碼（5.4） |
| `這台 worker 尚未註冊：第一次執行請加上 --reg-token` | 另一台電腦的 worker 第一次啟動沒帶註冊碼 | 加上 `--reg-token llmop_reg_…` |
| `已連上閘道：…，0 個模型` ＋ `無法取得 ollama … 的模型清單` | worker 的後端設成 Ollama，但實際跑的是別的（例如 LM Studio） | 改 worker 的 `config.json`（5.3） |
| `後端 base_url 必須是 http:// 加上本機迴圈位址` | `base_url` 填了別台電腦或 `https://` | 只能填 `http://127.0.0.1:<埠號>` |

---

## 9. 已知行為（2026-12 實測，版本 0.4.0a3）

以下是一次真實整合實驗觀察到的行為（一台電腦同時當閘道、worker、跑 LM Studio；另外兩個程式當用戶端；經 Cloudflare 快速通道連線）。
之後的版本可能會變。

1. **key 可以有到期時間。** 到期後明文入口回 401 `key_expired`，加密入口回 `unauthorized`。到期時間在管理頁建 key 或編輯 key 時設。
2. **`GET <API 連結>/v1/me` 不花 token 額度，可以拿來做健康檢查。** 一次看出：key 還有沒有效、什麼時候到期、是不是「必須加密」、還剩多少用量。

   ```
   curl -H "Authorization: Bearer <API_KEY>" https://api.example.test/<secret-path>/v1/me
   ```

   **會看到**（節錄；`expires_at` 是到期時間，`null`＝不會過期）：

   ```json
   {
     "object": "key",
     "key": {"id": "key_0123456789abcdef", "name": "alice", "display": "sk-llop-...xxxx",
             "expires_at": null, "encryption": "optional"},
     "models": ["example-model"],
     "quota": { "…": "剩餘量、冷卻到什麼時候" }
   }
   ```

   | `/v1/me` 回 | 意思 |
   |---|---|
   | 200 | key 有效；`key.encryption` 是 `optional`（可走明文） |
   | 401 `key_expired`／`key_revoked`／`invalid_api_key` | key 過期／被撤銷／不對 |
   | 403 `key_disabled` | key 被暫停 |
   | 403 `encryption_required` | key 有效，而且是「必須加密」的（它不能走明文，所以明文的 `/v1/me` 不給看） |
   | 404，而且不是 JSON | API 連結換了（`link_changed`） |

   用 SDK 的話是 `client.me()`。
3. **明文入口和加密入口是兩條獨立的路。** 明文一切正常時，加密入口可能是空的（沒有 worker 在線，或 worker 0 個模型）。
   不要用「明文會通」推論「加密也會通」。
4. **一次失敗的 `llmop client add` 會留下一個「未完成」的設定檔。** 連結和 key 已存好，只差釘選指紋；用 `llmop client pin` 接著做。
5. **`llmop client forget` 會連簽章私鑰一起刪。** 之後要重新 `prepare`，並請管理員換綁公鑰。
6. **快速通道的網址每次啟動都不同。** key、指紋、簽章金鑰都不受影響，只有 API 連結要換。
7. **明文直連的長回答約 100 秒被切斷（524）；加密用輪詢，不受影響。**
8. **思考型模型在 `max_tokens` 太小時回空白。** 建議至少 4096。

---

## 10. 安全小提醒

- **API 連結、API key、註冊碼都是祕密。** 不要貼到群組聊天、論壇、issue、截圖、錄影、或任何公開的地方。
- **已經貼出去了，就當作外洩，不要賭「應該沒人看到」：**
  - key → 請管理員撤銷（`llmop revoke-key <ID>`），重建一把。
  - API 連結 → 請管理員換一條（`llmop tunnel rotate-api`）。key 不用換，大家改連結就好。
  - 註冊碼 → 還沒用掉的話，請管理員在管理頁撤銷那台「等待註冊」的 worker（或等它 1 小時自己過期）。已經用掉的註冊碼沒有用處了。
- **指紋和簽章公鑰不是祕密**，但指紋要走**另一個管道**給，才有核對的意義。
- **簽章私鑰（`signing_key.json`）和 worker 的金鑰檔（`keys.json`）永遠不離開那台電腦。** 不要複製、上傳、同步到雲端。
- **用戶端：不要把 key 寫進程式碼，更不要 commit。** 用 `llmop client add`／`add-plain` 存成設定檔（程式裡只寫設定檔名稱），或放在環境變數。
- **快速通道（quick tunnel）不適合長期用**：網址會變、沒有可用性保證。長期使用請設具名通道。
- **管理員：不要把模型軟體（LM Studio、Ollama）或管理頁直接開到網路上。** 只用 `llmop` 自己的通道對外。對外前跑一次 `llmop audit exposure`。
- **給每個人、每台裝置各一把 key。** 出事時只要撤銷那一把。
