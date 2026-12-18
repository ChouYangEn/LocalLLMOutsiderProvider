# Changelog

## Unreleased

- **Ollama 的 context 設定終於有作用（聊天改走 Ollama 原生 `/api/chat`）**：Ollama 的 OpenAI 相容 `/v1` 不吃 `options.num_ctx`
  與 `keep_alive`，所以以前 `backends[].context_size` 沒有作用，每筆請求都用 Ollama 的預設 context（顯示卡 24 GB 以下多半 4096），
  超過就**靜默砍掉開頭**（agent 的系統提示通常 4–5K tokens，看起來就是「問沒幾句就爆掉」）。現在閘道把 Ollama 的聊天請求翻成
  `/api/chat`（串流、工具呼叫、思考內容、用量、錯誤都翻），用戶端看到的 OpenAI 相容 API 不變；Ollama 的思考內容照它 `/v1` 的
  欄位名 `reasoning` 回。`context_size` 每筆帶成 `options.num_ctx`，新的 `keep_alive`（例如 `"30m"`、`-1`）帶成 `keep_alive`；
  每筆的值一樣，Ollama 不會在請求之間重新載入模型，同一段開頭也能重用 KV cache。新設定：`backends[].keep_alive`、
  `backends[].native_chat`（預設 `true`；`false`＝回到舊的 `/v1`）；`context_size`、`keep_alive` 寫錯型別時啟動就報錯。
  範例設定（`llmop init` 用的）的 `context_size` 從 0 改成 16384，並說明顯示卡記憶體怎麼估。**已經在用的 `config.yaml` 不會自己改**：
  Ollama 後端 `context_size` 是 0 時啟動會印警告，請自己填一個數字。
- 用戶端不能再經由請求本文改 Ollama 的載入參數：`options` 只收取樣類（`temperature`、`top_p`、`top_k`、`seed`、`stop` 等），
  `num_ctx`、`num_gpu`、`num_predict` 與 `keep_alive` 只有管理者能設（`config.yaml` 或 `extra_body`）；`num_predict` 一律等於套過額度的
  `max_tokens`。以前走 `/v1` 時 Ollama 本來就不理這些欄位，所以實際行為沒有變少。
- `/v1/models` 對 Ollama 報的 `context_length` 改成閘道送的 `context_size`（不超過模型訓練長度）；管理頁「載入模型」對 Ollama 用同一個
  `num_ctx`／`keep_alive` 載入（以前第一筆請求會再載入一次）；內建解密端沿用閘道後端時也帶同樣的 `num_ctx`／`keep_alive`，
  解密端自己的 `config.json` 的 Ollama 後端可寫 `num_ctx`、`keep_alive`。`/v1/completions` 與 `/v1/embeddings` 仍走 Ollama 的 `/v1`。

- 文件：新增兩份交接文件，程式沒有改。`docs/INTEGRATION_GUIDE.md`（雙讀者：**管理者 runbook**——明文與加密各一條從零到上線的檢查清單、
  怎麼建 key、每位用戶端的交付順序與管道、故障對照、通道網址換了／換 key／監看／備份／升級；**整合者設計指南**——選介面、
  思考型模型的輸出上限與空白重試、明文 100 秒與逾時預設、沒有工具的來源不得假裝動作成功、`context_length`、`kind_hint` 與 HTTP 錯誤碼各該怎麼處理、
  備援與失敗處理、網址會變、健康檢查、上線前檢查表）與 `docs/FIELD_REPORT_2026-12.md`（第一輪真機整合照時間順序的紀錄：
  症狀 → 原因 → 怎麼解 → 之後怎麼改了，以及最後走通的設定一覽，全用假值）。README、`docs/GETTING_STARTED_PLAIN.md`、`docs/HANDOFF.md` 開頭加上連結。
- 文件補強（真機實測照文件走不通的地方）：新手文件 `docs/GETTING_STARTED_PLAIN.md` 新增第 0 節（怎麼看版本、0.4.0a3 以前與 0.4.0a4
  管理頁對照、三種安裝方式的更新指令）、5.8（舊版「上線的 worker 1 台」但 0 個模型）、6.7（`bad_signature`：簽章公鑰綁錯怎麼查、怎麼換綁）、
  五串字長相對照、連結換了用戶端要改的地方一覽、第 11 節（一台電腦同時當閘道／解密端／用戶端的測試順序）、第 12 節（思考型模型：`max_tokens`
  建議 8192 以上、空白回覆、明文 100 秒限制）；錯誤表補 `/v1/me` 對加密 key 的回應、`key_expired`。TUTORIAL、README、SDK、CLI 跟著補，
  SDK.md 第 6 節被段落切斷的表格修好。程式沒有改。
- **`llmop client self-check` 抓得到「簽章公鑰綁錯」**：加密設定檔最後多一項「簽章請求」，用這台電腦真的簽章金鑰、走跟 `chat()`
  同一條路送一筆 `max_tokens=1` 的請求（花極少額度；先印「這一步會送出一個 1 token 的請求」）。`bad_signature` 時直接說要請管理員在
  「API Keys」換綁 `llmop client prepare --profile <名稱>` 印的 `public_key`，並印出本機目前的 `sig_key_id`；額度、過期、連不上等其他錯誤照
  `kind_hint: code` 分類；模型回空白（`finish_reason=length`）也算通過。新增 `--no-send`＝只做唯讀檢查。明文設定檔不送。以前
  `/e2e/v1/models` 不驗簽章、self-check 又只用隨機金鑰測「沒簽章會被拒」，綁錯時全部 PASS，只有真的 `chat()` 才失敗。
  SDK 的公開介面不變：`Client.self_check(fix=False)` 仍是唯讀。
- **再跑一次 `add` 碰到已經 `ready` 的設定檔**（例如 `add --test` 在簽章那步失敗）：`profile_exists` 的訊息改成先說「已經存在，而且可用」，
  `bad_signature` 要請管理員換綁（`prepare` 不會換掉金鑰）、要另建就換名稱，真的要重來才 `llmop client forget --yes --profile <名稱>`，
  並明說它會刪簽章私鑰、交出去的公鑰作廢。以前這時也建議 `forget`。`incomplete` 的訊息（建議 `pin`）不變。
- 管理頁「使用者的簽章公鑰」貼了 22 個字元時，提示改成「解密端指紋或簽章金鑰 ID」（`sig_key_id` 也是 22 個字元，以前只說指紋）。

## 0.4.0a4（預發布）

- **GitHub 帳號改名**：文件的安裝連結、`pyproject.toml` 的 Homepage 與 authors、LICENSE 的署名改用新帳號名 `ChouYangEn`
  （舊帳號名只靠 GitHub 轉址，被別人註冊就會失效）。新增 `tests/test_github_owner.py`，追蹤中的檔案不准再把舊帳號名當 repo owner。
- 文件裡的專案名稱統一寫 `llmop`（以前有幾處寫 LLOP）；API key 前綴 `sk-llop-` 等識別碼不變。
- 文件的安裝連結、免安裝版檔名與版本示意改成 0.4.0a4。

- **worker 改名為「解密端（decryptor）」**（使用者看得到的一切：CLI、啟動畫面、管理頁、錯誤訊息、文件）。名稱集中在
  `src/llmop/terms.py`。相容：`llmop worker …` 仍可用（多印一行已改名）、`roles` 的 `worker` 與 `decryptor` 都收、
  `serve --worker` 仍可用（新名 `--decryptor`）、協定與 `/worker/ws`、資料夾 `$LLMOP_HOME/worker/`、admin API 的 `/workers` 不變。
  **退回舊版時**：舊版看不懂 `roles` 裡的 `decryptor` 與解密端 `config.json` 的 `"backends": "gateway"`，要改回 `worker` 與後端陣列。
- **同一台電腦的解密端預設內建**：`llmop init`（有 `[secure]` 時）把 `roles` 設成 `[gateway, decryptor]`、建好金鑰並印出指紋，
  加密 key 不用另外開程式、不用註冊碼（`--no-decryptor` 可不要）。舊安裝在管理頁「連線 → 解密端」一鍵開啟。
- **設定對齊**：解密端 `config.json` 的 `backends` 可以寫 `"gateway"`＝沿用 `config.yaml` 的後端（LM Studio／vLLM／llama.cpp
  對應 `openai`，仍只准本機迴圈位址）；`llmop decryptor init` 找得到 `config.yaml` 就這樣寫，另有 `--backend-type`、`--backend-url`、
  `--gateway-url`、`--follow-gateway`（別台電腦不用開記事本）。舊版 init 寫死、沒人改過的 Ollama 預設在 `config.yaml` 指到別處時
  自動沿用。
- **內建解密端自動重新載入**：`config.yaml`（後端、`roles`）、它的 `config.json` 或金鑰改了就重啟它，不必重開 `llmop serve`。
- **大聲警告**：解密端公布 0 個模型、跟閘道接不同的模型軟體、有「必須加密」的 key 卻沒有解密端上線、`config.yaml` 的 `model`
  不在解密端的模型裡——啟動視窗印 WARNING，管理頁紅字並附一鍵修正。獨立的 `llmop decryptor run` 公布 0 個模型時也印 WARNING。
- **管理頁**：「連線」頁新增解密端卡（開關、在線與模型、指紋複製、後端來源、設定檔位置、一鍵修正）、對外網址複製後
  網址一換就紅字提醒（快速通道每次重開會換主機名稱）、要重開才生效的設定（連接埠、資料夾）提醒、設定檔卡、模型旁顯示 context；
  建「必須加密」的 key 時說明簽章公鑰從哪來、貼錯當場說貼成什麼、沒有解密端上線先警告；「設定 › Workers」改名「解密端」。
  admin API：`GET/POST /admin/api/decryptor`、`POST /admin/api/tunnel/link-copied`、`status` 多 `decryptor`、`tunnel.link`、
  `backend.contexts`、`config.restart_needed`，`settings` 多 `decryptor_config_path`（[docs/ADMIN_API.md](docs/ADMIN_API.md)）。
- **`/v1/models` 帶 LM Studio 目前載入的 `context_length`**（問 LM Studio 原生的 `/api/v1/models`，退回 `/api/v0/models`；
  只填載入的長度、逾時 2 秒、失敗不影響列模型、快取 30 秒）。加密入口的模型清單還沒有（要擴充協定，待決定）。
- 啟動畫面：快速通道拿到網址時說明主機名稱每次會換、秘密路徑不變；指紋那行改成 `Fingerprint:`。
- 文件：設計說明 `docs/design/20261204-decryptor-config-and-ui.md`；新手文件第 5 節改寫（同機通常什麼都不用做、0 個模型怎麼修、
  別台電腦一行設定、設定去哪改要不要重開）；TUTORIAL A7、CLI、README、SDK、HANDOFF、ADMIN_API 跟著改；`docs/secure/*` 加名詞說明。
- 測試：全部測試的 `LLMOP_HOME` 改指到暫存資料夾，不會碰到真的 `~/.llmop`。

- SDK：`llmop client add` 遇到 `profile_exists` 時依設定檔狀態給補救。設定檔是 incomplete（上一次 `add` 在核對指紋時失敗，
  連結和 key 已存下）時，建議 `llmop client pin --profile <名稱> --fingerprint <指紋>`，並提醒 `forget` 會連簽章私鑰一起刪、
  之前交給管理員的公鑰會作廢；已完成的設定檔才建議換名稱或 `forget`。以前一律叫人 `forget`。
- SDK：`llmop client add --test` 的測試請求回答上限從 16 改成 256（思考型模型 16 會回空白）；回覆空白時印
  「連上了，但模型這次沒回出字（思考型模型常見，不是錯誤）」，不判失敗。
- 管理頁／admin API 貼錯簽章公鑰、`llmop create-key --encryption required` 沒給 `--sig-key` 時，錯誤訊息改指
  `llmop client prepare`（以前叫人跑 v0.2 的 `keygen`）。README／CLI.md 把 `keygen` 標成 v0.2 舊用法。
- 文件：README 的免安裝版檔名改成 `llmop-<版本>-windows-x64-portable.zip`（以前寫 0.2.0），測試改成防止再留舊版號；
  `docs/secure/DEPLOY.md` 檔頭標明是 v0.2 的過時流程、指向人話總覽與教學，「重新發出註冊碼」旁加註 v0.4 的實際做法；
  `docs/TUTORIAL.md` 的示意網址改成 `api.example.test/<secret-path>`；`docs/HANDOFF.md` 新增「已知缺口」
  （`create-key` 不能設到期、註冊碼沒有重新發出的入口）。
- 文件：新增 `docs/GETTING_STARTED_PLAIN.md`（先看這份）——用人話說明角色（管理員／worker／用戶端／模型後端）、
  名詞對照（API 連結、API key、註冊碼、worker 指紋、簽章公鑰；註冊碼≠指紋≠簽章公鑰）、明文與加密怎麼選、
  管理員／worker／用戶端三篇的完整步驟、worker 設定檔怎麼把後端改成 LM Studio、逐步勾選清單、常見錯誤對照表、
  2026-12 真機實測的已知行為。README 與 `docs/TUTORIAL.md` 開頭連到它；TUTORIAL 修正幾處與程式不符的訊息，
  並補上「`add` 指紋沒對上時用 `pin` 補、不要 `forget`（會連簽章私鑰一起刪）」。只改文件，程式不變。

## 0.4.0a3（預發布）

- Docker：下載 cloudflared 失敗會重試，並確認下載的執行檔能跑（CI 的 docker job 曾因對方暫時回 502 失敗）。
- SDK 錯誤分類：403 `key_disabled`（管理員暫停了 key）判成 `auth`（以前只看狀態碼，變成 `bad_request`）；
  429 `tokens_limit_exceeded` 明確判成 `rate`（帶 `retry_after`）。沒有新增 `kind_hint`，公開介面不變。
- SDK 的錯誤訊息不再叫人「重新 enroll」：改指向 `llmop client prepare` → 管理員建 key → `llmop client add`，
  或 `llmop client add-plain`。
- 文件：`docs/SDK.md` 第 4 節補上每把 key 限制的錯誤碼、明文與加密路徑的差別、`x-ratelimit-*` 標頭
  （`SdkError` 只帶 `Retry-After`）；交接文件與待測清單更新到 v0.4 的流程。

## 0.4.0a2（預發布）

- 每把 API key 可選的「可用模型」清單（`models`；空＝全部，預設）。管理頁 API 金鑰的編輯列與建立視窗（後端模型可點選加入）、
  `llmop create-key/set-key --models a,b`、admin API `models` 欄位。資料庫自動遷移，舊 key 一律＝全部模型、行為不變。
- `GET /v1/models`、`GET /v1/models/{id}`、`GET /e2e/v1/models` 只列這把 key 能用的模型（與後端實際有的取交集；
  `config.model` 固定單一模型時只列那一個、且要 key 允許）。列模型不扣 token，但算進 `requests_per_minute`；
  回應加 `Cache-Control: private, max-age=30`。
- 直通模式（`model: ""`）：請求不允許的模型 → 404 `model_not_found`（在扣額度之前）；沒帶 `model` → 用 key 清單的第一個。
  固定單一模型模式行為不變（清單不含 `config.model` 的 key 會得到 404）。
- 不變：key 格式、驗證、既有端點的回應形狀、SDK 公開介面。

## 0.4.0a1（預發布）

- 單一管理員：沒有使用者帳號；一個 `llmop serve`（Windows：一個 `Start.bat`）同時開管理頁＋本機 `/v1`
  （`listeners.local`）與公開 API（`listeners.public`，tunnel 只指向這裡，一律要 API 金鑰）。
- 管理頁改版（連線、API 金鑰、用量儀表板、設定四頁，淺色／深色主題），只透過 `docs/ADMIN_API.md` 的 JSON API。
- 每把金鑰的等級與自訂限制（輸入／輸出 token、每分鐘請求數、並行數），滾動視窗與冷卻倒數。
- Tunnel 在管理頁（或 `llmop tunnel on|off`）隨時開關，選擇會記住。

## 0.3.0a4（2026-11-23，預發布）

- `llmop serve` 的啟動畫面不再印完整的 API 連結：只印遮罩版（主機名＋秘密路徑前 3 個字＋`…`，例如
  `https://<api 主機>/k7Q…/v1`），下一行提示 `Full link : llmop tunnel show-api`。API 通道拿到網址時印的那一行也一樣。
  主控台的輸出常被存成紀錄檔（例如 `serve.log`），秘密路徑不再留在裡面。`llmop tunnel show-api`、`rotate-api` 照舊印完整連結。
- 啟動畫面不再印本機免金鑰 `/v1` 那一行（入口照樣在；節點與 v0.1 單一入口模式都是）。本機控制台、帳號網站、通道主機名、
  設定檔位置、怎麼停止照舊。
- 節點的帳號網站通道（`ui`）橫幅不再印 `API base : <網址>/v1`：帳號網站本來就沒有 `/v1`。v0.1 單一通道照舊。
- 新增 `llmop.apilink.mask_api_link()` 與 `ApiLink.masked_url()`；測試確認啟動畫面、通道回呼與紀錄都不含秘密路徑。

## 0.3.0a3（2026-11-23，預發布）

- `llmop` 指令在不能顯示中文的主控台（例如英文版 Windows 的 cp1252）印出替代字，不再當掉（`keygen` 以前會失敗）。
- 測試：client CLI 的子程序固定用 UTF-8，Windows CI 恢復全綠。

## 0.3.0a2（2026-11-23，預發布）

- SDK：API 連結結尾的 `/v1` 會自動去掉（OpenAI 相容工具習慣這樣寫；以前會變成 `/v1/v1/models`，真機實測踩到）。

## 0.3.0a1（2026-11-23，預發布）

### 新增
- **用戶端 SDK `llmop.sdk`**（[docs/SDK.md](docs/SDK.md)）：同步 `Client`＋`AsyncClient`、多個設定檔
  （`$LLMOP_HOME/client/<名稱>/`）、`chat()` 回 OpenAI chat.completion、`models()`、`me()`；
  transport `plain`／`e2e`／`auto`；e2e 沿用既有的 HPKE＋Ed25519。
- 錯誤一律 `SdkError(code, message, status, retry_after, kind_hint)`，kind_hint 分 quota、auth、rate、link_changed、
  offline、timeout、trust、bad_request、server、unknown。
- `llmop client` 新子指令：`enroll`（帳號密碼建 key、本機產生金鑰對只上傳公鑰、核對並釘選 worker 指紋）、`add-plain`、
  `profiles`、`set-link`、`pin`、`unpin`、`self-check`、`revoke`、`forget`。密碼與 key 只從終端機提示輸入。
- API 連結固定、不自動探索：秘密路徑回 404 時回 `link_changed`（「API 連結已更換，請向服務提供者拿新連結」），
  `set-link` 換新連結。
- 設定檔與私鑰檔收緊成只有本人：POSIX 0600／0700；Windows 用 icacls 移除繼承、只給目前使用者的 SID。

### 變更
- **套件拆分**：伺服器的相依（fastapi、uvicorn、PyYAML、tzdata）移到 `[server]`；新增 `[sdk]`（httpx＋cryptography）。
  伺服器安裝改成 `pip install "localllm-outsider-provider[server,secure]"`；免安裝版、`Setup.bat`、Dockerfile 已跟著改。
  `[dev]` 自帶 `[server]`。沒裝 `[server]` 時 `llmop serve` 印一行安裝提示。
- `import llmop.sdk` 不載入 fastapi、uvicorn、aiohttp；`llmop client` 的 v0.2 子指令（keygen、proxy、chat、models）
  只在執行時才載入 aiohttp。

### 不變
- v0.2 的單一設定檔 `$LLMOP_HOME/client/config.json` 當成 `default` 設定檔照讀；`llmop client proxy` 照舊可用。
- 伺服器端的 API、協定、資料庫都沒有改。

## 0.2.0

v0.2 的內容見 [docs/HANDOFF.md](docs/HANDOFF.md)。
