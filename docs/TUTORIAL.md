# 新手教學：把自己電腦上的模型分享給朋友，或使用朋友分享的模型

這份教學寫給**沒什麼電腦概念的人**。照著一步一步做，每一步都寫了「要打什麼」「會看到什麼」「不是這樣怎麼辦」。
以 **0.4.0a4**（預發布版）為準。每個指令的完整說明在 [docs/CLI.md](CLI.md)，SDK 在 [docs/SDK.md](SDK.md)，
加密模式在 [docs/secure/DEPLOY.md](secure/DEPLOY.md)。

> **先看這份**：[GETTING_STARTED_PLAIN.md](GETTING_STARTED_PLAIN.md)——一張圖看懂角色（管理員、解密端、用戶端）、
> 名詞對照表（API 連結、API key、註冊碼、解密端指紋、簽章公鑰各是什麼）、明文與加密怎麼選、常見錯誤對照表。
> 看懂之後再回來照這份一步一步做，會順很多。
>
> 真機實測最常卡的三件事也在那份：**舊版（0.4.0a3 以前）畫面不一樣、找不到「解密端」卡**
> （[第 0 節](GETTING_STARTED_PLAIN.md#0-先確認版本舊版畫面跟這份對不上時看這裡)，先 `llmop --version` 看版本）、
> **加密 `chat()` 回 `bad_signature`**（[6.7](GETTING_STARTED_PLAIN.md#67-加密送出去回-bad_signature簽章公鑰對不上)）、
> **思考型模型回空白或被切斷**（[第 12 節](GETTING_STARTED_PLAIN.md#12-會先思考的模型thinkingreasoning)）。
> 想在一台電腦上先自己把明文和加密都測通：[第 11 節](GETTING_STARTED_PLAIN.md#11-一台電腦同時當閘道解密端用戶端照這個順序測)。

> **整體流程（v0.4）**：只有一位管理者（就是你）、一個啟動檔 `Start.bat`（＝`llmop serve`）。
> 通道在管理頁 `http://127.0.0.1:8781/` 的「連線」頁開關；在「API Keys」頁替每位朋友建一把 key；
> 把 **Base URL（API 連結）＋ key** 私下交給他就好。沒有使用者帳號，朋友也不用登入任何網站。

---

## 這是什麼

LocalLLMOutsiderProvider（指令叫 `llmop`）有兩種人會用：

| 你是 | 你要做的事 | 看哪一段 |
|---|---|---|
| **A：有模型的人** | 你電腦上有 LM Studio 或 Ollama 跑著模型，想讓幾個朋友經網路用它 | [A：我有模型，要分享給別人](#a我有模型要分享給別人) |
| **B：拿到連結的人** | 朋友給了你一個連結和一把 key，你想在自己電腦上用 | [B：別人給了我連結和 key，我要用](#b別人給了我連結和-key我要用) |

先認識幾個詞（後面會一直用到）：

- **終端機**＝打指令的視窗（黑色或藍色底）。Windows 內建的叫 **PowerShell**。
- **指令**＝在終端機裡打的一行字，打完按 Enter 執行。
- **通道**＝Cloudflare 提供的免費服務，讓外面的人可以連到你電腦上的程式，**不用改路由器、不用開防火牆**。
  通道只通到 **API 連結**（Base URL）：程式用的網址，長得像 `https://api.example.test/<secret-path>/v1`。
  中間那段 `xxxxxxxx` 是**秘密路徑**，跟密碼一樣不能外流。管理頁永遠不會經過通道對外。
- **API key**＝`sk-llop-` 開頭的一串字，程式用它證明「我是誰」。跟密碼一樣不能外流。
- **管理頁**＝只有 A 自己的電腦打得開的管理網頁（`http://127.0.0.1:8781/`），有「連線」「API Keys」「儀表板」「設定」四頁。
- **加密模式**＝對話內容在 B 的電腦上先加密，只有 A 跑模型的那台解得開；中間的 Cloudflare 與紀錄檔都看不到內容。
  不加密的叫**明文**（直連）模式，中間看得到內容。
- **指紋**＝A 的加密金鑰的「身分證號碼」（22 個字元），B 用它確認自己連到的真的是 A，不是冒牌貨。
- **簽章公鑰**＝加密模式下，**B 在自己電腦上**產生的一串字（43 個字元），交給 A 綁在 key 上。
  它跟指紋、跟解密端的註冊碼（`llmop_reg_…`，只有解密端在另一台電腦時才用得到）是三樣不同的東西，
  對照表見 [GETTING_STARTED_PLAIN.md 第 2 節](GETTING_STARTED_PLAIN.md#2-名詞對照表哪一串字是什麼)。

> 這是給少數人用的小型服務，不是商業級服務。0.4.0a3 在 2026-12 做過一輪真機整合實測（一台電腦當閘道＋解密端＋LM Studio，經快速通道），觀察到的行為整理在 [GETTING_STARTED_PLAIN.md 第 9 節](GETTING_STARTED_PLAIN.md#9-已知行為2026-12-實測版本-040a3)；其餘還沒實測的項目見 [交辦單](handoff/20261123-v0.3-real-machine.md)。

---

## A：我有模型，要分享給別人

### 你需要準備什麼

| 要準備的 | 說明 |
|---|---|
| 一台 Windows 電腦，有足夠的顯示卡或記憶體跑模型 | 這台要一直開著，朋友才用得到 |
| LM Studio 或 Ollama，並下載好一個模型 | 這份教學兩種都寫 |
| 網路 | |
| （Python 版才要）Python 3.11 或更新 | 免安裝版已經內含 Python |

### 步驟 A1：安裝（兩種擇一）

#### 甲、免安裝版（推薦，不用裝 Python）

1. **做什麼**：下載並解壓縮免安裝版。
2. **打什麼**：不用打指令。用瀏覽器打開
   <https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/tag/v0.4.0a4>，
   下載 `llmop-0.4.0a4-windows-x64-portable.zip`。在下載的檔案上按右鍵 →「解壓縮全部」，解到一個你找得到的地方（例如「文件」）。
   解出來有**兩層資料夾**：先打開 `llmop-0.4.0a4-windows-x64-portable`，再打開裡面的 `llmop-0.4.0a4`（看得到 `Start.bat`、`Command-Prompt.bat` 的那一層）。
   **雙擊 `Command-Prompt.bat`**。
3. **會看到什麼**：一個黑色視窗。**這個視窗是「命令提示字元」（cmd），不是 PowerShell。** 上面寫：

   ```
   Type commands like:  llmop usage    llmop keys    llmop tunnel show-api    llmop --help
   ```

   在裡面打 `llmop --version`，會看到：

   ```
   llmop 0.4.0a4
   ```

4. **不是這樣怎麼辦**：
   - 出現 `[X] python\python.exe is missing. Unzip the whole folder again.`：沒有整個解壓縮。重新「解壓縮全部」，不要直接在 zip 裡面點兩下。
   - 找不到 `Command-Prompt.bat`：你還在外面那一層，再往裡進一層。
   - **注意**：這個資料夾裡之後會出現 `data` 資料夾，裡面有資料庫和**私鑰**。不要分享、不要上傳、不要放進雲端同步資料夾。

#### 乙、Python 版（已經有 Python 3.11 以上）

還沒裝 Python 的話，先照 [步驟 B1](#步驟-b1打開-powershell確認-python) 的方法裝好再回來。

1. **做什麼**：在 PowerShell 裡建一個資料夾與虛擬環境（**虛擬環境**＝獨立的 Python 小房間），安裝伺服器。
2. **打什麼**：按 Windows 鍵，打 `PowerShell`，按 Enter。然後一次一行：

   ```powershell
   python --version
   ```

   ```powershell
   mkdir $HOME\llmop-server
   ```

   ```powershell
   cd $HOME\llmop-server
   ```

   ```powershell
   python -m venv .venv
   ```

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

   ```powershell
   python -m pip install "localllm-outsider-provider[server,secure] @ https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/download/v0.4.0a4/localllm_outsider_provider-0.4.0a4-py3-none-any.whl"
   ```

   ```powershell
   llmop --version
   ```

3. **會看到什麼**：第一行印出 `Python 3.11` 以上的版本；啟用虛擬環境後提示字最前面多了 `(.venv)`；安裝最後一行是 `Successfully installed` 開頭；最後一行印出：

   ```
   llmop 0.4.0a4
   ```

4. **不是這樣怎麼辦**：
   - 啟用虛擬環境時出現紅字「**因為這個系統上已停用指令碼執行**」：先打 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`（只對這個視窗有效），再打一次 `.\.venv\Scripts\Activate.ps1`。
   - 想從原始碼裝（要先裝 git）：`git clone https://github.com/ChouYangEn/LocalLLMOutsiderProvider.git`，`cd LocalLLMOutsiderProvider`，
     建好虛擬環境後 `python -m pip install -e ".[server,secure]"`。
   - `llmop` 說 `needs the server extra`：安裝那行的 `[server,secure]` 漏了，重打一次。
   - **以後每次重開 PowerShell**，都要先 `cd $HOME\llmop-server`，再打 `.\.venv\Scripts\Activate.ps1`。
   - `config.yaml` 與 `data` 資料夾會建在這個資料夾；加密用的私鑰在 `$HOME\.llmop`。都不要分享。

#### 之後的指令打在哪裡

- **免安裝版**：打在 `Command-Prompt.bat` 開的黑色視窗（cmd）。
- **Python 版**：打在啟用了虛擬環境（前面有 `(.venv)`）的 PowerShell。
- A 段的指令大多兩種視窗都能打。只能在 PowerShell 打的（例如用到 `$HOME` 的）會寫「Python 版（PowerShell）」；只給免安裝版用的會寫「免安裝版（cmd）」。
  免安裝版的使用者遇到要在 PowerShell 打的指令，請另外開一個 PowerShell。

### 步驟 A2：打開模型

1. **做什麼**：讓 LM Studio 或 Ollama 在這台電腦上跑起模型。
2. **打什麼**：
   - **LM Studio**：打開 LM Studio，載入一個模型，到開發者（Developer）分頁打開本機伺服器。**記下畫面上顯示的網址與埠號**（預設 `1234`，但可能是別的數字），以及模型名稱。
     **不要**打開「在區網提供服務」那類選項。
   - **Ollama**：在指令視窗打（模型名稱可以換成你要的）：

     ```
     ollama pull qwen3.5:9b
     ```

     ```
     ollama list
     ```

3. **會看到什麼**：LM Studio 顯示伺服器正在執行；Ollama 的 `ollama list` 列出你剛下載的模型名稱。
4. **不是這樣怎麼辦**：模型跑不起來是 LM Studio／Ollama 本身的問題，請照它們自己的說明處理，這一步通了再往下。

### 步驟 A3：建立設定檔與管理員密碼

1. **做什麼**：建立 `config.yaml`（設定檔），設定管理員 `admin` 的密碼，並告訴它模型在哪。
2. **打什麼**（照你的情況挑一行；`1234` 換成 LM Studio 顯示的埠號，`example-model` 換成模型名稱）：

   LM Studio：

   ```
   llmop init --backend-type lmstudio --backend-url http://127.0.0.1:1234 --model example-model
   ```

   Ollama：

   ```
   llmop init --backend-type ollama --model qwen3.5:9b
   ```

   它會問兩次密碼（打的時候畫面**不會顯示任何字**，這是正常的），至少 8 個字：

   ```
   New password for the admin page (input is hidden):
   Type it again:
   ```

3. **會看到什麼**：

   ```
   Creating config.yaml
   [OK] created config.yaml
        admin page login: the password you just typed
        LLM backend: lmstudio at http://127.0.0.1:1234
        decryptor  : built in (encrypted keys work on this computer; it uses the same
                     LLM backend as config.yaml; no extra program, no registration token)
        fingerprint: <22 個字元>   (give it to users of encrypted keys, also on the admin page)

   Next steps:
     ...
   ```

4. **不是這樣怎麼辦**：
   - `too short: use at least 8 characters`：密碼太短，重打。
   - `the two passwords are different; try again`：兩次打的不一樣，重打。
   - `[X] config.yaml already exists; nothing was changed.`：已經建過了。要重來就加 `--force`（舊檔會留成 `.bak`）；只是要改密碼用 `llmop set-password`。

### 步驟 A4：檢查設定和模型連不連得上

1. **做什麼**：確認 `llmop` 找得到你的模型。這一步只讀，不改任何東西。
2. **打什麼**：

   ```
   llmop check
   ```

3. **會看到什麼**：前面幾段是設定檔位置、管理頁與 API 的網址、等級表、通道狀態，最後是：

   ```
   Backends:
     [OK] lmstudio (lmstudio) http://127.0.0.1:1234  models: 2  15 ms
          example-model, other-model

   All good.
   ```

   （模型數量、毫秒數每台不同。）
4. **不是這樣怎麼辦**：
   - 看到 `[X]  lmstudio (lmstudio) http://127.0.0.1:1234  NOT reachable: Backend 'lmstudio' is not reachable (is the LM Studio server running?).`：
     LM Studio 的伺服器沒開，或埠號不對。對照 LM Studio 畫面上的埠號，重新 `llmop init --force --backend-type lmstudio --backend-url http://127.0.0.1:<埠號> --model <名稱>`。
     `--force` 會**要你重設 admin 密碼**（一樣問兩次），舊的設定檔留成 `config.yaml.bak`；已經建好的 API key 存在 `data` 資料夾，不受影響。
   - `has no models yet (Ollama: ollama pull <model>)`：Ollama 還沒有模型，回到步驟 A2。

### 步驟 A5：安裝 cloudflared（開通道用）

1. **做什麼**：裝 Cloudflare 的 `cloudflared`，它負責開通道。用免費的「快速通道」不需要 Cloudflare 帳號。
2. **打什麼**：

   ```
   winget install --id Cloudflare.cloudflared
   ```

   第一次用 winget 時，它可能會用英文問你是否同意條款（結尾是 `[Y] Yes  [N] No`），**打 `Y` 按 Enter**。
3. **會看到什麼**：winget 安裝完成。**關掉視窗重開**（Python 版要重新 `cd` 和啟用虛擬環境；免安裝版重新雙擊 `Command-Prompt.bat`），再打 `llmop check`，
   中間那一行 `Tunnel: … cloudflared:` 後面會是 cloudflared 的位置，而不是 `NOT FOUND`。
4. **不是這樣怎麼辦**：`winget` 無法辨識（你的 Windows 沒有 winget）：到 Cloudflare 官網下載 Windows 版的 `cloudflared.exe`，
   **免安裝版**把它放進看得到 `Start.bat` 的那一層資料夾（`llmop` 會先找那裡）。

### 步驟 A6：啟動伺服器，打開管理頁

1. **做什麼**：啟動整個服務（管理頁＋API）。**這個視窗要一直開著**，關掉就停止分享。
2. **打什麼**：免安裝版**雙擊 `Start.bat`**；Python 版打：

   ```
   llmop serve --open
   ```

3. **會看到什麼**：瀏覽器自動打開管理頁（沒打開的話自己開 `http://127.0.0.1:8781/`），用步驟 A3 的密碼登入。視窗裡會出現一個框：

   ```
   ==================================================================
     llmop 0.4.0a4 - Local LLM Outsider Provider

     Admin page : http://127.0.0.1:8781/   (this computer only)
     Local API  : http://127.0.0.1:8781/v1   (API key optional)
     Tunnel     : off  (switch it on from the admin page)
     ...
     Stop       : press Ctrl+C or close this window
   ==================================================================
   ```

4. **不是這樣怎麼辦**：
   - `cannot listen on 127.0.0.1:8781 … Is llmop already running in another window?`：已經有一個 `llmop serve` 在跑，關掉另一個視窗再試。
   - `there is no admin password yet`：回到步驟 A3（或打 `llmop set-password`）。

### 步驟 A7：確認加密可以用（通常什麼都不用做）

如果只給朋友明文的 key，可以跳過這一步。

1. **做什麼**：確認**解密端**在線、而且看得到模型。解密端＝`llmop serve` 裡負責把加密內容解開、交給模型的那一部分
   （以前叫 worker）。同一台電腦時**它就內建在 `llmop serve` 裡**：不用另外開程式、不用註冊碼，後端自動沿用你在步驟 A3 選的
   LM Studio／Ollama。`llmop init`（步驟 A3）已經把它設好了。
2. **打什麼**：不用打指令。在管理頁左邊點「連線」，看「**解密端**」那張卡。
   - 0.4.0a3 以前建的 `config.yaml`（卡片上開關是關的）：打開卡片右上角的開關，幾秒內上線。
   - **根本沒有「解密端」卡，只有「佇列與加密」卡**（裡面寫「上線的 worker N 台」）：你跑的是 0.4.0a3 以前的舊版程式。
     照 [GETTING_STARTED_PLAIN.md 第 0 節](GETTING_STARTED_PLAIN.md#0-先確認版本舊版畫面跟這份對不上時看這裡) 更新後再回來。
3. **會看到什麼**：卡片右上角是「上線」，「公布的模型」列出你的模型（**不能是 0 個**），「指紋」那一行 22 個字元，旁邊有複製鈕。
   `llmop serve` 的視窗裡也有：

   ```
     Fingerprint: <22 個字元>   (decryptor key; users of encrypted keys pin it)
     Decryptor  : built in (follows config.yaml); encrypted keys work, no extra program or registration token needed
   ```

   **指紋**用**別的管道**（當面、電話、另一個通訊軟體）交給朋友，**不要**跟 API 連結、key 放在同一則訊息裡。
4. **不是這樣怎麼辦**：
   - 卡片紅字「**上線了，但公布 0 個模型**」：模型軟體沒開或沒載入模型（開好後等一分鐘會自己恢復）；紅字下面有
     「改成沿用閘道的後端」按鈕就按它。0 個模型時朋友的 `llmop client add` 會失敗（`fingerprint_mismatch`），明文卻照常能用。
   - 卡片寫「這台伺服器沒有啟用加密模式」：Python 版安裝時漏了 `secure`，重裝 `[server,secure]`（免安裝版已內含）。
   - 卡片紅字「內建的解密端沒有啟動」：照紅字的說明做；紅字下面有「開啟內建的解密端」按鈕就按它。
   - 想用指令：`llmop decryptor show-key` 印出同樣的 `key_id`（指紋）。解密端的細節與「模型在另一台電腦」的做法見
     [GETTING_STARTED_PLAIN.md 第 5 節](GETTING_STARTED_PLAIN.md#5-解密端篇加密-key-要靠它)。

### 步驟 A8：打開通道

1. **做什麼**：在管理頁把通道打開，讓外面連得到 API 連結（只有 API，管理頁不會對外）。
2. **打什麼**：不用打指令。在管理頁左邊點「連線」，把**通道**開關打開。
   （也可以在第二個視窗打 `llmop tunnel on`；下次啟動會記得你的選擇。）
3. **會看到什麼**：過幾秒到一分鐘，「連線」頁的通道狀態變成可用，並顯示對外的 API 連結；`llmop serve` 的視窗也會印出
   `API link  : https://api.example.test/k7Q…/v1`——**秘密路徑故意只印前 3 個字**（完整的看步驟 A9）。
   也會說明：快速通道的主機名稱每次啟動都會換，秘密路徑不變。
4. **不是這樣怎麼辦**：
   - 通道狀態顯示錯誤、訊息提到 cloudflared：cloudflared 沒裝好，回到步驟 A5。
   - 新網址要 10–60 秒才會到處都連得到，稍等一下。**快速通道的網址每次重開都會變**，要重新告訴朋友：
     在「連線」頁按「複製」把連結交出去之後，網址一換，管理頁最上面會紅字提醒；朋友執行 `llmop client set-link` 換上新的即可。

### 步驟 A9：看完整的 API 連結

啟動畫面只印遮住的連結（因為畫面常被存成紀錄檔）。要完整的，用另一個視窗看。

1. **做什麼**：開**第二個視窗**（Python 版：新開 PowerShell、`cd $HOME\llmop-server`、啟用虛擬環境；免安裝版：再雙擊一次 `Command-Prompt.bat`），印出完整連結。
2. **打什麼**：

   ```
   llmop tunnel show-api
   ```

3. **會看到什麼**：

   ```
   API link : https://api.example.test/<secret-path>/v1
   Encrypted: https://api.example.test/<secret-path>/e2e/v1
   Keep it private: anyone with the link can try API keys against it.
   ```

   第一行就是要給朋友的 **API 連結**（Base URL）。管理頁「連線」頁也能按按鈕顯示、複製完整連結。
4. **不是這樣怎麼辦**：網址是 `http://127.0.0.1:8782/…` 開頭：通道還沒接通，等一下再打一次；或確認步驟 A8 的通道開關已打開。

### 步驟 A10：建 API key，交給朋友

1. **做什麼**：替每位朋友（或每台裝置）建一把 key，連同 API 連結私下交給他。**每樣都要私下給，不要貼在公開的地方。**
2. **打什麼**：在管理頁左邊點「API Keys」→「建立 API Key」，名稱填朋友的名字（例如 `alice`），選等級
   （`light`／`standard`／`vip`／`unlimited`，見 README 的「等級與用量」），按「建立金鑰」。
   也可以在第二個視窗打：

   ```
   llmop create-key alice --tier light
   ```

   **加密**的朋友：請他先做步驟 B5 的 `llmop client prepare`，把印出的 `public_key` 傳給你；建立時「端對端加密」選「必須加密」，
   把 `public_key` 貼進去（指令：`llmop create-key alice --encryption required --sig-key <public_key>`）。
3. **會看到什麼**：管理頁跳出「API Key 已建立」，顯示 `sk-llop-…` 和「給使用者的連線資訊」（Base URL、Model），按「複製全部」。
   指令版印出：

   ```
   [OK] created key_77dd298e4be4cbf2 (alice), tier light
        API key: sk-llop-<一串字>
        (shown only once - send it to the user privately)
   ```

   **key 只顯示這一次**。依朋友要用的方式交給他：

   | 朋友要用 | 你要給他 |
   |---|---|
   | **明文**（簡單，但中間看得到內容） | API 連結（Base URL）＋ key |
   | **加密**（建議） | API 連結（Base URL）＋「必須加密」的 key ＋指紋（步驟 A7，用別的管道給） |

4. **不是這樣怎麼辦**：
   - 通道沒開時，「給使用者的連線資訊」顯示的是本機網址（`http://127.0.0.1:8781/v1`），外面用不了；先做步驟 A8，再到「連線」頁複製 API 連結。
   - 朋友說連不上：先確認你的 `llmop serve` 視窗還開著、網址是最新的（快速通道重開會換網址）。
   - 每把 key 的用量、冷卻倒數在管理頁的「儀表板」；要改等級或限制、停用、撤銷，在「API Keys」頁點那把 key。

### 步驟 A11：確認安全（對外之前一定做）

1. **做什麼**：在 `llmop serve` 跑著的時候，用第二個視窗檢查「不該被外面連到的東西，真的連不到」。
2. **打什麼**（一次一行，每行跑完再打下一行）：

   ```
   llmop audit exposure
   ```

   ```
   llmop audit exposure --public
   ```

   ```
   llmop audit exposure --with-key
   ```

3. **會看到什麼**：每一項一行，`[PASS]` 是通過；最後兩行像這樣：

   ```
   llmop audit exposure

   [PASS] admin page (port 8781) not reachable on 192.168.1.10
   ...
   [PASS] [local] /v1/models without a key -> 401
          HTTP 401 invalid_api_key
   [PASS] [local] no admin API on the API host
          HTTP 404

   Result: 13 PASS
   OK - nothing exposed that should not be.
   ```

   （IP 與數量每台不同。）`--public` 會經過通道再檢查一次；`--with-key` 會臨時發一把 key 測試、做完自動撤銷。
4. **不是這樣怎麼辦**：
   - 最後一行是 `NOT OK - fix the FAIL lines before sharing the API link.`：**先不要把連結給別人**。看 `[FAIL]` 那幾行寫什麼，
     最常見的是 LM Studio 開了「在區網提供服務」，或 Ollama 被設成對外。
   - `[INFO] llmop serve does not seem to run`：`llmop serve` 沒在跑，回到步驟 A6，在**另一個視窗**跑這一步。

### 步驟 A12：關掉，與撤銷 key

1. **做什麼**：停止分享；或不讓某一把 key 再用；或 API 連結外流時換一條。
2. **打什麼**：
   - **暫停對外**：管理頁「連線」頁把通道關掉（或 `llmop tunnel off`）；本機照常可用。
   - **停止分享**：在 `llmop serve` 的視窗按 `Ctrl+C`（或直接關掉視窗）。
   - **看有哪些 key**：

     ```
     llmop keys
     ```

   - **撤銷一把 key**（`<ID>` 換成上一行列出來的 id）：

     ```
     llmop revoke-key <ID>
     ```

   - **API 連結外流了，換一條**（key 不用換）：

     ```
     llmop tunnel rotate-api
     ```

3. **會看到什麼**：
   - 停止：視窗最後印 `llmop stopped.`。
   - `llmop keys`：一張表，欄位是 `id  name  key  tier  encryption  state  cooldown  last used`（`key` 欄只顯示遮住的樣子 `sk-llop-...xxxx`；還沒有 key 時是 `No API keys yet.`）。
   - 撤銷：`[OK] revoked <ID>; it stops working immediately`。
   - 換連結：`[OK] new API link:`，下面是新的完整連結，以及 `the old link stopped working. API keys are unchanged.`。把新連結私下給朋友，他用 B 段的步驟 B8 換掉。
4. **不是這樣怎麼辦**：
   - `no active API key with id '<ID>' (see: llmop keys)`：id 打錯，或已經撤銷過了。用 `llmop keys --all` 看全部（含已撤銷）。
   - 也可以在管理頁按按鈕做同樣的事（「API Keys」頁撤銷 key；「連線」頁更換 API 連結、設定自動定期更換）。

---

## B：別人給了我連結和 key，我要用

### 你需要準備什麼

| 要準備的 | 說明 |
|---|---|
| 一台 Windows 電腦 | **不需要**模型、不需要顯示卡 |
| Python 3.11 或更新 | 步驟 B1 會檢查 |
| A 給你的東西 | **明文**：API 連結＋key。**加密**：API 連結＋「必須加密」的 key＋指紋（加密的 key 要你先做 B5 的第一步） |
| 網路 | |

> 只用明文的話，其實不用裝任何東西：任何「OpenAI 相容」的工具，把網址填 API 連結、key 填 `sk-llop-…` 就能用（見 README 的「直連模式」）。
> 下面裝的 SDK（**SDK**＝給程式用的工具包）幫你把連結和 key 存好、處理加密，並在連結換掉時告訴你。

### 步驟 B1：打開 PowerShell、確認 Python

1. **做什麼**：開終端機，看 Python 版本。
2. **打什麼**：按 Windows 鍵，打 `PowerShell`，按 Enter。然後：

   ```powershell
   python --version
   ```

3. **會看到什麼**：`Python 3.` 開頭的一行，例如 `Python 3.12.8`。`3.` 後面要 **11 或更大**。
4. **不是這樣怎麼辦**：沒裝或太舊，到 <https://www.python.org/downloads/> 下載 Windows 安裝檔，安裝畫面第一頁**一定要勾「Add python.exe to PATH」**，裝好後重開 PowerShell。

### 步驟 B2：開資料夾、建虛擬環境

1. **做什麼**：開一個練習用的資料夾，建立並啟用虛擬環境（獨立的 Python 小房間）。
2. **打什麼**（一次一行）：

   ```powershell
   mkdir $HOME\llmop-client
   ```

   ```powershell
   cd $HOME\llmop-client
   ```

   ```powershell
   python -m venv .venv
   ```

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

3. **會看到什麼**：提示字最前面多了 `(.venv)`：

   ```
   (.venv) PS ...\llmop-client>
   ```

4. **不是這樣怎麼辦**：
   - 紅字「**因為這個系統上已停用指令碼執行**」：先打 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`，再打一次 `.\.venv\Scripts\Activate.ps1`。
   - **以後每次重開 PowerShell**，都要先 `cd $HOME\llmop-client`，再打 `.\.venv\Scripts\Activate.ps1`。

### 步驟 B3：安裝 SDK

1. **做什麼**：只裝用戶端需要的部分（不裝伺服器）。
2. **打什麼**：

   ```powershell
   python -m pip install "localllm-outsider-provider[sdk] @ https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/download/v0.4.0a4/localllm_outsider_provider-0.4.0a4-py3-none-any.whl"
   ```

   裝好後：

   ```powershell
   llmop client profiles
   ```

3. **會看到什麼**：安裝最後一行是 `Successfully installed` 開頭。第二個指令印出：

   ```
   No profiles yet. Make one with llmop client prepare + llmop client add, or llmop client add-plain.
   ```

4. **不是這樣怎麼辦**：
   - 一定要有**前後的雙引號**，不然 PowerShell 看不懂 `[` `]` 和 `@`。
   - `llmop` 無法辨識：提示字前面沒有 `(.venv)`，回到步驟 B2。
   - 在 B 這台打 `llmop serve`、`llmop --version` 會說 `needs the server extra`：正常，B 不需要伺服器，`llmop client …` 能用就好。

接下來**明文**做步驟 B4，**加密**做步驟 B5，兩個挑一個。

### 步驟 B4：明文——用 API 連結和 key 建設定檔

1. **做什麼**：把 A 給你的 API 連結和 key 存成一個設定檔，名字叫 `tiny`（名字可以自己取）。
2. **打什麼**（網址換成 A 給你的 API 連結）：

   ```powershell
   llmop client add-plain --profile tiny --api-link https://api.example.test/<secret-path>/v1
   ```

   它會問 key：

   ```
   API key（不會顯示）：
   ```

   在視窗裡**按右鍵貼上** `sk-llop-…`（畫面**不會顯示任何字**，這是正常的），按 Enter。
3. **會看到什麼**：

   ```
   已建立明文設定檔「tiny」（sk-llop-…xxxx，https://api.example.test/…）
   ```

   key 和秘密路徑都只顯示一部分，這是故意的。
4. **不是這樣怎麼辦**：
   - `錯誤（bad_request）：API key 必須以 sk-llop- 或 llmop_sk_ 開頭`：貼錯了，或貼的時候多了空白。重打一次。
   - `錯誤（bad_request）：API 連結必須是 https://（只有連到本機 127.0.0.1 時才可以用 http://）`：網址打錯，要 `https://` 開頭。
   - `錯誤（bad_request）：設定檔「tiny」已存在；換個名稱，或先 llmop client forget --profile tiny`：照它說的做。
   - 明文模式的對話內容，A 那邊的閘道和 Cloudflare 都看得到。介意的話請 A 給你「必須加密」的 key，改做步驟 B5。

### 步驟 B5：加密——用 key 和指紋建設定檔

1. **做什麼**：先在你的電腦產生自己的簽章金鑰（私鑰不會離開你的電腦），把公鑰交給 A；A 用它建一把「必須加密」的 key 給你，
   你再把 key、API 連結、指紋存成設定檔 `home`，並核對 A 的指紋。
2. **打什麼**：
   - 第一步：

     ```powershell
     llmop client prepare --profile home
     ```

     把印出的 `public_key: …` 那一串私下傳給 A，等 A 給你 key（A 的步驟 A10）。
     這把公鑰是**你的電腦當場產生的**，不是 A 給的；對應的私鑰留在你的電腦。再打一次同樣的指令會印出同一把（第一行變成 `Reusing …`）。
   - 拿到 key、API 連結、指紋之後（網址和指紋換成 A 給你的）：

     ```powershell
     llmop client add --profile home --api-link https://api.example.test/<secret-path>/v1 --fingerprint <22 個字元的指紋> --test
     ```

     它會問 key（畫面不會顯示），**按右鍵貼上** `sk-llop-…`，按 Enter：

     ```
     API key (hidden):
     ```

3. **會看到什麼**：`prepare` 印出：

   ```
   Created the signing key of profile 'home' (the private key never leaves this computer).
   public_key: <43 個字元>
   sig_key_id: …
   Send the public_key to the owner; they create your API key with it (encryption: required).
   ```

   `add` 印出：

   ```
   Saved profile 'home' (sk-llop-...xxxx)
   Decryptor fingerprint matches; pinned: <指紋>
   transport: e2e  status: ready  API link: https://api.example.test/…
   test reply: …
   ```

   `test reply` 後面是模型回的一句話（因為加了 `--test`）。
4. **不是這樣怎麼辦**：
   - `錯誤（trust）：指紋不符，可能被調包，沒有釘選`：**停下來，不要繼續**。用別的管道跟 A 重新核對指紋。
   - `錯誤（trust）：伺服器沒有公布這個指紋的金鑰（解密端沒上線、上線了但 0 個模型，或指紋打錯）；沒有釘選`：指紋打錯，或 A 沒開加密（步驟 A7）。
     也可能是 A 的解密端上線了但 **0 個模型**（步驟 A7），或你把別的東西（例如 `llmop_reg_…` 註冊碼）當成指紋。
     這時連結和 key **其實已經存好了**，問題排除後補上就好：`llmop client pin --profile home --fingerprint <指紋>`。
     **不要為了重來去 `llmop client forget`**：它會把你的簽章私鑰一起刪掉，之前交給 A 的 `public_key` 就作廢，
     要重新 `prepare`、請 A 把那把 key 換綁新的公鑰。
   - 再打一次 `add` 出現 `設定檔「home」已存在，但還沒完成…`：同上，用 `llmop client pin` 補指紋，不是 `forget`。
   - 再打一次 `add` 出現 `設定檔「home」已經存在，而且可用…`：設定檔早就好了，重跑 `add` 沒有用。
     如果是因為下面的 `bad_signature` 才想重來，照訊息請 A 換綁，**不要 `forget`**。
   - `錯誤（auth）：…`：key 不對、過期、被暫停或被撤銷。請 A 看那把 key 的狀態。
   - `錯誤（trust）：簽章公鑰與標頭的 sig_key_id 不符`、`錯誤（trust）：這把 API 金鑰還沒有登記簽章公鑰`，或其他簽章不對的 `錯誤（trust）`
     （出現在 `--test` 或之後的請求；代碼是 `bad_signature`）：A 建 key 時沒有貼你的 `public_key`，或貼的不是這台電腦這個設定檔**現在**的那一把
     （最常見：你 `forget` 過再 `prepare`，或 A 貼了舊的）。這時設定檔**已經存好、指紋也釘好了**，不要再跑 `add`、不要 `forget`。
     再打一次 `llmop client prepare --profile home`（已經有金鑰時只會印出現有那一把，不會換掉），把 `public_key` 交給 A，
     請 A 在那把 key 的「使用者的簽章公鑰」換綁，並核對「簽章金鑰 ID」等於你印的 `sig_key_id`。
     完整步驟見 [GETTING_STARTED_PLAIN.md 6.7](GETTING_STARTED_PLAIN.md#67-加密送出去回-bad_signature簽章公鑰對不上)。
   - `test reply:` 印「連上了，但模型這次沒回出字」：會先思考的模型把 `--test` 的回答上限（256 個 token）用光了，不算失敗；用步驟 B7 再問一次（`max_tokens` 給 8192 以上）。

### 步驟 B6：自我檢查

1. **做什麼**：檢查設定檔是否完整、連結和 key 是否有效、檔案只有你自己讀得到。明文設定檔不會送任何對話內容；
   加密設定檔最後會用你的簽章金鑰送一筆 1 個 token 的請求（內容只有 `ping`，花極少額度），確認 A 綁的簽章公鑰是對的。
2. **打什麼**（`tiny` 換成你的設定檔名稱，例如 `home`）：

   ```powershell
   llmop client self-check --profile tiny
   ```

3. **會看到什麼**：每項一行，`PASS` 是通過：

   ```
   PASS  檔案權限：config.json　只有本人
   PASS  設定檔完整
   PASS  API 連結連得到
   PASS  API key 有效（plain）　1 個模型
   ```

   加密的設定檔第一行會先說 `這一步會送出一個 1 token 的請求…`，然後多幾行：`檔案權限：signing_key.json`、`明文被拒（必須加密的 key）`、
   `沒有簽章的請求被拒`，最後一行是 `簽章請求（用這台電腦的簽章金鑰送 1 token）`，都要是 `PASS`
   （最後一行後面寫「模型沒回字…不是錯誤」也算通過）。不想花這一點額度就加 `--no-send`，但那樣就不知道 A 綁的簽章公鑰對不對。
4. **不是這樣怎麼辦**：
   - `FAIL  簽章請求…　這把 key 在管理頁綁的簽章公鑰，跟這台電腦的簽章金鑰不同（或還沒綁）…`：照步驟 B5 的 `bad_signature` 那一條請 A 換綁；
     訊息最後印的 `sig_key_id` 要跟 A 那邊這把 key 的「簽章金鑰 ID」一樣。
   - `FAIL  簽章請求…　quota: …`、`auth: …`、`offline: …` 這類：簽章沒測到（額度用完、key 不能用、解密端沒在線…），先照冒號後面的原因處理再跑一次。
   - `FAIL  檔案權限：…　還有其他人有權限：…`：加 `--fix` 再跑一次：`llmop client self-check --profile tiny --fix`。
   - `FAIL  API 連結連得到　連不上或連結已更換（向服務提供者拿新連結）`：A 的伺服器沒開，或連結換了（見步驟 B8）。
   - `FAIL  API key 有效（…）　auth: …`：key 被撤銷或過期，請 A 給你新的。

### 步驟 B7：試問一句

1. **做什麼**：寫一個小程式，用設定檔問一句話。
2. **打什麼**：

   ```powershell
   notepad ask.py
   ```

   記事本問「要建立新檔案嗎？」按「是」。貼上下面的內容（第 3 行的 `tiny` 換成你的設定檔名稱），按 Ctrl+S 存檔，關掉記事本：

   ```python
   from llmop.sdk import Client, SdkError

   try:
       with Client.from_profile("tiny") as client:
           reply = client.chat({"messages": [{"role": "user", "content": "用一句話介紹你自己"}]}, max_tokens=8192)
           print(reply["choices"][0]["message"]["content"])
   except SdkError as e:
       print(f"錯誤（{e.kind_hint}）：{e.message}")
   ```

   執行：

   ```powershell
   python ask.py
   ```

3. **會看到什麼**：等一下，印出模型的回答。（`max_tokens=8192` 是給會先思考的模型留空間；給太小，回答會是一片空白，
   見 [GETTING_STARTED_PLAIN.md 第 12 節](GETTING_STARTED_PLAIN.md#12-會先思考的模型thinkingreasoning)。）
4. **不是這樣怎麼辦**：

   | 看到 | 意思 | 怎麼辦 |
   |---|---|---|
   | 什麼都沒印（空白一行） | 會先思考的模型把 `max_tokens` 用光在思考上 | 把 `max_tokens` 再加大 |
   | `錯誤（trust）：簽章公鑰與標頭的 sig_key_id 不符`（加密） | A 那把 key 綁的簽章公鑰不是你現在這一把 | 照步驟 B5「不是這樣怎麼辦」的 `bad_signature` 那條請 A 換綁 |
   | `錯誤（link_changed）：API 連結已更換，請向服務提供者拿新連結（然後執行 llmop client set-link）` | A 換了 API 連結 | 做步驟 B8 |
   | `錯誤（offline）：…` | A 的伺服器沒開、通道斷了 | 請 A 確認 `llmop serve` 在跑 |
   | `錯誤（quota）：…` | 用量用完 | 等用量回來（A 的設定決定多久回來） |
   | `錯誤（auth）：…` | key 無效、過期或被撤銷 | 請 A 給你新的 key |
   | `錯誤（rate）：…` | 太頻繁或排隊太多 | 等一下再試 |
   | `錯誤（trust）：…` | 加密的信任問題 | **不要自己繞過**，跟 A 核對指紋 |
   | `ModuleNotFoundError: No module named 'llmop'` | 虛擬環境沒啟用 | 回到步驟 B2 |

### 步驟 B8：連結換了，換成新的

1. **做什麼**：A 換了 API 連結（快速通道重開、或連結外流換掉）時，把設定檔裡的連結換成新的。key 和指紋都不用動。
2. **打什麼**（網址換成 A 給你的新連結）：

   ```powershell
   llmop client set-link --profile tiny https://api.example.test/<new-secret-path>/v1
   ```

3. **會看到什麼**：

   ```
   已換成新的 API 連結：https://api.example.test/…
   ```

   **每一個設定檔都要換**（`llmop client profiles` 列出全部）。程式用 `.env` 填 OpenAI 相容的 Base URL 的，那一行改成新連結加 `/v1`；
   已經在跑的程式要**重開**才會讀到新的。完整清單見 [GETTING_STARTED_PLAIN.md 6.4](GETTING_STARTED_PLAIN.md#64-連結換了set-link)。
4. **不是這樣怎麼辦**：
   - 多一行 `（試連失敗：連結不通或伺服器沒在跑；已經存下，稍後再試）`：新連結已經存好了，只是現在連不上。A 的伺服器開了之後再試。
   - `錯誤（bad_request）：找不到設定檔「tiny」。…`：名字打錯，用 `llmop client profiles` 看有哪些。

---

## 常見問題

**A：朋友說網址打不開？**
快速通道的網址每次啟動都會變（重開 `llmop serve`、關掉再打開通道、cloudflared 斷線被自動重啟都算；秘密路徑不變）。換了之後要把新的 API 連結（管理頁「連線」頁，或 `llmop tunnel show-api`）重新給朋友，key 不用換。要固定網址，得用自己的網域建 Cloudflare 具名通道（named tunnel），見 README 的通道與更換 API 連結說明。

**A：很長的回答會失敗（524）？**
Cloudflare 大約 100 秒沒回應就會切斷。加密模式會自動改用輪詢，不受影響；明文模式請縮短 `max_tokens`。
會先思考的模型特別容易撞到（簡單問題也先想 1500–3500 個 token），建議走加密，見 [GETTING_STARTED_PLAIN.md 第 12 節](GETTING_STARTED_PLAIN.md#12-會先思考的模型thinkingreasoning)。

**A：管理頁跟教學長得不一樣、找不到「解密端」卡？**
你可能是 0.4.0a3 以前的舊版（舊版「連線」頁是「佇列與加密」卡）。`llmop --version` 或管理頁左下角看版本，照
[GETTING_STARTED_PLAIN.md 第 0 節](GETTING_STARTED_PLAIN.md#0-先確認版本舊版畫面跟這份對不上時看這裡) 先更新。

**A：可以把 LM Studio 或管理頁直接開到網路上嗎？**
**不行。** 只用 `llmop serve` 自己開的通道對外（它只通到 API）。LM Studio（1234）、Ollama（11434）、管理頁（8781）都不要對外，也不要改路由器或防火牆。`llmop audit exposure` 會幫你檢查。

**A：`data` 資料夾可以備份到雲端嗎？**
不要。裡面有資料庫和私鑰。換新版本時，把 `config.yaml` 和整個 `data` 資料夾複製到新資料夾就好。

**B：我的金鑰、key 存在哪？**
在 `$HOME\.llmop\client\<設定檔名稱>\`，只有你的 Windows 帳號讀得到。不要分享這個資料夾。不用了可以 `llmop client forget --profile <名稱>` 刪掉（這不會撤銷 A 那邊的 key；要撤銷請 A 做）。**注意：`forget` 會連加密用的簽章私鑰一起刪**；之後還要用同一把 key 的話，得重新 `llmop client prepare`，並請 A 把 key 換綁新的公鑰。

**B：可以接 ntu_easy_llm 或其他程式嗎？**
可以。ntu_easy_llm 的 `remote/api_key/llop` 來源只要寫設定檔名稱（`"llop_profile": "tiny"`），見 ntu_easy_llm 的教學。

---

## 全部做完了，接下來可以…

- **A**：讀 README 的「等級與用量」設定每個人的額度；在管理頁「連線」頁設定「API 連結自動更換」；讀 [docs/secure/DEPLOY.md](secure/DEPLOY.md) 學怎麼把解密端放在另一台電腦、怎麼換解密端金鑰。
- **B**：讀 [docs/SDK.md](SDK.md)，在自己的程式裡用 `Client`（列模型、非同步版 `AsyncClient`、錯誤種類）。
- **B**：用 ntu_easy_llm 把 llmop 跟其他來源（本地、API 金鑰）放進同一份設定檔，還能設定備援。
