# HumanTestList（人要親手做的）

## 待測

- [ ] 2026-11-19 · v0.2.0 Windows 真機實測（本機、LM Studio context、對外公開、加密）· 照 [docs/HumanTestList.md](docs/HumanTestList.md) 逐項做 · 每項回報通過／失敗＋遮掉 key 的 log
- [ ] 2026-11-23 · SDK 經真的通道連線（另一台電腦，只裝 `[sdk]`）· `llmop client prepare --profile home` → 把公鑰交給管理員，在管理頁建「必須加密」的 key → `llmop client add --profile home --api-link <API 連結> --fingerprint <指紋> --test` → `llmop client self-check --profile home` → 伺服器 `llmop tunnel rotate-api` 後 SDK 回「API 連結已更換」、`llmop client set-link` 後恢復 · add 印「Worker fingerprint matches; pinned: …」與測試回覆；self-check 全 PASS；換連結前後行為如上
- [ ] 2026-11-23 · SDK 在 Windows 上收緊私鑰檔權限 · 在檔案總管對 `%USERPROFILE%\.llmop\client\home\signing_key.json` 按右鍵 → 內容 → 安全性 · 只看到自己的帳號（沒有 Users、Authenticated Users）
- [ ] 2026-11-19 · 發佈前決定「AI預設」決策（D2、D6、D9、D15、D20～D26）· 看 docs/plan/MERGE_PLAN.md 第 10 節 · 沒意見就照預設
- [ ] 2026-11-23 · v0.3 兩台電腦真機驗證（A＝有模型的伺服器、B＝用 SDK／EasyLLM 的電腦）· 照 [docs/handoff/20261123-v0.3-real-machine.md](docs/handoff/20261123-v0.3-real-machine.md) 第 2、3 節逐步做 · 每一步「成功」那行都對得上，驗證清單全勾
- [ ] 2026-11-23 · 本機控制台「載入模型」按鈕（Ollama、LM Studio 各一次）· 管理員登入 →「LLM 後端」→ 列出模型 → 選未載入的 →「載入模型」· 出現「已載入：…（N 秒）」，再列一次時標「已載入」；vLLM 顯示「啟動時就決定模型」
- [ ] 2026-11-23 · `llmop audit` 在真的通道上 · 有模型的那台跑 `llmop audit exposure --public --with-key` 與 `llmop audit canary --scan serve.log` · 最後一行都是 `OK`；測試 key 都已撤銷、serve.log 刪掉
- [ ] 2026-11-23 · `llmop serve` 啟動畫面只印遮罩版 API 連結（0.3.0a4）· 有模型的那台 `llmop serve --tunnel 2>&1 | Tee-Object serve.log`，等 API 通道出現網址；另一個視窗 `llmop tunnel show-api`，把主機名後面那段秘密路徑在 serve.log 裡搜尋（`Select-String -SimpleMatch`）· 畫面上 API link 是 `https://<主機>/xxx…/v1`、下一行 `Full link : llmop tunnel show-api`、沒有本機 `/v1` 那行；秘密路徑在 serve.log 找不到；測完刪 serve.log
- [ ] 2026-11-23 · 新手教學能照著走完 · 找一台新電腦，照 docs/TUTORIAL.md 從頭走一遍（A 段免安裝版與 Python 版各一次、B 段明文與加密各一次），記下畫面跟教學寫的不一樣的地方 · 每一步「會看到什麼」都對得上；對不上的記下實際畫面（遮掉 key、密碼、秘密路徑）交回改教學；特別看 A8 啟動畫面各行出現的順序、A5 winget 第一次問條款的樣子
- [ ] 2026-12-04 · `add` 指紋失敗後照新訊息補救、`--test` 接思考型模型 · worker 先不開，用戶端 `llmop client add --profile home --api-link <API 連結> --fingerprint <指紋> --test`（會失敗）→ 再跑一次同一行，看訊息 → 開 worker 後照訊息跑 `llmop client pin --profile home --fingerprint <指紋>` → `llmop client self-check --profile home`；模型換成會先思考的（例如 qwen3 系列）再 `add --test` 一次 · 第二次 `add` 的訊息叫你用 `pin`、說不要 `forget`；pin 後 self-check 全 PASS、`signing_key.json` 還在；思考型模型時 `test reply:` 是模型回的字，或印「連上了，但模型這次沒回出字」，不是錯誤
- [ ] 2026-12-04 · 新安裝：同一台電腦加密不用另開程式（LM Studio，埠號不是預設）· 新資料夾 `llmop init --backend-type lmstudio --backend-url http://127.0.0.1:<埠號> --model <模型>` → `llmop serve --open` → 管理頁「連線」看「解密端」卡 · init 最後印 `decryptor : built in` 與 `fingerprint:`；啟動框有 `Decryptor  : built in (follows config.yaml)`；卡片「上線」、公布的模型列出 LM Studio 的模型（不是 0）、指紋可複製；用戶端 `llmop client add … --fingerprint <指紋> --test` 成功
- [ ] 2026-12-04 · 舊安裝升級：解密端 config.json 還是舊的 Ollama 預設、閘道接 LM Studio · 不改任何檔案直接用新版 `llmop serve` · 啟動畫面印「its config.json still has the old default (Ollama on 11434); following config.yaml's backend」；卡片後端顯示 LM Studio、模型不是 0；若 `roles` 沒有 decryptor，打開卡片開關後幾秒內上線，`config.yaml` 的 `roles` 變成 `[gateway, decryptor]`、註解還在
- [ ] 2026-12-04 · 0 個模型的警告與一鍵修正 · 解密端 config.json 的 backends 手動改成 `[{"kind":"ollama","base_url":"http://127.0.0.1:11434"}]`（沒開 Ollama）、存檔 · 幾秒內啟動視窗印 `WARNING: decryptor 'this computer' is online but announces 0 models…`，管理頁最上面紅字；按「改成沿用閘道的後端」後紅字消失、模型回來，不用重開
- [ ] 2026-12-04 · 管理頁改後端，加密路線跟著改 · 「設定 › 後端與模型」把 LM Studio 換成 Ollama（或反過來）存檔 · 啟動視窗印 `built-in decryptor reloaded (…)`；解密端卡的後端跟著變；不用重開
- [ ] 2026-12-04 · 快速通道網址換了的提示 · 開通道 → 「連線」按複製 API 連結 → 關掉 `llmop serve` 再開、再開通道 · 新的主機名稱不同、秘密路徑相同；管理頁最上面紅字「對外網址換了，之前給出去的已經失效」；再按一次複製後紅字消失；用戶端 `llmop client set-link` 後恢復
- [ ] 2026-12-04 · `/v1/models` 的 context_length 是 LM Studio 載入的值 · LM Studio 用某個 context（例如 32768）載入模型 → `curl -H "Authorization: Bearer <key>" <API 連結>/v1/models` · 那個模型帶 `"context_length": 32768`（跟 LM Studio 畫面一致，不是模型最大值）；LM Studio 卸載模型後 30 秒內再問，欄位消失；管理頁「LLM 後端」卡的模型旁顯示同一個數字
- [ ] 2026-12-04 · 建「必須加密」的 key 的提示 · 管理頁「API Keys」→ 建立 → 選「必須加密」；分別貼一串 `llmop_reg_…`、一串 22 個字元的指紋、正確的 43 字元公鑰 · 前兩種當場指出貼成什麼、不送出；解密端關掉時顯示「目前沒有解密端上線」警告；建好後視窗列出 API 連結、指紋與用戶端要執行的指令
- [ ] 2026-12-04 · 【待實測】加密端到端：`e2e` 設定檔 `models()` 與 `chat()` 成功（key 綁對簽章公鑰之後）· 一台電腦同時當閘道、解密端、用戶端，照 [docs/GETTING_STARTED_PLAIN.md](docs/GETTING_STARTED_PLAIN.md) 第 11 節第 6～8c 步：`llmop client prepare --profile e2e` → 管理頁建「必須加密」key、貼 `public_key` → 展開那把 key 核對「簽章金鑰 ID」＝`sig_key_id` → `llmop client add --profile e2e --api-link <API 連結> --fingerprint <指紋> --test` → 第 8c 步的程式（`max_tokens=8192`）· `models()` 列出至少一個模型；`chat()` 印出回答、沒有 `bad_signature`；思考型模型超過 100 秒也不會被切斷；回報時遮掉 key、秘密路徑
- [ ] 2026-12-04 · 新手文件第 0 節的更新步驟（從 0.4.0a3 升到 0.4.0a4）· 免安裝版：新資料夾解壓、複製 `config.yaml` 與整個 `data`；Python 版：`pip install --upgrade` 那一行；git 版：`git pull` 後 `pip install -e ".[server,secure]"`；三種都重開 `llmop serve` · `llmop --version` 是 `0.4.0a4`；管理頁左下角顯示 `llmop 0.4.0a4`、「連線」頁出現「解密端」卡；解密端指紋跟更新前一樣、用戶端什麼都不用改
- [ ] 2026-12-04 · 別台電腦的解密端一行設定 · B 電腦 `llmop decryptor init --backend-type lmstudio --backend-url http://127.0.0.1:<埠號> --gateway-url wss://<API 連結>/worker/ws` → `llmop decryptor run --reg-token <註冊碼>` · 不用開記事本；連上後模型數不是 0；`llmop worker show-key` 仍可用並多印一行「已改名」

## 測過了

（尚無）
