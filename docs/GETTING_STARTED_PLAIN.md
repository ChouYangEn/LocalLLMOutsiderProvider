# 先看這份：用人話把 llmop 接起來

這份寫給**不是工程師、只想把東西接起來的人**。先看懂「誰是誰、哪串字是什麼」，再照清單做。
以 **0.4.0a4**（預發布版）為準（解密端改名、同機內建、管理頁一鍵設定）。0.4.0a3 以前的畫面不一樣，先看[第 0 節](#0-先確認版本舊版畫面跟這份對不上時看這裡)。

- 想要每一步都有畫面說明的完整版：[TUTORIAL.md](TUTORIAL.md)。
- 每個指令的全部選項：[CLI.md](CLI.md)。寫程式用：[SDK.md](SDK.md)。
- 已經看懂名詞，要一份「管理者從零到上線＋日常維運」的清單，或要寫程式／專案接 llmop（逾時、錯誤分類、備援怎麼設計）：
  [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md)。
- 第一輪真機整合照時間順序的紀錄（症狀 → 原因 → 怎麼解）與最後走通的設定：[FIELD_REPORT_2026-12.md](FIELD_REPORT_2026-12.md)。

本文的網址、key、指紋**全是假的**：`<API_LINK>` 代表 `https://api.example.test/<secret-path>`，
`<API_KEY>` 代表 `sk-llop-EXAMPLE…`，`<FINGERPRINT>` 代表 22 個字元的指紋，`<SIG_PUBLIC_KEY>` 代表 43 個字元的簽章公鑰。
照做時換成你自己拿到的。

> **照著做卡住了？先看這三個（真機實測最常卡的地方）：**
>
> 1. **畫面跟文件對不上、找不到「解密端」卡** → 你可能是舊版，看[第 0 節](#0-先確認版本舊版畫面跟這份對不上時看這裡)先更新。
> 2. **回答一片空白、或明文約 100 秒被切斷** → 會先思考的模型，`max_tokens` 要給 8192 以上，看[第 12 節](#12-會先思考的模型thinkingreasoning)。
> 3. **加密 `models()` 會通、`chat()` 卻回 `bad_signature`** → 管理頁那把 key 綁的簽章公鑰不是你現在這一把，看 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)。

目錄：
[0 先確認版本](#0-先確認版本舊版畫面跟這份對不上時看這裡) ·
[1 角色](#1-一張圖看懂角色) ·
[2 名詞](#2-名詞對照表哪一串字是什麼) ·
[3 明文或加密](#3-明文還是加密怎麼選) ·
[4 管理員](#4-管理員篇從零到有人能連) ·
[5 解密端](#5-解密端篇加密-key-要靠它) ·
[6 用戶端](#6-用戶端篇拿到-key-的人) ·
[7 清單](#7-逐步清單照著打勾) ·
[8 錯誤對照](#8-常見錯誤對照表) ·
[9 已知行為](#9-已知行為2026-12-實測版本-040a3) ·
[10 安全](#10-安全小提醒) ·
[11 一台電腦自己測](#11-一台電腦同時當閘道解密端用戶端照這個順序測) ·
[12 思考型模型](#12-會先思考的模型thinkingreasoning)

---

## 0. 先確認版本：舊版畫面跟這份對不上時看這裡

這份照 **0.4.0a4** 寫。**0.4.0a3 以前的管理頁長得不一樣**，照這份找按鈕會找不到（真機實測就卡在這裡）。先確認版本。

### 0.1 怎麼看自己的版本

| 在哪裡看 | 怎麼看 | 0.4.0a4 會看到 |
|---|---|---|
| 指令 | `llmop --version`（免安裝版打在 `Command-Prompt.bat` 開的視窗；Python 版打在啟用了虛擬環境的終端機） | `llmop 0.4.0a4` |
| 管理頁（登入後） | 左邊選單最下面、狀態燈下方的那一行小字 | `llmop 0.4.0a4` |
| 管理頁登入畫面 | 「登入」按鈕下面那行說明的最後面 | `…不會經由通道對外。 llmop 0.4.0a4` |
| 啟動視窗 | `llmop serve`（`Start.bat`）框框的第一行 | `llmop 0.4.0a4 - Local LLM Outsider Provider` |

看到 `0.4.0a3`、`0.4.0a2`、`0.3…` 之類的，就是舊版：先照 [0.3](#03-舊版先更新) 更新，再照這份做。

### 0.2 舊版和 0.4.0a4 的畫面對照

| 你在找 | 0.4.0a3 以前（舊版） | 0.4.0a4 起（這份文件寫的） |
|---|---|---|
| 「連線」頁有哪些卡片 | 公開通道、本機 API、LLM 後端、**佇列與加密** | 公開通道、本機 API、**解密端**、LLM 後端、佇列、設定檔 |
| 加密（解密端）的狀態在哪 | 「佇列與加密」卡裡的「上線的 worker N 台」；卡片底下兩個連結「調整佇列 →」「管理 worker →」 | 標題叫「**解密端**」的卡片。右上角依序是狀態徽章（「內建的沒開」「上線」「上線但 0 個模型」「連線中…」「沒有啟動」）、「關閉／開啟」字樣、開關（開關名稱「內建的解密端」） |
| 同一台電腦怎麼開加密 | `config.yaml` 的 `roles` 改成 `[gateway, worker]`、執行 `llmop worker init`、重開 `llmop serve`；或另外開一個 `llmop worker run`（免安裝版 `Start-Worker.bat`）。兩種都讀解密端**自己的** `config.json`，預設後端是 **Ollama**（見 [5.8](#58-舊版040a3-以前上線的-worker-1-台但加密列不出模型)） | 打開「解密端」卡的開關就好。**不用另開程式、不用註冊碼**，後端沿用 `config.yaml` |
| 解密端指紋 | `llmop worker show-key` 的 `key_id`；或「設定 › Workers」表格的「指紋」欄 | 「解密端」卡的「指紋（給用戶端）」，旁邊有複製鈕 |
| 解密端公布了幾個模型 | 「設定 › Workers」表格的「模型」欄；worker 的紀錄 `已連上閘道：…，N 個模型`。**0 個時不會警告** | 「解密端」卡的「公布的模型」。0 個時紅字「0 個（加密請求會失敗）」，頁面最上面也有紅字，必要時有「改成沿用閘道的後端」按鈕 |
| 別台電腦的解密端（註冊碼） | 「設定 › Workers」→「新增 worker」 | 「設定 › 解密端」→「新增別台電腦的解密端」（「解密端」卡底下也有「別台電腦的解密端（註冊碼）→」） |
| 「公開通道」卡上的網址 | 「公開 API 位址（OpenAI 相容）」與「端對端加密位址（E2E）」兩格，各有複製鈕 | 「API 連結（交給用戶端；OpenAI 相容的 Base URL）」一格＋複製鈕；加密位址收在「加密入口（llmop client 會自己接，通常不用複製）」裡面 |
| 網址換了的提醒 | 沒有 | 按過複製之後網址一換，頁面最上面紅字「對外網址換了，之前給出去的已經失效」 |
| 改了設定要不要重開 | 解密端的 `config.json` 改了要重開讀它的程式 | 存檔就自動重新載入（[5.7](#57-設定去哪裡改改完要不要重開)） |

### 0.3 舊版：先更新

**先關掉**正在跑的 `llmop serve` 視窗（`Start.bat`），以及另外開的 `llmop worker run`（`Start-Worker.bat`）視窗。然後照你當初的安裝方式做一種：

**免安裝版（zip）**：

1. 到 <https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/tag/v0.4.0a4> 下載 `llmop-0.4.0a4-windows-x64-portable.zip`，
   「解壓縮全部」到一個**新的資料夾**（不要蓋掉舊的）。
2. 把**舊**資料夾裡的 `config.yaml` 和**整個** `data` 資料夾，複製到新資料夾裡同一層（看得到 `Start.bat` 的那一層）。
   `data\llmop_home` 裡有解密端與用戶端的私鑰：複製過去，**指紋、簽章金鑰都不會變**，用戶端什麼都不用改。
3. 在新資料夾雙擊 `Command-Prompt.bat`，打 `llmop --version`，看到 `llmop 0.4.0a4`。
4. 雙擊新資料夾的 `Start.bat`。
5. 新版確定能用之後再刪舊資料夾（裡面有私鑰，不要留著一份沒人管的副本）。

**Python 版（用 `pip install` 裝 wheel 的）**：打開 PowerShell，一次一行（資料夾換成你當初建的）：

```powershell
cd $HOME\llmop-server
```

```powershell
.\.venv\Scripts\Activate.ps1
```

```powershell
python -m pip install --upgrade "localllm-outsider-provider[server,secure] @ https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/download/v0.4.0a4/localllm_outsider_provider-0.4.0a4-py3-none-any.whl"
```

```powershell
llmop --version
```

**git 版（`git clone` 之後 `pip install -e` 的）**：在 clone 下來的資料夾裡、啟用當初那個虛擬環境之後，一次一行：

```powershell
git switch master-init
```

```powershell
git pull
```

```powershell
python -m pip install -e ".[server,secure]"
```

```powershell
llmop --version
```

（`git pull` 之後再裝一次，是為了把新版需要的套件補齊。）

**三種都一樣：最後重開 `llmop serve`**（雙擊 `Start.bat`，或 `llmop serve --open`）。舊視窗沒關、或沒重開，跑的還是舊版的程式。

**更新之後：**

- 舊安裝的 `config.yaml` 是 `roles: [gateway]`：打開「連線 → 解密端」卡的開關（[5.2](#52-最常見同一台電腦什麼都不用做)）。
- 解密端的 `config.json` 還是當年 `llmop worker init` 寫的 Ollama 預設、沒改過：新版會自動改用 `config.yaml` 的後端，
  啟動視窗會印一行 `… its config.json still has the old default (Ollama on 11434); following config.yaml's backend instead (…)`。不用動手。
- 以前在同一台電腦另外開 `llmop worker run` 的：**建議**改用內建的（打開卡片開關），不要再另外開那個視窗，同一台電腦只留一個解密端，比較不會搞混。
  內建的用同一份金鑰檔，所以指紋不變。
- 要退回舊版時：舊版看不懂 `roles` 裡的 `decryptor` 和 `config.json` 的 `"backends": "gateway"`，要先改回 `worker` 與後端陣列（見 `CHANGELOG.md`）。

## 1. 一張圖看懂角色

一共四個角色。前三個都是 `llmop` 這個程式的不同用法，第四個是你本來就有的模型軟體。

```
   用戶端的電腦                 網路                      管理員的電腦（有顯示卡、跑模型的那台）
 ┌──────────────┐       ┌────────────────┐       ┌───────────────────────────────────────────────┐
 │  用戶端       │       │  Cloudflare     │       │  閘道 gateway      解密端            模型後端   │
 │  client      │ ────► │  通道 tunnel    │ ────► │  （llmop serve）   （內建在 serve 裡）LM Studio │
 │  拿著 key 的人│ ◄──── │  （只是路過）   │ ◄──── │  收件、驗 key、 ──►  解開加密內容 ──►  或 Ollama │
 └──────────────┘       └────────────────┘       │  算用量、排隊                                  │
                                                  └───────────────────────────────────────────────┘
```

| 角色 | 是什麼 | 誰在操作 |
|---|---|---|
| **管理員（閘道 gateway）** | `llmop serve` 這個程式。對外的大門：檢查 key、算用量、排隊。管理頁也在這裡 | 有模型的那個人 |
| **解密端（decryptor，以前叫 worker）** | 握有解密鑰匙的那一部分：把加密的請求解開交給模型、把回答加密送回。同一台電腦時**就內建在 `llmop serve` 裡**，不是另一個程式。只有「加密」才用得到 | 同一個人（通常同一台電腦） |
| **用戶端（client）** | 拿著 key 來用模型的人，或他的程式 | 朋友、你自己的另一台電腦、你的 AI 工具 |
| **模型後端（backend）** | 真正跑模型的軟體：LM Studio、Ollama… | 有模型的那個人 |

### 為什麼叫「解密端」

把它想成一家店：

- **閘道是櫃台**：收件、看會員卡（API key）、記帳、叫號。
- **模型後端是後面的師傅**：真正動手做事。
- **解密端是櫃台後面那位「拆信的人」**：手上有保險箱的鑰匙。

**明文**時，櫃台直接把單子交給師傅，不需要拆信的人。

**加密**時，客人把單子**鎖在盒子裡**才交出來。鑰匙只有解密端有。
櫃台和路上的快遞（Cloudflare）只看得到盒子外面寫的「誰寄的、要哪個模型、多大」，打不開盒子。
所以加密一定要有解密端：沒有它，就沒有人打得開盒子。

同一台電腦時，拆信的人就坐在櫃台後面（內建在 `llmop serve` 裡），**不用另外請人、不用另外開程式**。
只有師傅在另一棟樓（模型在另一台電腦），拆信的人才要跟著搬過去，並用「註冊碼」向櫃台報到一次。

> 解密端和閘道在同一台電腦時，那台電腦的主人當然還是看得到內容（模型一定要看到原文才能回答）。
> 加密擋的是**中間的網路和 Cloudflare**。

---

## 2. 名詞對照表：哪一串字是什麼

這次實測最多人搞混的就是這裡。**五樣東西長得都像亂碼，但完全不是同一種。**

| 名詞 | 一句人話 | 長相 | 誰產生 → 交給誰 | 是祕密嗎 |
|---|---|---|---|---|
| **API 連結**（Base URL） | 大門的地址。中間那段「秘密路徑」等於密碼的一部分 | `https://api.example.test/<secret-path>` | 管理員 → 用戶端 | **是** |
| **API key** | 會員卡。證明「我是誰」，用量算在它頭上 | `sk-llop-` 開頭的一長串 | 管理員 → 用戶端 | **是**（只顯示一次） |
| **註冊碼**（registration token） | 讓**一台新的解密端** 第一次向閘道報到用的一次性通行證 | `llmop_reg_` 開頭的一長串 | 管理員 → 跑解密端的那台電腦 | **是**（用一次就失效，1 小時過期） |
| **解密端指紋**（fingerprint，`key_id`） | 解密端的身分證號碼。用戶端用它確認「我連到的是真的那台」 | **22 個字元**，沒有固定開頭 | 解密端那台電腦 → 用戶端（用別的管道給） | 不是祕密，但**不能被掉包** |
| **簽章公鑰**（signing public key） | 用戶端自己做的印章的「印鑑證明」。管理員把它綁在 key 上，之後只有蓋對印章的請求才算數 | **43 個字元**，沒有固定開頭 | **用戶端** → 管理員 | 不是祕密（對應的私鑰才是） |

### 三樣最容易搞混的：註冊碼 ≠ 指紋 ≠ 簽章公鑰

| | 註冊碼 | 解密端指紋 | 簽章公鑰 |
|---|---|---|---|
| 怎麼認 | `llmop_reg_` 開頭 | 22 個字元 | 43 個字元 |
| 誰做出來的 | 管理頁（設定 → 解密端 → 新增別台電腦的解密端） | 解密端那台電腦（`llmop decryptor init`） | 用戶端那台電腦（`llmop client prepare`） |
| 用在哪 | `llmop decryptor run --reg-token …` | `llmop client add --fingerprint …` | 管理頁建 key 時貼進「使用者的簽章公鑰」 |
| 用幾次 | 一次 | 一直用，直到解密端換金鑰 | 一直用，直到用戶端換金鑰 |
| 用戶端需要嗎 | **不需要，永遠不會拿到** | 需要 | 自己產生的 |

記三句話就好：

1. **註冊碼只給解密端那台電腦用。** 用戶端不會用到它。它不是指紋，也不是 key。
2. **指紋是解密端的，在解密端那台電腦上看**（`llmop decryptor show-key`）。
3. **簽章公鑰是用戶端的，在用戶端那台電腦上產生**（`llmop client prepare`）。

還有一個小陷阱：`llmop decryptor show-key` 也會印一行 43 個字元的 `public_key`。
那是 **解密端的加密公鑰**，不是用戶端的簽章公鑰。管理頁建 key 時要貼的是**用戶端 `prepare` 印出來的那一串**。

### 長相對照：五串字一眼分辨

| 這串字 | 長度 | 開頭 | 在哪裡看到 | 用在哪裡 |
|---|---|---|---|---|
| **API key** | 比 43 長 | `sk-llop-` | 管理頁建 key 時跳出來（只顯示一次）；`llmop create-key` | 用戶端 `add`／`add-plain` 問 key 時貼上；OpenAI 相容工具的 API key 欄 |
| **註冊碼** | 比 43 長 | `llmop_reg_` | 管理頁「設定 › 解密端」→「新增別台電腦的解密端」 | 別台電腦 `llmop decryptor run --reg-token …`。用戶端永遠用不到 |
| **解密端指紋**（`key_id`） | **22** | 沒有固定開頭 | 「連線 → 解密端」卡的「指紋（給用戶端）」；`llmop decryptor show-key` 的 `key_id` | 用戶端 `llmop client add`／`pin` 的 `--fingerprint` |
| **簽章公鑰**（`public_key`） | **43** | 沒有固定開頭 | 用戶端 `llmop client prepare` 印的 `public_key:` | 管理頁那把 key 的「使用者的簽章公鑰」欄 |
| **`sig_key_id`**（簽章公鑰的簡稱） | **22** | 沒有固定開頭 | 用戶端 `prepare` 印的 `sig_key_id:`；管理頁「API Keys」點那把 key 的名稱展開，「基本資料」底下的「簽章金鑰 ID」 | **哪裡都不用貼**，只拿來**核對**：兩邊一樣＝管理頁綁的就是用戶端現在這一把（[6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)） |

**小心：指紋和 `sig_key_id` 都是 22 個字元**，光看長度分不出來，要看是從哪裡拿到的。

**管理頁「使用者的簽章公鑰」貼錯時，會當場這樣說（不會送出）：**

| 貼了什麼 | 畫面說 |
|---|---|
| 註冊碼（`llmop_reg_…`） | 這是註冊碼（給別台電腦的解密端報到用），不是簽章公鑰。請向用戶端要 llmop client prepare 印出的 public_key。 |
| API key（`sk-llop-…`） | 這是 API key，不是簽章公鑰。請向用戶端要 llmop client prepare 印出的 public_key。 |
| 22 個字元（指紋，**或 `sig_key_id`**） | 這看起來是解密端指紋或簽章金鑰 ID（22 個字元），不是簽章公鑰（43 個字元）。請貼 llmop client prepare 印出的 public_key。 |
| 長度不對、少貼一截、前後有空白或引號 | 簽章公鑰是 43 個英數字（含 - 與 _）。請確認整串都貼上了、前後沒有空白或引號。 |
| 選了「必須加密」卻空著 | 「必須加密」要先貼上用戶端的簽章公鑰（他執行 llmop client prepare 得到的 43 個字元）。 |

用指令 `llmop create-key … --sig-key` 貼錯，會看到 `'sig_public_key' must be a base64url Ed25519 public key (32 bytes)`。

**畫面不會發現的錯**：貼的是一串格式正確、但**不是用戶端現在那一把**的公鑰（例如舊的、別台電腦的）。這種要等用戶端真的送出對話才會被拒（`bad_signature`），
處理方法見 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)。

---

## 3. 明文還是加密，怎麼選

| | 明文（直連） | 加密（端對端，e2e） |
|---|---|---|
| 對話內容誰看得到 | 用戶端、**Cloudflare、閘道**、模型那台 | 用戶端、模型那台（解密端）。Cloudflare 和閘道只看得到「誰、哪個模型、多大、幾個 token」 |
| 用戶端要裝東西嗎 | 不用。任何 OpenAI 相容工具都能接 | 要裝 `llmop` 的 SDK |
| 管理員要多做什麼 | 沒有 | 要有一台**上線、而且看得到模型**的解密端 |
| 用戶端要拿到 | API 連結 ＋ key | API 連結 ＋「必須加密」的 key ＋解密端指紋 |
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
回答上限（`max_tokens`）給太小，token 在思考階段就用光，你會拿到**一片空白**。建議給 `8192` 以上（SDK 預設 4096，常常不夠）。
思考也讓回答變慢，明文更容易撞到 100 秒；這類模型建議走加密。細節見[第 12 節](#12-會先思考的模型thinkingreasoning)。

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
llmop 0.4.0a4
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
     decryptor  : built in (encrypted keys work on this computer; it uses the same
                  LLM backend as config.yaml; no extra program, no registration token)
     fingerprint: <FINGERPRINT>   (give it to users of encrypted keys, also on the admin page)
```

`decryptor`／`fingerprint` 兩行是**加密用的解密端**，已經順便設好了（見[第 5 節](#5-解密端篇加密-key-要靠它)）。只要明文的話加 `--no-decryptor`。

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
  llmop 0.4.0a4 - Local LLM Outsider Provider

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

**指令**：管理頁左邊「連線」→ 打開**通道**開關，等「API 連結」出現，按旁邊的**複製**。或在第二個視窗打：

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

> **快速通道（quick tunnel）的網址每次啟動都會變。** 重開 `llmop serve`、重開機、關掉再打開通道開關，
> 連 cloudflared 斷掉被**自動重啟**（「公開通道」卡的「自動重啟次數」會多 1）都算，都會換一個新的主機名稱
> （`https://<隨機>.trycloudflare.com`）；後面那段**秘密路徑不會變**（除非你按「立即輪替…」或開了自動輪替）。
>
> **新網址在哪看**：管理頁「連線」→「公開通道」卡。0.4.0a4 是「API 連結（交給用戶端；OpenAI 相容的 Base URL）」那一格，旁邊有複製鈕
> （加密位址收在下面「加密入口」裡，用戶端通常不用）；舊版是「公開 API 位址（OpenAI 相容）」與「端對端加密位址（E2E）」兩格。
> 0.4.0a4 起，你按過「複製」之後網址一變，管理頁最上面就會紅字提醒「對外網址換了，之前給出去的已經失效」（舊版沒有這個提醒）。換了之後：
>
> 1. 管理頁「連線」再按一次**複製**（或 `llmop tunnel show-api`），把新連結私下給每一位用戶端。**key、指紋、簽章公鑰都不用換。**
> 2. 用戶端照 [6.4](#64-連結換了set-link) 的表把**每一個**用到舊連結的地方改掉（SDK 設定檔、`.env`、正在跑的程式）。
> 3. 同一台電腦的解密端**不受影響**；放在**別台電腦**的解密端要改它的 `gateway_url`（見 [5.4](#54-模型在另一台電腦才需要註冊碼)）。
>
> 快速通道只適合試用。要長期用、網址固定，請用自己的網域設 Cloudflare 具名通道（`config.yaml` 的 `tunnel.mode: named`）：
> 管理頁「設定 › 服務與佇列 › 通道」模式選「固定網域」，填公開網址；通道 token 放在 `config.yaml` 的 `tunnel.token`
> （建議寫 `env:CLOUDFLARE_TUNNEL_TOKEN`，從環境變數讀）。這樣重開、重連都不會換網址，用戶端就不用一直改。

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
| ① 這台伺服器裝了加密套件（免安裝版已內含；Python 版安裝時要有 `[server,secure]`） | 管理頁「連線 → 解密端」卡顯示「這台伺服器沒有啟用加密模式」 |
| ② 有一台解密端**上線、而且看得到模型**（同一台電腦：`llmop init` 已經開好；[第 5 節](#5-解密端篇加密-key-要靠它)） | key 建得出來，但用戶端 `llmop client add` 會失敗（`fingerprint_mismatch`）。管理頁建 key 時選「必須加密」會先警告「目前沒有解密端上線」 |
| ③ 用戶端**先**把他的簽章公鑰交給你（[6.2](#62-加密prepare--交公鑰--add)） | 建立視窗選了「必須加密」卻沒貼公鑰 → 被拒絕：`A key with encryption 'required' needs the user's 'sig_public_key'.` |

**為什麼一定要先拿到公鑰**：「必須加密」的 key 規定「每一筆請求都要有這位用戶端的印章」。
你不先告訴閘道印章長什麼樣（公鑰），閘道就沒辦法驗。所以順序固定是：**用戶端先 `prepare` → 你再建 key**。

**指令**：管理頁「API Keys」→「建立 API Key」→「端對端加密」選**必須加密** →
在「使用者的簽章公鑰」貼上用戶端給你的 43 個字元 →「建立金鑰」。貼錯（例如貼成註冊碼或指紋）畫面會當場說貼成了什麼。
建好之後，視窗會列出要交給用戶端的 **API 連結＋指紋**和他要執行的指令。或：

```
llmop create-key alice --encryption required --sig-key <用戶端的簽章公鑰>
```

**出錯怎麼辦**：

- `'sig_public_key' must be a base64url Ed25519 public key (32 bytes)` → 貼錯東西了。
  最常見是貼成**註冊碼**（`llmop_reg_…`）或**指紋**（22 個字元）。要貼的是用戶端 `llmop client prepare` 印出的 `public_key`（43 個字元）。
- 用戶端之後換了簽章金鑰（例如他執行過 `forget`），或用戶端送對話時回 `bad_signature`：在「API Keys」頁點那把 key 的名稱展開 →
  「加密」那一區的「使用者的簽章公鑰」換成他**現在** `llmop client prepare` 印出的那一串 →「儲存變更」。完整步驟見 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)。

然後交給用戶端三樣東西：**API 連結 ＋ 這把 key ＋解密端指紋**。
指紋請用**另一個管道**給（當面、電話、另一個通訊軟體），不要跟連結和 key 放在同一則訊息。

### 4.9 對外之前檢查一次

```
llmop audit exposure
```

最後一行是 `OK - nothing exposed that should not be.` 才把連結給別人。有 `[FAIL]` 先照那一行修。

---

## 5. 解密端篇：加密 key 要靠它

（解密端以前叫「worker」。舊指令 `llmop worker …` 還能用，會多印一行「已改名」。）

### 5.1 什麼時候需要解密端

| 情況 | 要做什麼 | 需要註冊碼嗎 |
|---|---|---|
| 只發明文的 key | 什麼都不用做，整節跳過 | — |
| 要發「必須加密」的 key，模型和 `llmop serve` 在**同一台電腦**（最常見） | **通常什麼都不用做**：`llmop init` 已經把內建的解密端開好（[5.2](#52-最常見同一台電腦什麼都不用做)） | **不需要** |
| 要發「必須加密」的 key，模型在**另一台電腦** | 在那台電腦跑解密端（[5.4](#54-模型在另一台電腦才需要註冊碼)） | **需要** |

**為什麼不是「流量進來就直接解開」？** 其實就是這樣：加密的請求進到 `llmop serve`，它看到是加密的，就交給解密端解開。
同一台電腦時，解密端就**在 `llmop serve` 裡面**，不是另一個程式。只有在「模型在另一台電腦」，或「對外的那台機器你不夠信任、不想把鑰匙放在那裡」
的時候，解密端才需要放到別台電腦。

### 5.2 最常見：同一台電腦，什麼都不用做

**新安裝**：`llmop init` 做完，最後幾行會是：

```
     decryptor  : built in (encrypted keys work on this computer; it uses the same
                  LLM backend as config.yaml; no extra program, no registration token)
     fingerprint: <FINGERPRINT>   (give it to users of encrypted keys, also on the admin page)
```

啟動 `llmop serve` 時，框框裡會有一行：

```
  Decryptor  : built in (follows config.yaml); encrypted keys work, no extra program or registration token needed
```

- 解密端**沿用 `config.yaml` 的模型後端**（你在 `llmop init` 或管理頁選的 LM Studio／Ollama），不用另外設定。
- 管理頁「連線」有一張「**解密端**」卡：在線嗎、公布了哪些模型、**指紋（可以直接複製）**、設定檔在哪。
- 在管理頁改了模型後端，解密端會**自動跟著重新載入**，不用重開 `llmop serve`。

**舊安裝**（0.4.0a3 以前建的，`config.yaml` 是 `roles: [gateway]`）：

1. 打開管理頁「連線」→「解密端」卡，打開右上角的開關。它會建好鑰匙、改好 `config.yaml`（`roles` 加上 `decryptor`），幾秒內上線。
2. 卡片出現指紋、「公布的模型」不是 0，就好了。

> 不想用管理頁也可以：`config.yaml` 的 `roles` 改成 `[gateway, decryptor]`（舊寫法 `worker` 也可以），執行一次 `llmop decryptor init`。
> `llmop serve` 會自動發現，不用重開。

**只要明文、不要加密**：`llmop init --no-decryptor`，或在「解密端」卡把開關關掉。

### 5.3 解密端公布 0 個模型（加密連不上的頭號原因）

**症狀**：管理頁最上面紅字「內建的解密端上線了，但公布 0 個模型」，啟動視窗也會印：

```
WARNING: decryptor 'this computer' is online but announces 0 models: encrypted requests will fail (fingerprint_mismatch). Check its backends.  (details and a fix: admin page > Connection)
```

用戶端 `llmop client add` 會回 `fingerprint_mismatch`。明文照常能用（明文不經過解密端）。

**怎麼辦**（照順序）：

1. **模型軟體開著、模型有載入嗎？** 解密端每 60 秒會自動再問一次，開好之後等一下就會恢復，不用重開。
2. **紅字下面有「改成沿用閘道的後端」按鈕** → 按下去。意思是解密端的設定檔指到別的地方（例如舊版預設的 Ollama），
   按了就改成跟 `config.yaml` 一樣。
3. 還是 0 → 看「LLM 後端」卡：明文那邊看得到模型嗎？看不到就是後端位址或埠號錯了，到「設定 › 後端與模型」修。

**`config.yaml` 有設 `model:` 的話**，加密路線只列那一個模型。解密端公布的名稱跟 `model:` 對不上時，
管理頁會黃字提醒「解密端沒有 config.yaml 指定的模型」：把 `model:` 改成解密端列出的名稱。

**解密端的設定檔**（通常不用碰；別台電腦的解密端才要自己設）：

| 版本 | 位置 |
|---|---|
| 免安裝版 | 解壓縮資料夾裡的 `data\llmop_home\worker\config.json` |
| Python 版（Windows） | `%USERPROFILE%\.llmop\worker\config.json` |
| Python 版（macOS／Linux） | `~/.llmop/worker/config.json` |

（資料夾名稱沿用舊的 `worker`。一般規則：`$LLMOP_HOME/worker/config.json`。管理頁「解密端」卡有完整路徑和複製鈕。）

同一台電腦時，裡面的 `"backends": "gateway"` 就是「沿用 `config.yaml` 的後端」。要它用別的模型軟體，才改成列出來：

```json
  "backends": [
    {"kind": "openai", "base_url": "http://127.0.0.1:1234"}
  ],
```

- `kind`：Ollama 寫 `ollama`；LM Studio、vLLM、llama.cpp 都寫 `openai`（它們講「OpenAI 相容」的話）。
- `base_url` 只能是這台電腦自己（`http://127.0.0.1:<埠號>` 或 `http://localhost:<埠號>`），只寫到埠號，不要加 `/v1`。
- 存檔就好：內建的解密端會自動重新載入。

### 5.4 模型在另一台電腦（才需要註冊碼）

閘道在 A 電腦、模型在 B 電腦時，B 電腦要自己跑解密端，並且用**註冊碼**向閘道報到一次。

**在 A（閘道）：**

1. 管理頁「設定」→「解密端」→「新增別台電腦的解密端」→ 取個名字。
2. 跳出「解密端註冊碼」視窗，裡面是 `llmop_reg_…`。**只顯示這一次、只能用一次、1 小時內要用掉。** 複製起來，私下交給 B。
3. 管理頁「連線」複製 API 連結，也交給 B。

**在 B（跑模型的電腦）：**

1. 一行建好鑰匙與設定（類型、埠號換成 B 的模型軟體；網址是 A 的 API 連結把 `https` 換成 `wss`、去掉結尾的 `/v1`、再接 `/worker/ws`）：

   ```
   llmop decryptor init --backend-type lmstudio --backend-url http://127.0.0.1:1234 --gateway-url wss://api.example.test/<secret-path>/worker/ws
   ```

2. 第一次啟動，帶上註冊碼：

   ```
   llmop decryptor run --reg-token llmop_reg_…
   ```

   免安裝版：`Start-Worker.bat --reg-token llmop_reg_…`（檔名沿用舊的）。

**會看到：**

```
目前的金鑰（用戶端應釘選這個指紋）：
  key_id     : <FINGERPRINT>
  public_key : <43 個字元>
  建立時間   : 2026-01-01 00:00:00 UTC
… INFO llmop.worker.link: 已向閘道註冊，worker_id=…
… INFO llmop.worker.link: 已連上閘道：worker_id=…，1 把金鑰，1 個模型
```

最後的模型數**不能是 0**；是 0 會接著印一行 WARNING 說明怎麼修（同 5.3）。

（0.4.0a4 的管理頁「設定 › 解密端」表格也有「模型」欄，可以對照。）

**之後每次啟動都不用再帶註冊碼**：`llmop decryptor run`（帶了也沒關係，它會說 `已經註冊過（state.json 存在），忽略 --reg-token。`）

**A 的 API 連結換了**（快速通道重開、輪替）：B 要再跑一次 `llmop decryptor init --gateway-url wss://<新連結>/worker/ws`，然後重開 `llmop decryptor run`。

**出錯怎麼辦：**

| 看到 | 意思 | 怎麼辦 |
|---|---|---|
| `這台解密端尚未註冊：第一次執行請加上 --reg-token…` | 第一次啟動沒帶註冊碼 | 加上 `--reg-token` |
| `解密端已停止：閘道拒絕了註冊碼（可能已使用過或已過期）。…` | 註冊碼用過了，或超過 1 小時 | 見下面「註冊碼過期」 |
| `解密端已停止：閘道拒絕了這台解密端的憑證。…` | 這台在管理頁被撤銷了 | 刪掉 B 的 `worker` 資料夾裡的 `state.json`，請管理員新增一台、拿新的註冊碼，重新註冊 |
| `與閘道的連線失敗：…`，然後 `… 秒後重新連線` 一直重複 | 連不上閘道 | `gateway_url` 打錯、API 連結換了、或閘道沒開 |
| `gateway_url 必須是 wss://…` | 寫成 `https://` 或 `ws://` | 連到別台一律 `wss://` |
| `backends 設成 "gateway"…但這裡找不到閘道的 config.yaml` | B 沒有 `config.yaml` 可以沿用 | 用上面第 1 步的 `--backend-type … --backend-url …` 設定 B 自己的後端 |

**註冊碼過期怎麼辦**：管理頁目前沒有「重新發註冊碼」的按鈕。
到「設定 → 解密端」，把那一列還在「等待註冊」的**撤銷**，再「新增」拿一組新的註冊碼。B 電腦上的鑰匙不用重做，指紋也不會變。

### 5.5 怎麼看指紋

- **管理頁**：「連線」→「解密端」卡的「指紋」，旁邊有複製鈕。別台電腦的解密端在「設定 → 解密端」的「指紋」欄。
- **指令**（在跑解密端的那台電腦）：`llmop decryptor show-key`，`key_id` 那 22 個字元就是指紋。

兩邊應該**一字不差**。把指紋交給用戶端時，用**另一個管道**（不要跟 API 連結、key 同一則訊息）。

為什麼要這麼麻煩：指紋是用戶端用來確認「幫我解密的真的是你那台」的唯一依據。
如果指紋跟連結走同一條路被人改掉，用戶端就會把內容加密給別人。

### 5.6 怎麼換解密端

| 想做的事 | 怎麼做 | 用戶端要做什麼 |
|---|---|---|
| **換一台電腦跑解密端** | 新電腦照 5.4 做一次（新的註冊碼、新的指紋）；確認新的上線後，在管理頁撤銷舊的 | 用新指紋執行 `llmop client pin --profile <名稱> --fingerprint <新指紋>` |
| **同一台換鑰匙**（定期更換，或懷疑私鑰外流） | `llmop decryptor rotate-key` → 把新指紋給用戶端 → 都換好後 `llmop decryptor prune-keys` 刪舊私鑰。內建的解密端會自動換上新鑰匙；別台電腦的要重開 `llmop decryptor run` | 同上；舊指紋可以 `llmop client unpin --profile <名稱> <舊指紋>` 拿掉 |
| **不要某台了** | 管理頁「設定 → 解密端」那一列按撤銷。立刻斷線，而且連不回來 | 沒有別的解密端時，加密請求會失敗 |

換鑰匙的完整步驟：[secure/DEPLOY.md 第 6 節](secure/DEPLOY.md#6-worker-金鑰輪替)（舊文件，名詞還是 worker）。

### 5.7 設定去哪裡改、改完要不要重開

**原則：在管理頁改，存檔就生效；CLI 只是輔助。**

| 想改什麼 | 在哪裡改 | 要重開 `llmop serve` 嗎 |
|---|---|---|
| 模型後端、模型、佇列、等級視窗、管理密碼 | 管理頁「設定」 | 不用 |
| 解密端開／關、改成沿用閘道的後端 | 管理頁「連線」→「解密端」卡 | 不用 |
| 通道開／關、輪替 API 連結 | 管理頁「連線」→「公開通道」 | 不用 |
| 通道模式（快速／固定網域） | 管理頁「設定 › 服務與佇列」 | 不用（下次開通道時生效） |
| 等級內容、後端 API key、通道 token | 直接編輯 `config.yaml`（存檔會自動重讀） | 不用 |
| 連接埠（`listeners`）、資料夾（`server.data_dir`） | 直接編輯 `config.yaml` | **要**。管理頁會紅字提醒「有設定要重新啟動 llmop 才會生效」 |
| 解密端的設定檔 | 通常不用碰（見 5.3） | 不用（內建的會自動重新載入） |

**怎麼重開**：關掉 `llmop serve` 的視窗（或按 Ctrl+C），再雙擊 `Start.bat`（Python 版：`llmop serve --open`）。
管理頁「連線」最下面的「設定檔」卡有 `config.yaml` 的完整路徑。

### 5.8 舊版（0.4.0a3 以前）：「上線的 worker 1 台」，但加密列不出模型

**看到什麼**：管理頁「連線」的「佇列與加密」卡寫「上線的 worker 1 台」，明文也一切正常；可是用戶端 `llmop client add` 回
`fingerprint_mismatch`、`client.models()` 是空的、加密入口的模型清單 0 筆。舊版**不會**紅字警告（0.4.0a4 起才有）。

**為什麼**：舊版的解密端（當時叫 worker）讀的是**它自己的另一份 `config.json`**（位置見 [5.3](#53-解密端公布-0-個模型加密連不上的頭號原因) 的表），
不看 `config.yaml`。當年 `llmop worker init` 寫進去的預設後端是 **Ollama（`http://127.0.0.1:11434`）**。
你用的是 LM Studio 的話，它跑去問 Ollama，什麼都問不到：worker **上線了，但 0 個模型**。「上線的 worker 1 台」只代表連上了，不代表有模型。

**怎麼辦**：最好的辦法是**更新到 0.4.0a4**（[0.3](#03-舊版先更新)），新版會自己沿用 `config.yaml` 的後端。暫時不能更新，才照下面手動改：

1. **看 LM Studio 的埠號**：LM Studio 的開發者（Developer）分頁、本機伺服器那裡寫的位址。**常見是 1234 或 1235，以畫面為準，不要照抄。**
   正常情況下它跟 `config.yaml` 裡 `backends` 的埠號一樣（`llmop check` 會印出來）。
2. 用記事本打開解密端的 `config.json`，把 `backends` 那一段改成（`<埠號>` 換成第 1 步看到的數字）：

   ```json
     "backends": [
       {"kind": "openai", "base_url": "http://127.0.0.1:<埠號>"}
     ],
   ```

   - LM Studio 要寫 `openai`（它講「OpenAI 相容」的話），**不是** `lmstudio`。
   - 只寫到埠號，**不要**加 `/v1`；只能是 `127.0.0.1` 或 `localhost`。
   - 其他欄位（例如 `gateway_url`）不要動；注意逗號與括號，少一個整份就讀不了。
3. **重開讀這份設定的那個程式**（舊版不會自動重新載入）：
   - 另外開的 `llmop worker run`（免安裝版 `Start-Worker.bat`）視窗 → 關掉再開。
   - `config.yaml` 的 `roles` 有 `worker`、由 `llmop serve` 一起帶起來的 → 關掉 `llmop serve` 的視窗再開。
4. **確認**：
   - 那個視窗的紀錄出現 `已連上閘道：worker_id=…，1 把金鑰，N 個模型`，**N 不是 0**（之後模型有變還會印 `模型清單已更新：…`）。
   - 管理頁「佇列與加密」卡底下的「管理 worker →」（＝「設定 › Workers」）表格裡，那一列的「模型」欄列出模型。
   - 用戶端之前 `add` 失敗的話，現在補 `llmop client pin --profile <名稱> --fingerprint <指紋>`，看到 `已釘選：<指紋>（模型：…）`。**不要 `forget`。**

## 6. 用戶端篇：拿到 key 的人

你**不需要**模型、不需要顯示卡。先分清楚管理員給你的是哪一種：

| 管理員給你 | 你走哪條路 |
|---|---|
| API 連結 ＋ key | 明文：[6.1](#61-明文add-plain) |
| 他說「要加密」，並跟你要一串「公鑰」 | 加密：[6.2](#62-加密prepare--交公鑰--add) |

只用明文、而且手上的工具本身就支援「OpenAI 相容」的話，連 `llmop` 都不用裝，直接看 [6.6](#66-不裝-llmop直接用-openai-相容工具只限明文)。

**安裝**（需要 Python 3.11 以上；詳細步驟見 [TUTORIAL 步驟 B1–B3](TUTORIAL.md#步驟-b1打開-powershell確認-python)）：

```
python -m pip install "localllm-outsider-provider[sdk] @ https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/download/v0.4.0a4/localllm_outsider_provider-0.4.0a4-py3-none-any.whl"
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
                                              
 ④ llmop client add   ◄──── 交給你 ─────   ③ API 連結 ＋ key ＋ 解密端指紋
```

#### 簽章公鑰是怎麼來的（零基礎版）

加密模式下，光有 key 還不夠。key 會經過 Cloudflare，萬一被看到，別人就能冒用。
所以多加一道：**每一筆請求都要蓋你的印章**。

- `llmop client prepare` 在**你的電腦上**做出一對鑰匙（技術名稱是 Ed25519 金鑰對）：
  - **私鑰**＝印章本體。留在你的電腦，哪裡都不去。
  - **公鑰**＝印鑑證明。可以給別人看；別人拿它只能「驗印」，沒辦法「蓋印」。
- 你把**公鑰**交給管理員，他把它綁在你的 key 上。
- 之後你的每一筆請求，SDK 都自動用私鑰蓋印。閘道和解密端用公鑰驗，印不對就拒絕。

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

再執行一次同樣的指令不會做新的，第一行會變成 `Reusing the signing key …`，印出**同一把**公鑰，**不會換掉**。
忘記抄、或想確認「我現在到底是哪一把」的時候，都可以放心再跑（程式裡的 `prepare_key("home")` 也一樣，回傳的第三個值 `created` 是 `False`）。
只有 `forget` 之後、換電腦、或 `--profile` 名字打不一樣時，才會做出新的一把。

**私鑰存在哪：**

| 檔案 | 內容 |
|---|---|
| `$LLMOP_HOME/client/<名稱>/signing_key.json` | 簽章**私鑰**。永遠不離開這台電腦 |
| `$LLMOP_HOME/client/<名稱>/config.json` | API 連結、API key、釘選的解密端（`add` 之後才有） |

`$LLMOP_HOME` 沒設定時是家目錄下的 `.llmop`（Windows：`%USERPROFILE%\.llmop`；免安裝版：資料夾裡的 `data\llmop_home`）。
資料夾和檔案都會被設成**只有你這個使用者帳號讀得到**。

**為什麼私鑰不能外流**：拿到你的 key ＋ 私鑰的人，就能冒用你的額度送加密請求。
不要把這個資料夾分享、上傳、放進雲端同步、或 commit 進程式碼庫。

#### ② ③ 等管理員

管理員建好 key 後，會交給你三樣：**API 連結、key、解密端指紋**（22 個字元）。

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
Decryptor fingerprint matches; pinned: <FINGERPRINT>
transport: e2e  status: ready  API link: https://api.example.test/…
test reply: …
```

- `Decryptor fingerprint matches; pinned` ＝ 指紋對上了，以後只加密給這一台。
- `transport: e2e` ＝ 走加密。
- `test reply:` 後面是模型回的一句話。**會先思考的模型可能沒回出字**：`--test` 只給 256 個 token 的回答上限，可能全被思考用掉，這時這一行會印「連上了，但模型這次沒回出字（思考型模型常見，不是錯誤）」。
  只要前三行都對、沒有「錯誤」，就算成功；用 [6.5](#65-在程式裡用python-sdk) 的程式再問一次確認。

**出錯怎麼辦**（很重要，請看完再動手）：

| 看到 | 意思 | 怎麼辦 |
|---|---|---|
| `no signing key for this profile yet: run llmop client prepare first …` | 沒做第 ① 步，或 `--profile` 名字跟 ① 不一樣 | 用同一個名字先 `prepare` |
| `伺服器沒有公布這個指紋的金鑰（解密端沒上線、上線了但 0 個模型，或指紋打錯）；沒有釘選` | 見[第 8 節 `fingerprint_mismatch`](#8-常見錯誤對照表) | **不要 `forget`。** 問題排除後用下面的 `pin` 補上 |
| `指紋不符，可能被調包，沒有釘選` | 伺服器給的資料跟指紋對不起來 | **停下來**，用別的管道跟管理員重新核對指紋 |
| 再跑一次 `add` 出現 `設定檔「home」已存在，但還沒完成…` | 上一次 `add` 其實已經把連結和 key 存好了，只差指紋沒對上 | **不要 `forget`。** 用下面的 `pin` |
| 印了 `Decryptor fingerprint matches; pinned` 之後，`--test` 那一步出現 `錯誤（trust）：簽章公鑰與標頭的 sig_key_id 不符` | 指紋對了、設定檔也**已經存好、釘好**；是管理頁那把 key 綁的簽章公鑰不是你現在這一把 | **不要 `forget`、不要再跑 `add`。** 照 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上) 請管理員換綁 |
| 簽章那一步失敗後又跑一次 `add`，出現 `設定檔「home」已經存在，而且可用（狀態 ready…）。如果是因為 bad_signature（簽章不符）才想重來：不要 forget…` | 設定檔早就存好、釘好了，重跑 `add` 不會有任何改變 | 照訊息做：請管理員換綁成 `llmop client prepare --profile home` 印的 `public_key`（6.7）；`prepare` 已經有金鑰時只印現有的公鑰，不會換掉 |

**`add` 在指紋那一步失敗時，連結和 key 已經存好了**（設定檔處於「還沒完成」`incomplete` 的狀態）。這時要做的是**補釘指紋**，不是重來：

```
llmop client pin --profile home --fingerprint <FINGERPRINT>
```

**會看到：**

```
已釘選：<FINGERPRINT>（模型：example-model）
```

再用 `llmop client profiles` 確認，那一行變成 `e2e` `ready`（不再是 `incomplete`）就完成了：

```
home	e2e	ready	https://api.example.test/…	釘選 1
```

`pin` 也失敗、還是 `fingerprint_mismatch`？表示解密端那邊還沒好（沒上線、0 個模型），請管理員先照 [5.3](#53-解密端公布-0-個模型加密連不上的頭號原因)
（舊版照 [5.8](#58-舊版040a3-以前上線的-worker-1-台但加密列不出模型)）修好，再跑一次 `pin`。**全程都不需要 `forget`**——`forget` 會刪掉簽章私鑰，
之前交給管理員的公鑰就作廢了。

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

**會看到**（一行一個設定檔：名稱、走明文或加密、狀態、連結、釘了幾台解密端）：

```
home	e2e	ready	https://api.example.test/…	釘選 1
tiny	plain	ready	https://api.example.test/…	釘選 0
```

狀態是 `incomplete` 表示加密的設定檔還沒釘指紋（用 `pin` 補上）。

進一步檢查：

```
llmop client self-check --profile home
```

加密的設定檔，最後一項「簽章請求」會用**這台電腦真的簽章金鑰**送一筆 1 個 token 的請求（內容只有 `ping`，花極少額度），
確認管理頁那把 key 綁的簽章公鑰就是你這一把；其他項目都不送對話。明文設定檔不送。不想送就加 `--no-send`（但這樣抓不到綁錯簽章公鑰，見 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)）。

**會看到**每一項一行，全部 `PASS` 就沒問題：

```
這一步會送出一個 1 token 的請求：最後一項「簽章請求」用這台電腦的簽章金鑰送一筆真的請求（花極少額度），確認管理頁綁的簽章公鑰對得上。不想送就加 --no-send。
PASS  檔案權限：config.json　只有本人
PASS  檔案權限：signing_key.json　只有本人
PASS  設定檔完整
PASS  API 連結連得到
PASS  API key 有效（e2e）　1 個模型
PASS  明文被拒（必須加密的 key）　encryption_required
PASS  沒有簽章的請求被拒　bad_signature
PASS  簽章請求（用這台電腦的簽章金鑰送 1 token）　閘道與解密端都接受了這台電腦的簽章
```

最後一項後面多了「（模型沒回字，只給 1 個 token 時常見，不是錯誤）」也是通過：會先思考的模型 1 個 token 來不及回字，但簽章已經驗過了。

`FAIL  檔案權限…` → 加 `--fix` 再跑一次。
`FAIL  簽章請求…　這把 key 在管理頁綁的簽章公鑰，跟這台電腦的簽章金鑰不同（或還沒綁）…` → 照 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上) 請管理員換綁。
`FAIL  簽章請求…　quota: quota_exceeded（額度用完，簽章沒測到）` 這類 → 簽章**沒測到**，原因寫在冒號前後（額度、key 過期、太頻繁、連不上、沒有解密端在線…），
修好再跑一次。其他 `FAIL` 對照[第 8 節](#8-常見錯誤對照表)。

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

**用戶端要改的地方一覽**（漏改一個，那個地方就會一直 `link_changed` 或連不上）：

| 你用的方式 | 改哪裡 | 怎麼改 |
|---|---|---|
| SDK 設定檔（`llmop client add`／`add-plain` 建的） | **每一個**設定檔都要換：`llmop client profiles` 列出全部，明文、加密的各換一次 | `llmop client set-link --profile <名稱> <API_LINK>`（帶不帶結尾 `/v1` 都收） |
| `.env` 或環境變數裡的 OpenAI 相容 Base URL | 那一行（例如 `OPENAI_BASE_URL=…`，名稱看你的程式） | 改成 `<API_LINK>/v1`（新連結**加上** `/v1`） |
| 已經在跑的程式（常駐的服務、bot、排程、Jupyter 的 kernel） | 那個程式本身 | **重開**。`.env` 只在程式啟動時讀一次；已經建好的 `Client` 物件也不會自己重讀設定檔，要重開程式或重新 `Client.from_profile(...)` |
| 用戶端代理（舊的 `llmop client proxy`） | 它的 `config.json` 的 `gateway_url` | 改成新連結，重開代理 |

管理員那邊只要用**具名通道**（固定網域，見 [4.6](#46-開通道讓外面連得到)），網址就不會再變，用戶端也不用一直改。

### 6.5 在程式裡用（Python SDK）

**問一句話、列出模型：**

```python
from llmop.sdk import Client, SdkError

try:
    with Client.from_profile("home") as client:
        # 列出這個設定檔用得到的模型
        for m in client.models():
            print("模型：", m.id)

        # 問一句。會先思考的模型 max_tokens 建議 8192 以上（預設 4096 常不夠，見第 12 節）。
        reply = client.chat(
            {"messages": [{"role": "user", "content": "用一句話介紹你自己"}]},
            max_tokens=8192,
        )
        print(reply["choices"][0]["message"]["content"])
except SdkError as e:
    print(f"錯誤（{e.kind_hint}）{e.code}：{e.message}")
```

**會看到**：先印出模型名稱，等一下印出回答。

- `client.models()`：加密的設定檔**只列你釘選的那台解密端** 提供的模型；一個都沒有＝解密端沒上線或沒有模型。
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
    model="any", max_tokens=8192,
    messages=[{"role": "user", "content": "你好"}],
)
print(reply.choices[0].message.content)
```

注意：

- 「必須加密」的 key 走這條路會被拒絕（403 `encryption_required`，訊息 `This API key only works through the encrypted relay (/e2e/v1).`）。
- 回答超過約 100 秒會被 Cloudflare 切斷（524）。會先思考的模型特別容易撞到，見[第 12 節](#12-會先思考的模型thinkingreasoning)。
- 內容 Cloudflare 和閘道都看得到。
- 連結換了：改 `.env` 之後要**重開程式**（見 [6.4](#64-連結換了set-link)）。

### 6.7 加密送出去回 `bad_signature`（簽章公鑰對不上）

**看到什麼**（這次真機實測碰到的）：加密設定檔 `client.models()` 正常列出模型，
但一送對話（`client.chat(...)`，或 `llmop client add --test` 的測試那一步）就失敗：

```
錯誤（trust）：簽章公鑰與標頭的 sig_key_id 不符
```

自己寫程式時印出來是 `錯誤（trust）bad_signature：簽章公鑰與標頭的 sig_key_id 不符`。

`llmop client self-check` 會在最後一項「簽章請求」直接指出來（它用你真的簽章金鑰送一筆 1 token 的請求，見 [6.3](#63-檢查設定)），
並印出這台電腦**目前**的 `sig_key_id` 讓你跟管理頁對照：

```
FAIL  簽章請求（用這台電腦的簽章金鑰送 1 token）　這把 key 在管理頁綁的簽章公鑰，跟這台電腦的簽章金鑰不同（或還沒綁）。請管理員在「API Keys」頁→這把 key→「使用者的簽章公鑰」換成 llmop client prepare --profile home 印出的 public_key。這台電腦目前的 sig_key_id：<22 個字元>（管理頁這把 key 的「簽章金鑰 ID」綁對了就會跟它一樣）
```

**意思**：管理頁上**這把 key 綁的簽章公鑰**，跟你這台電腦**現在**的簽章金鑰不是同一組。閘道拿 key 上綁的公鑰算出一個 `sig_key_id`，
跟你請求裡帶的 `sig_key_id` 比，對不上就拒絕。（列模型不檢查簽章，所以 `models()` 會通；`self-check --no-send` 只做唯讀檢查，也抓不到。）

**常見原因：**

| 原因 | 怎麼發生的 |
|---|---|
| 你 `forget` 過再重新 `prepare` | `forget` 會連簽章私鑰一起刪，再 `prepare` 就是一把全新的，舊公鑰作廢 |
| 管理員建 key 時貼了**舊的**公鑰 | 例如你之前試過一次、後來又重做；或貼到別台電腦、別的設定檔的公鑰 |
| `--profile` 名字跟 `prepare` 時不一樣 | 每個設定檔各有一把簽章金鑰 |
| 換了電腦、重灌 | 私鑰跟著電腦走 |

同一個錯誤碼還有兩種說法：`這把 API 金鑰還沒有登記簽章公鑰`（key 根本沒綁公鑰，例如它是「可選」的 key 而且沒貼）、
`簽章驗證失敗`（印章本身不對，少見）。處理方法一樣。

**怎麼辦（擇一）：**

**(a) 把管理頁那把 key 換綁成你現在的公鑰**（建議；key 不用換）

1. **用戶端**：印出**目前**的公鑰。這個指令是安全的，已經有金鑰時只會印出現有的那一把（第一行是 `Reusing the signing key …`），**不會換掉**：

   ```
   llmop client prepare --profile <名稱>
   ```

   ```
   Reusing the signing key of profile '<名稱>' (the private key never leaves this computer).
   public_key: <SIG_PUBLIC_KEY>
   sig_key_id: <22 個字元>
   ```

   程式裡是 `public_key, sig_key_id, created = prepare_key("<名稱>")`（`created` 是 `False`＝沿用原本的）。
   把 `public_key`（43 個字元）交給管理員；`sig_key_id` 自己記著，等一下核對用。
2. **管理員**：管理頁「API Keys」→ 點那把 key 的**名稱**展開 →「加密」那一區的「**使用者的簽章公鑰**」→ 整串換成用戶端給的新公鑰 →「**儲存變更**」。
   （指令也可以：`llmop set-key <金鑰 ID> --sig-key <SIG_PUBLIC_KEY>`。）
3. **核對**：存好之後，同一個展開畫面「基本資料」底下的「簽章金鑰 ID」，要跟用戶端 `prepare` 印的 `sig_key_id` **一字不差**。
4. **用戶端**：直接再送一次 `client.chat(...)`。設定檔、指紋、連結都不用動，**不用再跑 `add`**。

**(b) 另外建一把新的「必須加密」key**：管理員照 [4.8](#48-建一把必須加密的-key) 用用戶端**現在** `prepare` 印的公鑰建新 key；
用戶端用**新的設定檔名稱**（例如 `home2`）`llmop client add …`，或請管理員撤銷舊的那把。

**不要做的事**：不要為了這個 `forget`——那會再換一次簽章金鑰，問題變得更亂。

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

- [ ] 管理頁「連線 → 解密端」卡是「上線」、公布的模型**不是 0**（新安裝 `llmop init` 已開好；舊安裝打開開關，5.2）
- [ ] 卡片上沒有紅字；有的話照紅字下面的按鈕修（5.3）
- [ ] 從卡片複製指紋（5.5）
- [ ] **先**收到對方的簽章公鑰（43 個字元）
- [ ] 建 key 時選「必須加密」並貼上那把公鑰（4.8）
- [ ] 建好後點那把 key 展開，「簽章金鑰 ID」跟對方 `prepare` 印的 `sig_key_id` 一樣（不一樣就是貼錯了，[6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)）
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
| 解密端指紋（22 個字元） | — | ✔ |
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
- [ ] 看到 `Decryptor fingerprint matches; pinned` 和 `transport: e2e`
- [ ] `llmop client self-check --profile <名稱>` 全部 `PASS`，包括最後一項「簽章請求」（6.3；加了 `--no-send` 就沒有這項，也就不知道簽章公鑰有沒有綁對）
- [ ] 用 6.5 的程式問一句，有回答
- [ ] 記住：**不要隨便 `forget`**；指紋沒對上用 `pin` 補；`bad_signature` 照 6.7 請管理員換綁

之後要記得（明文、加密都一樣）：

- [ ] 管理員說網址換了 → **每個**設定檔 `llmop client set-link`、`.env` 的 Base URL 一起改、重開正在跑的程式（6.4）
- [ ] 會先思考的模型 → `max_tokens` 8192 以上（第 12 節）

---

## 8. 常見錯誤對照表

`llmop client …` 指令出錯時印 `錯誤（<分類>）：<說明>`；自己寫程式時，[6.5](#65-在程式裡用python-sdk) 的範例會印 `錯誤（<分類>）<代碼>：<說明>`。
下表用**代碼**（或說明裡的關鍵字）找。直接打 API 的工具，代碼在回應 JSON 的 `error.code`。

### key 的問題

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| `key_expired`（HTTP 401，訊息 `This API key has expired.`） | 這把 key 有設到期時間，時間到了。明文入口與 `GET /v1/me` 會明講；加密入口只回 `unauthorized`（見下面） | 請管理員在「API Keys」展開那把 key，改「到期時間（選填）」（留空＝永不過期），或建一把新的 |
| `key_disabled`（HTTP 403） | 管理員**暫停**了這把 key（不是刪掉，可以再打開） | 請管理員重新啟用 |
| `key_revoked`（HTTP 401） | 管理員**撤銷**了這把 key（救不回來） | 請管理員建一把新的 |
| `invalid_api_key`（HTTP 401） | key 打錯、貼不完整，或根本不是這台伺服器的 key | 重新貼一次；確認連結和 key 是同一位管理員給的 |
| `encryption_required`（HTTP 403，訊息 `This API key only works through the encrypted relay (/e2e/v1).`） | 這是「必須加密」的 key，卻拿去走明文（例如直接填進 OpenAI 相容工具、或打 `/v1/me`）。**key 本身是有效的** | 用 `llmop client prepare` → `add` 建加密設定檔（6.2）。只是想檢查 key 還能不能用，看到這個就代表能用（[第 9 節](#9-已知行為2026-12-實測版本-040a3)第 2 點） |
| `unauthorized`（**加密**入口） | 加密入口不細分原因：key 無效、**過期**、被撤銷、被暫停，都回這一個 | 用 `GET <API_LINK>/v1/me` 檢查（不花額度；過期會明講 `key_expired`，見[第 9 節](#9-已知行為2026-12-實測版本-040a3)第 2 點），或請管理員在管理頁看這把 key 的狀態 |
| `bad_signature`：`簽章公鑰與標頭的 sig_key_id 不符`（**加密**入口）；或 `self-check` 印 `FAIL  簽章請求…　這把 key 在管理頁綁的簽章公鑰，跟這台電腦的簽章金鑰不同` | 管理頁這把 key 綁的簽章公鑰，**不是你現在這一把**（你 `forget` 後重新 `prepare` 過、管理員貼了舊的、換了電腦、或 `--profile` 名字用錯）。`models()` 照樣會通，只有送對話（或 `self-check` 的簽章請求）才失敗 | 照 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)：`llmop client prepare --profile <名稱>` 印出**目前**的公鑰（不會換掉），請管理員換綁、核對「簽章金鑰 ID」 |
| `bad_signature`：`這把 API 金鑰還沒有登記簽章公鑰` | 這把 key 根本沒綁簽章公鑰 | 同上，請管理員貼上你的公鑰 |

### 設定檔的問題（用戶端本機）

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| `profile_exists`：`設定檔「…」已存在，但還沒完成…` | 上一次 `add` 在核對指紋時失敗，但連結和 key 其實已經存好 | `llmop client pin --profile <名稱> --fingerprint <指紋>`，通常這樣就好（6.2） |
| `profile_exists`：`設定檔「…」已經存在，而且可用（狀態 ready…）` | 設定檔早就建好了。加密的設定檔最常見：`add --test` 釘好指紋之後才在簽章那一步失敗（`bad_signature`） | **不要 `forget`。** 是 `bad_signature` 就照 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上) 請管理員換綁（`llmop client prepare --profile <名稱>` 只印現有的公鑰，不會換掉）；要另建一個就換名字。真的要整個重來才 `llmop client forget --yes --profile <名稱>`——**它會連簽章私鑰一起刪**，之前交給管理員的公鑰就作廢，要重新 `prepare` 並請管理員換綁。**明文的設定檔**：`forget` 後重新 `add-plain` 即可，或換一個名字 |
| `profile_incomplete`：`no signing key for this profile yet` | 要建加密設定檔，但這個名字還沒做過 `prepare`（或 `forget` 把私鑰刪了） | `llmop client prepare --profile <名稱>` → 公鑰交給管理員 → 再 `add` |
| `llmop client profiles` 那一行是 `incomplete`；`self-check` 印 `FAIL  設定檔完整　還沒釘選解密端（llmop client pin）` | 上一次 `add` 在核對指紋時失敗；連結和 key 已經存好 | `llmop client pin --profile <名稱> --fingerprint <指紋>`，看到 `已釘選：…` 就好（6.2 ④）。**不是 `forget`** |
| `profile_not_found`：`找不到設定檔「…」` | 名字打錯，或還沒建 | `llmop client profiles` 看有哪些 |
| `key_revoked`：`設定檔「…」的 API key 已撤銷` | 設定檔裡的 key 被標成已撤銷或是空的 | 請管理員給新 key，重新建設定檔 |

### 加密連不上

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| `fingerprint_mismatch`：`伺服器沒有公布這個指紋的金鑰（解密端沒上線、上線了但 0 個模型，或指紋打錯）` | 伺服器現在公布的解密端裡，沒有一台是這個指紋。四種可能：**① 解密端沒上線**；**② 解密端上線了但 0 個模型**（伺服器是「每個模型列一筆」，沒有模型就一筆都沒有）；**③ 指紋打錯或少字**；**④ 把註冊碼（`llmop_reg_…`）或別的東西當成指紋** | 用戶端：確認是 22 個字元、不是 `llmop_reg_` 開頭。管理員：看啟動視窗有沒有 `已連上閘道：…N 個模型` 而且 N 不是 0（5.3）。修好後用戶端 `llmop client pin` 補上，**不用 `forget`** |
| `fingerprint_mismatch`：`指紋不符，可能被調包` | 伺服器給的公鑰算出來的指紋跟你手上的不一樣 | **停下來。** 用別的管道跟管理員核對指紋 |
| 加密入口的模型清單（`/e2e/v1/models`）回 0 筆；`client.models()` 是空的 | 沒有解密端在線，或解密端沒有模型，或你釘選的那台不在線 | 管理員照 5.3 檢查。**明文正常不代表加密正常**，兩條路是分開的 |
| `model_unavailable`：`沒有任何已釘選的解密端在線上` | 你釘選的解密端現在不在線（或它換了金鑰） | 請管理員確認解密端開著；換過金鑰就用新指紋 `pin` |
| `not_pinned`：`這個設定檔不能走加密` | 設定檔沒有簽章金鑰，或還沒釘選任何解密端 | 加密設定檔：`pin` 補上。明文設定檔本來就不能走加密 |
| `stale_timestamp` | 你的電腦時間跟伺服器差超過 5 分鐘 | 打開作業系統的「自動設定時間」 |
| `worker_disconnected` | 回答到一半解密端斷線 | 再送一次；常發生就請管理員看解密端 |

### 用量、太慢、連不到

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| HTTP 429，`rate_limit_exceeded` | 這把 key 每分鐘的請求次數用完了 | 回應裡的 `Retry-After` 是「幾秒後可以再試」，等那麼久。SDK 裡是 `e.retry_after` |
| HTTP 429，`tokens_limit_exceeded`（加密入口是 `quota_exceeded`） | 這把 key 在這個時段的 token 額度（用量桶）空了 | 同上，看 `Retry-After`。舊的用量會隨時間慢慢退出去，不用等整個時段。常常不夠就請管理員調等級 |
| HTTP **524**，或大約 100 秒後斷掉、`timeout` | 明文的回答太久，Cloudflare 等不到就切斷 | 改用加密（不受這個限制）；或把 `max_tokens` 調小；或請管理員開公開串流（`server.public_stream`）。見[第 12 節](#12-會先思考的模型thinkingreasoning) |
| 回答是**空白**（沒有錯誤） | 會先思考的模型：`max_tokens` 太小，全花在思考上，還沒開始寫答案 | `max_tokens` 建議 `8192` 以上（[第 12 節](#12-會先思考的模型thinkingreasoning)）。`llmop client add --test` 的 `test reply:` 空白也是這個原因，不算失敗 |
| `link_changed`：`API 連結已更換` | 通道網址換了（快速通道每次啟動都換主機名稱），或管理員換了秘密路徑 | 跟管理員拿新連結 → **每個**設定檔 `llmop client set-link --profile <名稱> <新連結>`、`.env` 的 Base URL 改成 `<新連結>/v1`、重開正在跑的程式（[6.4](#64-連結換了set-link) 的表）。key 不用換 |
| `network_error`／分類是 `offline` | 連不上：管理員的 `llmop serve` 沒開、通道沒開，或你的網路有問題 | 請管理員確認視窗還開著、通道是開的 |

### 解密端

| 看到 | 為什麼 | 怎麼辦 |
|---|---|---|
| 管理頁紅字「內建的解密端上線了，但公布 0 個模型」／啟動視窗 `announces 0 models` | 解密端問不到模型：模型軟體沒開，或它接的不是你用的那個 | 照 5.3：先確認模型軟體開著；有「改成沿用閘道的後端」按鈕就按 |
| （舊版）「佇列與加密」卡寫「上線的 worker 1 台」，但加密列不出模型、用戶端 `fingerprint_mismatch` | 舊版解密端讀自己的 `config.json`，預設問 Ollama；你用的是 LM Studio | 更新到 0.4.0a4（[0.3](#03-舊版先更新)），或照 [5.8](#58-舊版040a3-以前上線的-worker-1-台但加密列不出模型) 改成 `openai` ＋ LM Studio 的埠號，重開那個程式 |
| 照文件找不到「解密端」卡、按鈕名稱對不上 | 你是 0.4.0a3 以前的舊版 | [第 0 節](#0-先確認版本舊版畫面跟這份對不上時看這裡)：確認版本、先更新 |
| 管理頁紅字「加密 key 現在連不上：沒有解密端上線」 | 有「必須加密」的 key，但解密端沒開 | 「解密端」卡打開開關（5.2）；模型在別台電腦就去那台跑 `llmop decryptor run` |
| `閘道拒絕了註冊碼（可能已使用過或已過期）` | 註冊碼只能用一次、1 小時過期 | 管理頁撤銷那台「等待註冊」的，新增一台，拿新的註冊碼（5.4） |
| `這台解密端尚未註冊：第一次執行請加上 --reg-token` | 另一台電腦的解密端第一次啟動沒帶註冊碼 | 加上 `--reg-token llmop_reg_…` |
| `後端 base_url 必須是 http:// 加上本機迴圈位址` | `base_url` 填了別台電腦或 `https://` | 只能填 `http://127.0.0.1:<埠號>` |

---

## 9. 已知行為（2026-12 實測，版本 0.4.0a3）

以下是真實整合實驗觀察到的行為（一台電腦同時當閘道、解密端、跑 LM Studio；另外兩個程式當用戶端；經 Cloudflare 快速通道連線）。
第 1–8 點是 0.4.0a3 時看到的，第 9 點是 0.4.0a4 的新功能，第 10–12 點是後來另一輪實測補的；之後的版本可能會變。
要自己照同樣的配置測一遍，見[第 11 節](#11-一台電腦同時當閘道解密端用戶端照這個順序測)。

1. **key 可以有到期時間。** 到期後明文入口回 401 `key_expired`，加密入口回 `unauthorized`。到期時間在管理頁建 key 或編輯 key 時設。
2. **`GET <API 連結>/v1/me` 不花 token 額度，可以拿來做健康檢查。** 一次看出：key 還有沒有效、什麼時候到期、是不是「必須加密」、還剩多少用量。

   ```
   curl -H "Authorization: Bearer <API_KEY>" https://api.example.test/<secret-path>/v1/me
   ```

   （Windows PowerShell 請把 `curl` 打成 **`curl.exe`**：PowerShell 5.1 的 `curl` 是另一個指令，不收 `-H`。cmd 視窗打 `curl` 就好。）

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
   | 403 `encryption_required`（訊息 `This API key only works through the encrypted relay (/e2e/v1).`） | key **有效**，而且是「必須加密」的（它不能走明文，所以明文的 `/v1/me` 不給看細節） |
   | 404，而且不是 JSON | API 連結換了（`link_changed`） |

   **「必須加密」的 key 也能拿 `/v1/me` 檢查**：過期、撤銷、打錯的檢查排在「只能走加密」之前，
   所以過期的加密 key 一樣回 401 `key_expired`；回 403 `encryption_required` 就表示 key 還有效。加密入口自己只會回籠統的 `unauthorized`，用這個比較看得出原因。

   用 SDK 的話是 `client.me()`：明文設定檔的 `account` 就是上面這份；加密設定檔 key 有效時 `account` 是 `None`、
   `account_error` 是 `"encryption_required"`，key 過期則丟 `SdkError`（`code` 是 `key_expired`）。
3. **明文入口和加密入口是兩條獨立的路。** 明文一切正常時，加密入口可能是空的（沒有解密端在線，或解密端 0 個模型）。
   不要用「明文會通」推論「加密也會通」。
4. **一次失敗的 `llmop client add` 會留下一個「未完成」的設定檔。** 連結和 key 已存好，只差釘選指紋；用 `llmop client pin` 接著做。
5. **`llmop client forget` 會連簽章私鑰一起刪。** 之後要重新 `prepare`，並請管理員換綁公鑰。
6. **快速通道的網址每次啟動都不同。** key、指紋、簽章金鑰都不受影響，只有 API 連結要換。
7. **明文直連的長回答約 100 秒被切斷（524）；加密用輪詢，不受影響。** 那次的機器上，明文一次大約只能拿到 4600 個輸出 token 就被切
   （跟顯示卡速度有關，你的機器數字會不同）。
8. **思考型模型在 `max_tokens` 太小時回空白。** 簡單問題也花了約 1500–3500 個輸出 token 在思考；建議給 8192 以上（[第 12 節](#12-會先思考的模型thinkingreasoning)）。
9. **用 LM Studio 時，`GET <API 連結>/v1/models` 會帶 `context_length`**（0.4.0a4 起）：是 LM Studio **目前載入**的 context，
   不是模型的最大值；沒載入的模型不帶這個欄位。程式可以用它決定一次塞多少內容。加密入口的模型清單目前還沒有這個欄位。
10. **加密 key 綁錯簽章公鑰時，`models()` 會通、`chat()` 回 `bad_signature`**（`簽章公鑰與標頭的 sig_key_id 不符`）。
    那次的版本 `self-check` 抓不到；之後的版本 `self-check` 預設會送一筆 1 token 的簽章請求，最後一項直接報「簽章公鑰不同」並印出本機的 `sig_key_id`（加 `--no-send` 就不送、也抓不到）。
    換綁之後就好，見 [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上)。
11. **舊版（0.4.0a3）的解密端讀自己的 `config.json`，預設問 Ollama**：用 LM Studio 時「上線的 worker 1 台」但 0 個模型，管理頁不警告。
    0.4.0a4 起改成沿用 `config.yaml` 並紅字警告（[5.8](#58-舊版040a3-以前上線的-worker-1-台但加密列不出模型)）。
12. **快速通道的主機名稱連 cloudflared 被自動重啟也會換**，不只是手動重開；秘密路徑不變。用戶端每個設定檔、`.env` 都要跟著換（[6.4](#64-連結換了set-link)）。

---

## 10. 安全小提醒

- **API 連結、API key、註冊碼都是祕密。** 不要貼到群組聊天、論壇、issue、截圖、錄影、或任何公開的地方。
- **已經貼出去了，就當作外洩，不要賭「應該沒人看到」：**
  - key → 請管理員撤銷（`llmop revoke-key <ID>`），重建一把。
  - API 連結 → 請管理員換一條（`llmop tunnel rotate-api`）。key 不用換，大家改連結就好。
  - 註冊碼 → 還沒用掉的話，請管理員在管理頁撤銷那台「等待註冊」的解密端（或等它 1 小時自己過期）。已經用掉的註冊碼沒有用處了。
- **指紋和簽章公鑰不是祕密**，但指紋要走**另一個管道**給，才有核對的意義。
- **簽章私鑰（`signing_key.json`）和解密端的金鑰檔（`keys.json`）永遠不離開那台電腦。** 不要複製、上傳、同步到雲端。
- **用戶端：不要把 key 寫進程式碼，更不要 commit。** 用 `llmop client add`／`add-plain` 存成設定檔（程式裡只寫設定檔名稱），或放在環境變數。
- **快速通道（quick tunnel）不適合長期用**：網址會變、沒有可用性保證。長期使用請設具名通道。
- **管理員：不要把模型軟體（LM Studio、Ollama）或管理頁直接開到網路上。** 只用 `llmop` 自己的通道對外。對外前跑一次 `llmop audit exposure`。
- **給每個人、每台裝置各一把 key。** 出事時只要撤銷那一把。

---

## 11. 一台電腦同時當閘道、解密端、用戶端：照這個順序測

想在**自己這一台**先把明文和加密都測通，再交給別人？照下面的順序，一步過了才做下一步。
這是真機實測走過的順序；**第 8 步（加密真的問到回答）在真機上還沒完整走通過【待實測】**，走通了請回報。

**開始之前**：

- 版本是 0.4.0a4（[第 0 節](#0-先確認版本舊版畫面跟這份對不上時看這裡)）。舊版的畫面和步驟不一樣。
- LM Studio 載入了模型、本機伺服器開著，記下它畫面上的埠號（常見 1234 或 1235）。
- `llmop serve` 開著，管理頁登得進去；「公開通道」打開了，複製好 API 連結（下面寫 `<API_LINK>`）。
- 用戶端的指令打在同一台電腦：Python 版打在啟用了虛擬環境的終端機，免安裝版打在 `Command-Prompt.bat` 的視窗。
- 為了分清楚，下面明文的設定檔叫 `tiny`、加密的叫 `e2e`（名字可以自己取）。

| 步驟 | 做什麼 | 預期看到 | 不是這樣 |
|---|---|---|---|
| 1. 明文先通 | 管理頁「API Keys」建一把「加密：可選」的 key（[4.7](#47-建一把明文的-key)）→ `llmop client add-plain --profile tiny --api-link <API_LINK>`，貼上 key → `llmop client self-check --profile tiny` | `已建立明文設定檔「tiny」…`；self-check 每一行 `PASS` | **先不要碰加密。** 照[第 8 節](#8-常見錯誤對照表)「用量、太慢、連不到」修到明文會通 |
| 2. 明文問一句 | 用 [6.5](#65-在程式裡用python-sdk) 的程式，把 `"home"` 換成 `"tiny"`，`max_tokens=8192` | 印出模型名稱，等一下印出回答 | 空白 → [第 12 節](#12-會先思考的模型thinkingreasoning)；約 100 秒斷掉（524）→ 明文的限制，加密不受影響 |
| 3. 打開解密端 | 管理頁「連線」→「解密端」卡，右上角開關打開（新安裝通常已經開了） | 狀態徽章變成「上線」；啟動視窗有 `Fingerprint: <FINGERPRINT>` | 「這台伺服器沒有啟用加密模式」→ 要裝 `[secure]`；「沒有啟動」→ 看卡片上的紅字 |
| 4. 確認模型數 ≥ 1 | 看卡片的「公布的模型」 | 列出 LM Studio 的模型（不是「0 個（加密請求會失敗）」），頁面最上面沒有紅字 | 0 個 → [5.3](#53-解密端公布-0-個模型加密連不上的頭號原因)（有「改成沿用閘道的後端」就按）；**這步沒過，後面全部會失敗** |
| 5. 抄指紋 | 卡片「指紋（給用戶端）」按複製 | 22 個字元（下面寫 `<FINGERPRINT>`） | — |
| 6. 用戶端做簽章金鑰 | `llmop client prepare --profile e2e` | `Created the signing key of profile 'e2e' …`、`public_key: <43 個字元>`、`sig_key_id: <22 個字元>`。把兩串都記下來 | 已經做過會印 `Reusing …`，一樣可以用（同一把） |
| 7. 管理員建「必須加密」的 key | 「API Keys」→「建立 API Key」→「端對端加密」選**必須加密** →「使用者的簽章公鑰」貼**第 6 步的 `public_key`** →「建立金鑰」，抄下 key（只顯示一次）。再點這把 key 的名稱展開，看「簽章金鑰 ID」 | 建好的視窗列出 API 連結、指紋和用戶端要打的指令；「簽章金鑰 ID」**跟第 6 步的 `sig_key_id` 一字不差** | 貼錯會當場說貼成什麼（[第 2 節](#長相對照五串字一眼分辨)）；簽章金鑰 ID 對不上 → 貼到別把了，重貼第 6 步那一串 |
| 8a. 用戶端存設定檔 | `llmop client add --profile e2e --api-link <API_LINK> --fingerprint <FINGERPRINT> --test`，貼上第 7 步的 key | `Saved profile 'e2e' …`、`Decryptor fingerprint matches; pinned: <FINGERPRINT>`、`transport: e2e  status: ready …`、`test reply: …`（思考型模型可能印「連上了，但模型這次沒回出字」，也算過） | 指紋那步失敗 → **不要 `forget`**，修好解密端後 `llmop client pin --profile e2e --fingerprint <FINGERPRINT>`（[6.2](#62-加密prepare--交公鑰--add) ④）；測試那步 `bad_signature` → [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上) |
| 8b. 確認設定檔 | `llmop client profiles` | 那一行是 `e2e`、`e2e`、`ready`、連結、`釘選 1`（中間用 Tab 隔開） | `incomplete` → 用 `pin` 補 |
| 8c. 加密列模型、問一句【待實測】 | 下面的程式 | 先印出至少一個模型，再印出回答（思考型模型可能要等幾十秒；加密是輪詢，不會被 100 秒切斷） | `models()` 空的 → 回第 4 步；`models()` 有、`chat()` 回 `bad_signature` → [6.7](#67-加密送出去回-bad_signature簽章公鑰對不上) |
| 9.（選做）確認加密 key 不能走明文 | `curl.exe -H "Authorization: Bearer <這把加密 key>" <API_LINK>/v1/me` | 403，`encryption_required`（＝key 有效、而且只能走加密） | 401 `key_expired` 等 → [第 8 節](#8-常見錯誤對照表) |

第 8c 步的程式：

```python
from llmop.sdk import Client, SdkError

try:
    with Client.from_profile("e2e") as client:
        print("模型：", [m.id for m in client.models()])
        reply = client.chat({"messages": [{"role": "user", "content": "1+1 等於多少？"}]}, max_tokens=8192)
        print(reply["choices"][0]["message"]["content"])
except SdkError as e:
    print(f"錯誤（{e.kind_hint}）{e.code}：{e.message}")
```

全部過了，就可以照同樣的步驟把 API 連結、key、指紋交給別人（他在自己的電腦做第 6、8 步，你做第 7 步）。

---

## 12. 會先思考的模型（thinking／reasoning）

有些模型（例如 qwen3 系列）回答前會先「想」一大段，想完才開始寫答案。想的部分**也算輸出 token**，也受 `max_tokens` 限制。

**實測看到的（同一台電腦跑 LM Studio，經快速通道；數字依模型與顯示卡而不同）：**

| 項目 | 數字 |
|---|---|
| 簡單的問題，光思考就用掉 | 約 1500–3500 個輸出 token |
| SDK 的預設 `max_tokens` | 4096（設定檔裡的預設值），**常常不夠** |
| 建議 | **8192 以上**；長文、寫程式再往上加 |
| 明文直連（不串流）被 Cloudflare 切斷 | 約 100 秒（524）；那台機器上約 4600 個輸出 token 就到極限 |
| 加密 | 走「先收件、之後回來問好了沒」（輪詢），**不受 100 秒限制**（SDK 預設最多等 30 分鐘） |

**回答一片空白是什麼意思**：不是壞掉，是 token 在「想」的階段就用完了，還沒輪到寫答案。
回應裡的 `finish_reason` 通常是 `length`（被上限切掉）。把 `max_tokens` 調大再問一次。
`llmop client add --test` 只給 256 個 token，空白很正常，不算失敗。

**`max_tokens` 在哪裡設：**

| 你用的方式 | 怎麼設 |
|---|---|
| Python SDK | 每次 `client.chat({...}, max_tokens=8192)` |
| 明文設定檔的預設值 | 建的時候 `llmop client add-plain --profile <名稱> --api-link <API_LINK> --max-tokens 8192` |
| OpenAI 相容工具 | 工具裡的「Max tokens／最大輸出」欄位，或程式的 `max_tokens=8192` |

管理員在等級設了「單次回覆的輸出上限」（`max_output_tokens`）時，你要的 `max_tokens` 會被壓到那個值；給了 8192 還是空白，請管理員看一下等級設定。

**怎麼選：**

| 情況 | 建議 |
|---|---|
| 簡單問答 | `max_tokens` 8192，明文或加密都可以 |
| 長文、寫程式、要想很久 | **走加密**（不會被 100 秒切斷），`max_tokens` 再加大（例如 16384） |
| 只能用 OpenAI 相容工具（只能明文） | `max_tokens` 8192；需要更長時請管理員開公開串流（`server.public_stream`），工具也打開串流 |
