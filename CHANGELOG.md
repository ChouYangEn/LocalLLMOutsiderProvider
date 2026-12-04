# Changelog

## Unreleased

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
