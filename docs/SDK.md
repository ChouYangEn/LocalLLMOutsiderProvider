# llmop 用戶端 SDK（`llmop.sdk`，v0.4）

讓**別的程式**跟一台 llmop 伺服器講話：經 Cloudflare 通道、帶 API key、可選端對端加密（e2e）。
SDK 只需要 `httpx` 與 `cryptography`，`import llmop.sdk` 不會載入 fastapi、uvicorn、aiohttp。

本文的網址與 key 全是假的：API 連結
`https://api.example.test/<秘密路徑>`、key `sk-llop-xxxx…`。

## 1. 安裝

```bash
pip install "localllm-outsider-provider[sdk] @ https://github.com/ChouYangEn/LocalLLMOutsiderProvider/releases/download/v0.4.0a4/localllm_outsider_provider-0.4.0a4-py3-none-any.whl"
```

這個套件不在 PyPI 上，所以一定要寫 GitHub Release 的 wheel 網址（只寫套件名會裝不到）。
從下載好的 wheel 檔安裝時寫成 `pip install "<wheel 檔>[sdk]"`。伺服器那台另外要 `[server,secure]`（見 README）。

## 2. 建立設定檔（在使用者自己的電腦、終端機）

v0.4 沒有使用者帳號：API key 由**服務提供者（管理員）在管理頁**建立，再把 API 連結與 key 交給使用者；
加密時還要解密端指紋（22 個字元的 `key_id`，服務提供者用 `llmop decryptor show-key` 或管理頁的解密端區看），
**用閘道以外的管道**（當面、訊息）交給使用者。

### 2.1 加密（建議）：`prepare` → 管理員建 key → `add`

```bash
llmop client prepare --profile home
```

在這台電腦產生 Ed25519 簽章金鑰對（已有就沿用：第一行印 `Reusing the signing key …`、`prepare_key()` 回傳的 `created` 是 `False`，
**不會換掉**，所以可以隨時再跑一次看「現在是哪一把」），印出 `public_key`（43 字元）與 `sig_key_id`（22 字元）。**私鑰不離開這台電腦。**
把 `public_key` 交給服務提供者；他在管理頁建立 key，「加密」選「必須加密」（`encryption: required`）並貼上公鑰，
再把 API 連結與 key 交回來。然後：

```bash
llmop client add --profile home --api-link https://api.example.test/<秘密路徑> --fingerprint <22 字元指紋> --test
```

key 在終端機提示輸入（不回顯，不收命令列參數）。這個指令：

1. 存下 API 連結與 key（設定檔先標 `incomplete`）。沒有先 `prepare` 會停下來（`profile_incomplete`）。
2. 到 `<API 連結>/e2e/v1/models` 找指紋相符的解密端公鑰，**用公鑰重新算一次指紋**，對上了才釘選。
   對不上就停下來（`SdkError(kind_hint="trust")`），設定檔維持 `incomplete`；
   跟服務提供者核對後用 `llmop client pin --profile home --fingerprint <指紋>` 補上（成功印 `已釘選：<指紋>（模型：…）`，
   `llmop client profiles` 那一行變成 `e2e` `ready`）。**不要用 `forget` 重來**：它會連簽章私鑰一起刪，交給服務提供者的公鑰就作廢。
3. `--test` 會送一句「ping」確認通了（回答上限 256；思考型模型可能回空白，不算失敗）。這一步才第一次用到簽章：
   印 `bad_signature`（`簽章公鑰與標頭的 sig_key_id 不符`）時，設定檔已經存好、釘好，只是服務提供者那把 key 綁的公鑰不是這一把，
   見下面第 4 節的 `bad_signature`。

`--encryption optional`：key 也可以走明文。舊的 `enroll`（帳號密碼）已移除，呼叫會得到說明改用 prepare／add 的 `SdkError`。

### 2.2 明文：`add-plain`

任何「加密：可選」的 key，只走明文：

```bash
llmop client add-plain --profile tiny --api-link https://api.example.test/<秘密路徑>
```

key 在終端機提示輸入。明文模式的內容，閘道與 Cloudflare 都看得到。

### 2.3 設定檔放在哪

| 檔案 | 內容 |
|---|---|
| `$LLMOP_HOME/client/<名稱>/config.json` | API 連結、API key、傳輸方式、釘選的解密端公鑰 |
| `$LLMOP_HOME/client/<名稱>/signing_key.json` | 簽章私鑰（只有加密設定檔才有） |

`$LLMOP_HOME` 預設是家目錄下的 `.llmop`（Windows 是 `%USERPROFILE%\.llmop`）。v0.2 的單一設定檔
`$LLMOP_HOME/client/config.json` 當成名稱 `default` 的設定檔照讀，不搬檔；對它的修改只寫舊格式的欄位，
舊的 `llmop client proxy` 照樣能用。

## 3. 在程式裡用

```python
from llmop.sdk import Client, SdkError

with Client.from_profile("home") as client:
    reply = client.chat({"messages": [{"role": "user", "content": "你好"}]}, max_tokens=8192)
    print(reply["choices"][0]["message"]["content"])      # OpenAI 的 chat.completion
    print([m.id for m in client.models()])
    print(client.me())                                     # 設定檔與帳號資訊（秘密路徑、key 都遮掉）
```

- `max_tokens`：不給就用設定檔的預設值（4096；`add-plain --max-tokens N` 可改明文設定檔的預設）。**會先思考的模型簡單問題也常先想
  1500–3500 個 token**，4096 常不夠、會回空白；建議 8192 以上。服務提供者的等級設了「單次回覆的輸出上限」時會被壓到那個值。
  明文不串流，大約 100 秒會被 Cloudflare 切斷（524），長回答走加密（細節見 [GETTING_STARTED_PLAIN.md 第 12 節](GETTING_STARTED_PLAIN.md#12-會先思考的模型thinkingreasoning)）。
- `transport`：設定檔預設 `auto`＝有簽章金鑰而且有釘選的解密端就走 `e2e`，否則 `plain`；`chat(..., transport="plain")` 可以強制。
- `model`：加密模式不給（或給 `any`）就用第一個已釘選解密端的模型；明文模式由伺服器決定（llmop 是單一模型）。
- 不支援串流：`stream: true` 會被拒。加密模式自動用 202＋輪詢，避開 Cloudflare 約 100 秒的 524。
- `on_queue=lambda q: ...`：加密模式排隊時收到 `{"position": 3, "eta": 40}`。
- async 程式用 `AsyncClient.from_profile(...)`，方法同名、都是 `await`（內部把同步版丟到執行緒）。

## 4. 錯誤

所有錯誤都是 `SdkError(code, message, status, retry_after, kind_hint)`：

| kind_hint | 什麼時候 | 例 |
|---|---|---|
| `quota` | 額度用完 | 429 `insufficient_quota`、401 `key_exhausted`、e2e 429 `quota_exceeded`（帶 `retry_after`） |
| `auth` | key 無效、過期、撤銷；key 被管理員暫停 | 401、403 `key_disabled` |
| `rate` | 太頻繁、排隊太多、這把 key 這個時段的 token 用完 | 429 `rate_limit_exceeded`、`tokens_limit_exceeded`、`queue_wait`（帶 `retry_after`） |
| `link_changed` | API 連結的秘密路徑回 404 | 訊息「API 連結已更換，請向服務提供者拿新連結」 |
| `offline` | 連不上、通道沒在跑（Cloudflare 530）、解密端斷線 | |
| `timeout` | 逾時（Cloudflare 524、閘道 504、整體期限） | |
| `trust` | 指紋不符、簽章不對、解不開回覆、沒有釘選 | |
| `bad_request` | 請求或設定有問題（含「這把 key 只能加密使用」 `encryption_required`） | 400、403、404 |
| `server` | 伺服器那邊的錯 | 5xx、`queue_full` |
| `unknown` | 其他 | |

`trust` 是安全問題，呼叫端不應該自動換到別的來源後默默繼續。

**`bad_signature`（`trust`）最常見的原因不是攻擊，是簽章公鑰綁錯**：訊息 `簽章公鑰與標頭的 sig_key_id 不符`＝服務提供者在這把 key 上綁的公鑰，
不是這個設定檔現在的簽章金鑰（`forget` 後重新 `prepare` 過、貼了舊的、換了電腦）；`這把 API 金鑰還沒有登記簽章公鑰`＝根本沒綁。
`models()` 不檢查簽章，所以會照常成功，只有 `chat()` 失敗；程式裡的 `self_check()` 是唯讀的，也抓不到，
命令列的 `llmop client self-check` 會（多送一筆 1 token 的簽章請求，見第 6 節）。修法：`prepare_key(profile)`（不會換掉現有的）
取得 `public_key`，請服務提供者換綁（管理頁那把 key 的「使用者的簽章公鑰」，或 `PATCH /admin/api/keys/{id}` 的 `sig_public_key`），
並核對管理頁的「簽章金鑰 ID」等於你的 `sig_key_id`。設定檔不用動。步驟見 [GETTING_STARTED_PLAIN.md 6.7](GETTING_STARTED_PLAIN.md#67-加密送出去回-bad_signature簽章公鑰對不上)。

**檢查 key 還有沒有效，不花額度**：`client.me()`（＝`GET <API 連結>/v1/me`）。明文 key 回 `account`（等級、上限、剩餘量、`expires_at`）；
「必須加密」的 key 有效時 `account` 是 `None`、`account_error` 是 `"encryption_required"`（伺服器回 403 `This API key only works through the encrypted relay (/e2e/v1).`）；
過期、撤銷、打錯的 key 不管哪一種都丟 `SdkError`（`key_expired`／`key_revoked`／`invalid_api_key`，`auth`）。加密入口本身只回籠統的 `unauthorized`，要分辨原因用這個。

**錯誤碼優先於 HTTP 狀態**：有認得的 `code` 就照上表分類，沒有才看狀態（401→`auth`、429→`rate`、其他 4xx→`bad_request`、
5xx→`server`）。所以同樣是 403，`key_disabled` 是 `auth`，`encryption_required` 是 `bad_request`。

**每把 key 的限制**（管理員在管理頁設，見 ADMIN_API.md）會回這幾個碼：

| 碼 | HTTP | kind_hint | 意思 | 怎麼辦 |
|---|---|---|---|---|
| `key_disabled` | 403 | `auth` | 管理員暫停了這把 key（可以再啟用，跟撤銷不同） | 請聯絡管理員；重試沒用 |
| `rate_limit_exceeded` | 429 | `rate` | 每分鐘或每個時段的請求數到了 | 等 `retry_after` 秒再試 |
| `tokens_limit_exceeded` | 429 | `rate` | 這個時段的輸入或輸出 token 數到了；時段滾過去就恢復 | 等 `retry_after` 秒再試（可能是幾十分鐘） |

上表是明文 `/v1` 的碼。加密 `/e2e/v1` 用同一套限制，但碼比較粗（伺服器那邊的現況，SDK 照碼分類）：
暫停的 key 回 `unauthorized`（`auth`），請求數與 token 數到了都回 429 `quota_exceeded`（`quota`，一樣帶 `retry_after`）。
所以用 `kind_hint` 決定要不要換來源時，`quota` 且有 `retry_after` 的，等一下也會恢復。

**回應標頭**：伺服器在明文 `/v1` 的回應會帶 OpenAI 風格的 `x-ratelimit-limit-requests`、`x-ratelimit-remaining-requests`、
`x-ratelimit-limit-tokens`、`x-ratelimit-remaining-tokens`（`*-tokens` 指輸入 token）與 `x-ratelimit-reset`（只列有設的限制）。
**`SdkError` 目前只取 `Retry-After`（放在 `retry_after`），不帶其他標頭**；要看剩餘量用 `client.me()` 的 `account`（`GET /v1/me`；「必須加密」的 key 拿不到）。

## 5. API 連結換了

API 連結預設固定、長期不換。真的換了（例如服務提供者跑了 `llmop tunnel rotate-api`），SDK 回
`SdkError(kind_hint="link_changed")`。**SDK 不會自己去找新連結**；向服務提供者拿新連結後：

```bash
llmop client set-link --profile home https://api.example.test/<新的秘密路徑>
```

程式裡是 `client.set_link(url)`（預設會試連 `<連結>/health`，回 True／False）。API key 與釘選都不受影響。

注意：

- 快速通道（quick tunnel）的主機名稱**每次啟動都會換**（重開、cloudflared 被自動重啟都算），秘密路徑不變；這時也會收到 `link_changed`。
- **每個設定檔各存一份連結**：同一台電腦有好幾個設定檔（例如明文一個、加密一個）就要各 `set-link` 一次。
- 已經建好的 `Client` 物件**不會自己重讀設定檔**：別的程式（或指令）改了連結之後，長駐的程式要重開，或重新 `Client.from_profile(...)`。
- 用 `.env` 給 OpenAI 相容工具 Base URL 的，改成 `<新連結>/v1`，程式同樣要重開才會讀到。

## 6. 金鑰：釘選、撤銷、刪除

| 指令 | 程式 | 做什麼 |
|---|---|---|
| `llmop client profiles` | `list_profiles()` | 列出設定檔（連結只顯示主機） |
| `llmop client pin --fingerprint X` | `client.pin_worker(X)` | 核對並釘選解密端公鑰（伺服器換解密端金鑰後用） |
| `llmop client unpin X` | `client.unpin_worker(X)` | 取消釘選 |
| — | `client.pending_worker_keys()` | 伺服器公布了、但還沒釘選的指紋（只提醒，**絕不自動信任**） |
| `llmop client forget [--yes]` | `client.forget()` | 刪掉本機設定檔與簽章私鑰（不撤銷伺服器上的 key） |
| `llmop client self-check [--fix] [--no-send]` | `client.self_check(fix=False)`（唯讀，等同 `--no-send`） | 見下 |

撤銷 key、換簽章公鑰由管理員在管理頁做（v0.4 沒有帳號，`client.revoke()`／`client.rotate_signing_key()` 會回
`SdkError`）。要換簽章金鑰：`forget` 後重新 `prepare`，把新公鑰交給管理員（`PATCH /admin/api/keys/{id}` 的 `sig_public_key`）。
只是想知道「現在是哪一把」不用 `forget`：再跑一次 `prepare` 只會印出現有的那一把。

`self-check` 檢查：檔案權限只有本人、設定檔完整、API 連結連得到、key 有效、
（必須加密的 key）明文被拒、（加密）用一把沒登記過的簽章金鑰送的請求被拒、有沒有還沒釘選的新解密端金鑰。這些都不送對話內容。

**加密設定檔**，命令列的 `llmop client self-check` 最後再多一項「簽章請求」：先印 `這一步會送出一個 1 token 的請求…`，
再用這台電腦**真的**簽章金鑰、走跟 `chat()` 同一條路送一筆 `max_tokens=1` 的請求（內容只有 `ping`，花極少額度）。結果：

| 最後一行 | 意思 |
|---|---|
| `PASS  簽章請求（用這台電腦的簽章金鑰送 1 token）　閘道與解密端都接受了這台電腦的簽章` | 簽章公鑰綁對了。後面多「（模型沒回字…不是錯誤）」也是通過：會先思考的模型 1 個 token 來不及回字（空白、`finish_reason=length`） |
| `FAIL  簽章請求…　這把 key 在管理頁綁的簽章公鑰，跟這台電腦的簽章金鑰不同（或還沒綁）。請管理員在「API Keys」頁→這把 key→「使用者的簽章公鑰」換成 llmop client prepare --profile <名稱> 印出的 public_key。這台電腦目前的 sig_key_id：<22 個字元>（…）` | `bad_signature`：照第 4 節換綁 |
| `FAIL  簽章請求…　<kind_hint>: <code>（說明）` | 別的錯（例如 `quota: quota_exceeded`、`auth: unauthorized`、`rate: …`、`offline: model_unavailable`＝沒有已釘選的解密端在線）；簽章**沒測到**，修好再跑 |

`--no-send` 不送這一筆（只做唯讀檢查、不花額度，但抓不到綁錯公鑰）；明文設定檔一律不送。有任何 `FAIL` 以代碼 1 結束。
程式裡的 `client.self_check()` 維持唯讀（公開介面不變），要在程式裡確認簽章就真的 `chat()` 一次。

## 7. 私鑰檔的權限

`config.json`（有 API key）與 `signing_key.json`（有簽章私鑰）都收緊成**只有目前使用者**：

- **Linux／macOS**：資料夾 `0700`、檔案 `0600`，跟 OpenSSH 對 `~/.ssh` 的要求一樣。檔案先以 `0600` 建立再寫入內容。
- **Windows**：沒有 `0600`，改用 ACL。SDK 建檔後執行（`<SID>` 是目前使用者的 SID，用 `whoami /user` 取得）：

  ```bat
  icacls <檔案> /inheritance:r /grant:r *<SID>:(F)
  icacls <設定檔資料夾> /inheritance:r /grant:r *<SID>:(OI)(CI)(F)
  ```

  `/inheritance:r` 移除從上層繼承來的權限，`/grant:r` 只給本人完整控制；資料夾加 `(OI)(CI)` 讓之後在裡面新建的檔案也只給本人。
  用 SID（`*S-1-5-…`）而不是帳號名稱，避免中文版 Windows 的群組名稱與名稱解析問題；`whoami.exe`、`icacls.exe`
  都用 `%SystemRoot%\System32` 的完整路徑呼叫，不靠 PATH。
- **限制**：本機系統管理員一律可以取得檔案擁有權再讀（Windows 的設計，任何檔案權限都擋不住）；有人拿到這台電腦的
  系統管理員權限，就當作私鑰外流，請管理員撤銷 key，再重新 prepare／add。更進一步（用 DPAPI 加密私鑰檔、
  或用系統的金鑰圈）這一版沒有做。
- 收緊失敗只記警告、不擋使用；`llmop client self-check` 會列出 FAIL，`--fix` 重新收緊。

## 8. 公開介面（v0.3 凍結）

```python
from llmop.sdk import (AsyncClient, Client, EnrollResult, KIND_HINTS, ModelEntry, PinResult, Profile,
                       SdkError, add_key, add_plain, enroll, list_profiles, prepare_key, set_link)

def list_profiles(*, home: str | os.PathLike | None = None) -> list[str]
def prepare_key(profile: str = "default", *, home=None) -> tuple[str, str, bool]   # (public_key, sig_key_id, created)
def add_key(api_link: str, api_key: str, *, profile: str = "default", worker_fingerprint: str | None = None,
            encryption: str = "required", test: bool = False, home=None,
            http: httpx.Client | None = None) -> EnrollResult
def enroll(...)  # v0.4: removed (no accounts); always raises SdkError("bad_request")
def add_plain(api_link: str, api_key: str, *, profile: str = "default", max_tokens: int | None = None,
              home=None) -> Profile
def set_link(url: str, *, profile: str = "default", home=None) -> None

class Client:
    @classmethod
    def from_profile(cls, name: str = "default", *, home=None, http: httpx.Client | None = None) -> Client
    profile: Profile                 # 唯讀
    name: str                        # 唯讀
    transport: str                   # 唯讀；"e2e" | "plain"（auto 已解開）
    def models(self, *, transport: str | None = None) -> list[ModelEntry]
    def chat(self, body: dict, *, model: str | None = None, max_tokens: int | None = None,
             transport: str | None = None, deadline: float = 1800.0,
             on_queue: Callable[[dict], None] | None = None) -> dict          # OpenAI chat.completion
    def me(self) -> dict
    def set_link(self, url: str, *, check: bool = True) -> bool | None
    def link_ok(self) -> bool
    def pin_worker(self, fingerprint: str) -> PinResult
    def unpin_worker(self, key_id: str) -> None
    def pending_worker_keys(self) -> list[str]
    def rotate_signing_key(self, password: str) -> str                         # 回新的 sig_key_id
    def revoke(self, password: str) -> None
    def forget(self) -> list[str]
    def self_check(self, *, fix: bool = False) -> list[tuple[str, bool, str]]
    def close(self) -> None                                                    # 也可以 with Client... as c

class AsyncClient:                   # 同名方法都是 async；from_profile 同上；aclose()；async with
    ...

class SdkError(Exception):
    code: str; message: str; status: int | None; retry_after: float | None
    kind_hint: str                   # KIND_HINTS 其中之一

@dataclass(frozen=True) class ModelEntry:  id: str; owned_by: str = ""; key_id: str = ""; context_length: int | None = None
@dataclass(frozen=True) class PinResult:   key_id: str; newly_pinned: bool; models: tuple[str, ...] = ()
@dataclass(frozen=True) class EnrollResult:
    profile: str; transport: str; status: str; key_record_id: str; key_display: str
    sig_key_id: str = ""; signing_key_created: bool = False; pinned: tuple[str, ...] = ()
    api_link_display: str = ""; test_reply: str | None = None
```

`Profile` 是唯讀的設定檔內容（`name`、`api_link`、`transport`、`encryption`、`pinned_workers`、`status`…），
`api_key` 不出現在 repr。

### 0.4.0a2 的說明

SDK 沒有任何改動（公開介面、設定檔、key 格式都一樣）。唯一看得到的差別在伺服器端：管理員可以替 key 設「可用模型」，
`Client.models()` 回傳的就是這把 key 能用的模型（沒設＝全部，跟以前一樣）；請求不在清單內的模型會得到
`404 model_not_found`（加密路徑是 `model_unavailable`），跟其他「模型不存在」的錯誤同一種例外。

### 0.4.0a4 的說明

SDK 的公開介面沒有改。使用者看得到的差別：

- 錯誤訊息與 `llmop client` 的輸出把 worker 改叫「解密端（decryptor）」，例如 `Decryptor fingerprint matches; pinned: …`。
  錯誤**代碼**（`fingerprint_mismatch`、`worker_disconnected`…）與參數名（`worker_fingerprint`、`pin_worker()`）都沒變。
- 明文的 `Client.models()`：伺服器後端是 LM Studio 時，`ModelEntry.context_length` 是 LM Studio **目前載入**的 context
  （以前一律是 `None`）；不知道就還是 `None`。加密的 `models()` 目前沒有這個值（`None`）。

## 9. 這一版不做

e2e 串流、前向保密、自動探索新的 API 連結、使用者帳號與自助註冊。v0.2 的 `llmop client proxy`（本機 OpenAI 相容代理，埠 8788）
與 `llmop.client.sdk`（aiohttp）照舊保留，給其他 OpenAI 相容工具用。
