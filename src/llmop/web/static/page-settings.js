// 設定: backend and model, service/queue/window/tunnel settings, the tier table, decryptors on
// other computers (the API still calls them "workers"), password.
// API: GET/PATCH /settings, GET /backend/models, POST /backend/load, GET /tiers,
// GET/POST /workers, DELETE /workers/{id}, POST /password.
import {api, qs, h, clear, badge, button, iconButton, card, dl, select, field, switchEl, switchValue, alertBox,
  emptyState, loadingBlock, errorBlock, toastOk, toastError, confirmAction, formDialog, openDialog, copyButton,
  showFieldError, setFieldError, clearFieldErrors, busy, fmtCompact, fmtInt, fmtAgo, fmtDateTime, fmtHours,
  LIMIT_LABELS, TERMS} from "./core.js";

export const meta = {
  title: "設定",
  sub: `後端與模型、服務參數、等級、${TERMS.decryptor}與管理密碼`,
  interval: 15000,
};

const D = TERMS.decryptor;   // 解密端
// (the "workers" key stays: old bookmarks #/settings/workers keep working)
const TABS = [["backend", "後端與模型"], ["service", "服務與佇列"], ["tiers", "等級"], ["workers", D], ["password", "密碼"]];
const BACKEND_LABELS = {ollama: "Ollama", vllm: "vLLM", lmstudio: "LM Studio", llamacpp: "llama.cpp", openai: "OpenAI 相容伺服器"};
const TUNNEL_MODES = [["quick", "快速通道（免設定，網址每次不同）"], ["named", "固定網域（named tunnel）"], ["off", "停用"]];

const modelId = (m) => (typeof m === "string" ? m : m && m.id);

export function mount(root, ctx) {
  let tab = TABS.some(([k]) => k === ctx.sub) ? ctx.sub : "backend";
  let settings = null;
  let tiers = null;
  let workers = null;
  let destroyed = false;

  const tabBar = h("nav", {class: "tabs", "aria-label": "設定分類"});
  const body = h("div", {class: "page-body"});
  clear(root, tabBar, body);

  function renderTabs() {
    clear(tabBar, TABS.map(([key, label]) => h("a", {href: "#/settings/" + key, class: "tab" + (key === tab ? " on" : ""),
      "aria-current": key === tab ? "page" : null}, label)));
  }

  async function load() {
    clear(body, h("div", {class: "card"}, loadingBlock(5)));
    try {
      [settings, tiers] = await Promise.all([api("GET", "/settings"), api("GET", "/tiers")]);
      if (destroyed) return;
      ctx.markUpdated();
      render();
    } catch (e) {
      if (destroyed || e.code === "not_logged_in") return;
      clear(body, h("div", {class: "card"}, errorBlock(e, load)));
    }
  }

  function render() {
    renderTabs();
    if (!settings) return;
    if (tab === "backend") clear(body, backendTab());
    else if (tab === "service") clear(body, serviceTab());
    else if (tab === "tiers") clear(body, tiersTab());
    else if (tab === "workers") { clear(body, h("div", {class: "card"}, loadingBlock(3))); loadWorkers(); }
    else clear(body, passwordTab());
  }

  async function save(patch, okText = "設定已儲存並立即套用。") {
    settings = await api("PATCH", "/settings", patch);
    toastOk(okText);
    return settings;
  }

  /**
   * A settings card with its own Save button. `fields` = [{name, el, get(), hint...}];
   * Save is enabled once a value differs from what the server has; `toPatch(changed)` builds the body.
   */
  function settingsCard(title, desc, rows, fields, toPatch, extra = null) {
    const initial = Object.fromEntries(fields.map((f) => [f.name, f.get()]));
    const saveBtn = button("儲存", {kind: "primary", type: "submit", disabled: true});
    const resetBtn = button("還原", {disabled: true, onclick: () => render()});
    const form = h("form", {class: "form settings-form", novalidate: true}, rows,
      h("div", {class: "form-foot"}, extra, h("div", {class: "spacer"}), resetBtn, saveBtn));
    const changed = () => Object.fromEntries(fields.filter((f) => f.get() !== initial[f.name]).map((f) => [f.name, f.get()]));
    const sync = () => {
      const dirty = Object.keys(changed()).length > 0;
      saveBtn.disabled = !dirty;
      resetBtn.disabled = !dirty;
    };
    // (a switch flips after its own click handler, so look again right after the event)
    for (const ev of ["input", "change", "click"]) form.addEventListener(ev, () => { sync(); setTimeout(sync, 0); });
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      clearFieldErrors(form);
      const diff = changed();
      if (!Object.keys(diff).length) return;
      busy(saveBtn, async () => {
        try {
          await save(toPatch(diff));
          render();
        } catch (e) {
          if (!showFieldError(form, e)) toastError(e, "設定沒有儲存");
        }
      });
    });
    return card(title, {desc}, form);
  }

  const textField = (name, value, attrs = {}) => {
    const el = h("input", {class: "input", name, value: value == null ? "" : String(value), autocomplete: "off", ...attrs});
    return {name, el, get: () => el.value.trim()};
  };
  const numberField = (name, value, attrs = {}) => {
    const el = h("input", {class: "input input-num", type: "number", name, value: String(value), ...attrs});
    return {name, el, get: () => (el.value.trim() === "" ? "" : Number(el.value))};
  };
  const selectField = (name, options, value) => {
    const el = select(options, value, {name});
    return {name, el, get: () => el.value};
  };
  const switchField = (name, value, label) => {
    const el = switchEl({checked: value, label});
    el.dataset.field = name;
    return {name, el, get: () => switchValue(el)};
  };
  const switchRow = (f, title, hint) => h("div", {class: "switch-row"},
    h("div", {}, h("strong", {}, title), hint ? h("p", {class: "field-hint"}, hint) : null), f.el);

  // ---------------------------------------------------------------- backend + model
  function backendTab() {
    const b = settings.backend;
    const type = selectField("type", settings.backend_types.map((t) => [t, BACKEND_LABELS[t] || t]), b.type);
    const url = textField("base_url", b.base_url, {type: "url", placeholder: "http://127.0.0.1:11434", spellcheck: "false"});
    const model = textField("model", settings.model, {placeholder: "例如 qwen3.5:9b", spellcheck: "false", list: "model-options"});
    const datalist = h("datalist", {id: "model-options"});
    const result = h("div", {class: "probe-result", "aria-live": "polite"});

    function showModels(res) {
      const ids = (res.models || []).map(modelId).filter(Boolean);
      clear(datalist, ids.map((id) => h("option", {value: id})));
      if (!ids.length) {
        clear(result, alertBox("warn", "連線成功，但後端沒有回報任何模型", "請先在 LLM 伺服器上下載或載入模型。"));
        return;
      }
      clear(result, alertBox("good", `連線成功，後端有 ${ids.length} 個模型`, "點一下模型名稱可以填入下方的「提供的模型」。"),
        h("div", {class: "chips"}, (res.models || []).map((m) => {
          const id = modelId(m);
          const extra = typeof m === "object" && m ? [m.loaded ? "已載入" : null,
            m.context_length ? `context ${fmtCompact(m.context_length)}` : null].filter(Boolean).join(" · ") : "";
          return h("button", {type: "button", class: "chip chip-btn" + (id === model.el.value ? " chip-on" : ""),
            title: extra || "使用這個模型", onclick: (ev) => {
              model.el.value = id;
              model.el.dispatchEvent(new Event("input", {bubbles: true}));
              for (const c of ev.currentTarget.parentElement.children) c.classList.toggle("chip-on", c === ev.currentTarget);
            }}, id, extra ? h("small", {}, extra) : null);
        })));
    }

    async function probe(quiet) {
      if (!quiet) clear(result, h("div", {class: "inline-status"}, h("span", {class: "spinner", "aria-hidden": "true"}), "正在連線到後端…"));
      try {
        showModels(await api("GET", "/backend/models" + qs({type: type.get(), base_url: url.get()})));
      } catch (e) {
        if (e.code === "not_logged_in") return;
        clear(result, alertBox("crit", "連不上這個後端", e.message));
      }
    }
    const probeBtn = button("測試連線並列出模型", {iconName: "refresh"});
    probeBtn.addEventListener("click", () => busy(probeBtn, () => probe(false)));
    const loadBtn = button("要求後端載入模型", {title: "請 LLM 伺服器先把模型載入記憶體（支援的後端才有效）"});
    loadBtn.addEventListener("click", () => busy(loadBtn, async () => {
      const name = model.get();
      if (!name) { setFieldError(model.el, "請先填入模型名稱。"); return; }
      try {
        await api("POST", "/backend/load", {model: name});
        toastOk(`後端已收到載入「${name}」的要求。`);
      } catch (e) {
        toastError(e, "模型沒有載入");
      }
    }));
    probe(true);

    return settingsCard("後端與模型", `所有 API 請求都會轉給這一台 LLM 伺服器，並一律使用下面指定的模型。同一台電腦的${D}也沿用這裡的設定（存檔後自動重新載入）。`, [
      h("div", {class: "form-row"},
        field("後端類型", type.el),
        field("後端位址", url.el, {hint: "LLM 伺服器的網址（不含 /v1）。LM Studio 請以它畫面上顯示的埠號為準。"})),
      h("div", {class: "form-actions"}, probeBtn), result,
      field("提供的模型", model.el, {hint: "請求裡的 model 欄位一律會被換成這個模型，/v1/models 也只列出它。"}), datalist,
      dl([
        ["後端 API Key", b.has_api_key ? badge("已設定", "good") : h("span", {class: "muted"}, "未設定（需要時在設定檔的 backends 加上 api_key）")],
        ["後端同時連線數", h("span", {}, String(b.max_concurrency), h("span", {class: "muted"}, "（在設定檔修改，建議與佇列的 slots 相同）"))],
      ]),
    ], [type, url, model], (d) => {
      const patch = {};
      if ("type" in d || "base_url" in d) patch.backend = {type: type.get(), base_url: url.get()};
      if ("model" in d) patch.model = d.model;
      return patch;
    }, loadBtn);
  }

  // ---------------------------------------------------------------- service
  function serviceTab() {
    const sv = settings.server, q = settings.queue, lim = settings.limits, tn = settings.tunnel;

    const stream = switchField("public_stream", sv.public_stream, "公開 API 允許串流回應");
    const keyless = switchField("local_keyless", sv.local_keyless, "本機呼叫不需要 API Key");
    const minutes = numberField("session_minutes", sv.session_minutes, {min: "5", step: "1"});
    const serverCard = settingsCard("API 行為", "公開 API 與本機 API 接受請求的方式。", [
      switchRow(stream, "公開 API 允許串流回應（stream: true）",
        "快速通道對串流（SSE）的支援不穩定，所以預設關閉。本機 /v1 一律可以串流。"),
      switchRow(keyless, "本機呼叫不需要 API Key",
        "開啟時，這台電腦上對 /v1 的呼叫不帶金鑰也能用，沒有上限，記在「本機」用量。"),
      field("管理頁登入有效時間（分鐘）", minutes.el, {hint: "超過這段時間需要重新登入。720 = 12 小時。", cls: "field-narrow"}),
    ], [stream, keyless, minutes], (d) => ({server: d}));

    const slots = numberField("slots", q.slots, {min: "1", step: "1"});
    const maxLen = numberField("max_length", q.max_length, {min: "0", step: "1"});
    const perKey = numberField("max_per_key", q.max_per_key, {min: "0", step: "1"});
    const queueCard = settingsCard("佇列", "同時送進 LLM 的請求數，以及排隊的上限。", [
      h("div", {class: "form-row form-row-3"},
        field("同時處理數（slots）", slots.el, {hint: "建議與 LLM 伺服器的平行數相同。"}),
        field("佇列長度上限", maxLen.el, {hint: "排隊超過這個數量時回覆 429。"}),
        field("每把金鑰最多排隊數", perKey.el, {hint: "避免一把金鑰占滿佇列。"})),
    ], [slots, maxLen, perKey], (d) => ({queue: d}));

    const windowHours = numberField("window_hours", lim.window_hours, {min: "0.1", step: "0.5"});
    const defaultTier = selectField("default_tier", Object.keys(tiers.tiers).map((t) => [t, t]), lim.default_tier);
    const limitsCard = settingsCard("用量視窗", "tokens 與請求數的上限以滾動視窗計算。", [
      h("div", {class: "form-row"},
        field("視窗長度（小時）", windowHours.el, {hint: "用量在發生後經過這段時間才離開視窗。預設 5 小時。"}),
        field("預設等級", defaultTier.el, {hint: "沒有指定等級的金鑰使用這個等級。"})),
    ], [windowHours, defaultTier], (d) => ({limits: d}));

    const mode = selectField("mode", TUNNEL_MODES, tn.mode);
    const atStart = switchField("enabled_at_start", tn.enabled_at_start, "啟動時自動開啟通道");
    const publicUrl = textField("public_url", tn.public_url, {type: "url", placeholder: "https://llm.example.com", spellcheck: "false"});
    const cloudflared = textField("cloudflared", tn.cloudflared, {spellcheck: "false"});
    const tunnelCard = settingsCard("通道（Cloudflare Tunnel）", "通道的開關在「連線」頁；這裡是通道本身的設定。", [
      h("div", {class: "form-row"},
        field("模式", mode.el),
        field("固定網域的公開網址", publicUrl.el, {hint: "只有「固定網域」模式需要，例如 https://llm.example.com。"})),
      field("cloudflared 執行檔", cloudflared.el, {hint: "不在 PATH 裡時，填 cloudflared(.exe) 的完整路徑。"}),
      switchRow(atStart, "啟動時自動開啟通道",
        "只在還沒有在「連線」頁切換過通道時生效；切換過之後，會記住上一次的選擇。"),
      dl([["通道 token", tn.has_token ? badge("已設定", "good") : h("span", {class: "muted"}, "未設定（固定網域模式需要，在設定檔修改）")]]),
    ], [mode, atStart, publicUrl, cloudflared], (d) => ({tunnel: d}));

    const fileCard = card("設定檔與重新啟動", {desc: "這一頁的設定存檔就生效，不用重開。下列項目要直接編輯設定檔；標「要重開」的改完要關掉 llmop 再開。"},
      dl([
        ["設定檔", h("span", {class: "btn-row"}, h("code", {class: "break"}, settings.config_path || "未使用設定檔"),
          settings.config_path ? copyButton(settings.config_path, "設定檔路徑") : null)],
        ["本機連接埠（要重開）", h("code", {}, String(settings.listeners.local))],
        ["公開連接埠（要重開）", h("code", {}, String(settings.listeners.public))],
        ["其他（存檔就生效）", "通道 token、後端 API Key、等級內容（limits.tiers）"],
        [`${D}設定檔`, settings.decryptor_config_path ? h("span", {class: "btn-row"},
          h("code", {class: "break"}, settings.decryptor_config_path), copyButton(settings.decryptor_config_path, "設定檔路徑"))
          : "–"],
        [`${D}`, `開關與「沿用閘道的後端」在「連線」頁；改了會自動重新載入。`],
      ]));
    return [serverCard, queueCard, limitsCard, tunnelCard, fileCard];
  }

  // ---------------------------------------------------------------- tiers
  function tiersTab() {
    const names = Object.keys(tiers.tiers);
    const cell = (name, value) => (name === "priority" ? String(value) : value === 0 ? h("span", {class: "muted"}, "不限")
      : h("span", {title: fmtInt(value)}, fmtCompact(value)));
    return card("等級一覽", {
      cls: "flush",
      desc: `每把金鑰套用一個等級；tokens 與請求數以 ${fmtHours(tiers.window_hours)} 小時滾動視窗計算。`,
    },
    h("div", {class: "table-wrap"}, h("table", {class: "table num-table tiers-table"},
      h("thead", {}, h("tr", {}, h("th", {}, "限制"), names.map((n) => h("th", {class: "right"},
        h("span", {class: "tier-name"}, n, n === tiers.default_tier ? badge("預設", "accent", {dot: false}) : null))))),
      h("tbody", {}, tiers.limit_fields.map((f) => h("tr", {},
        h("td", {}, (LIMIT_LABELS[f] || [f])[0], h("div", {class: "muted small"}, h("code", {}, f))),
        names.map((n) => h("td", {class: "right num"}, cell(f, tiers.tiers[n][f])))))))),
    h("div", {class: "card-pad"}, alertBox("info", "等級的內容在設定檔修改",
      "編輯設定檔的 limits.tiers 後會自動重新載入。只想調整某一把金鑰時，到「API Keys」展開該金鑰，用「自訂限制」覆寫即可；預設等級可在「服務與佇列」修改。")));
  }

  // ---------------------------------------------------------------- workers
  async function loadWorkers(auto = false) {
    try {
      const res = await api("GET", "/workers");
      if (destroyed || tab !== "workers") return;
      workers = res;
      ctx.markUpdated();
      clear(body, workersTab());
    } catch (e) {
      if (destroyed || e.code === "not_logged_in" || tab !== "workers") return;
      if (!auto) clear(body, h("div", {class: "card"}, errorBlock(e, () => loadWorkers())));
    }
  }

  function workerState(w) {
    if (w.revoked_at) return badge("已撤銷", "crit");
    if (w.online) return badge("上線", "good");
    if (!w.registered) return badge("等待註冊", "warn");
    return badge("離線", "neutral");
  }

  function workersTab() {
    if (!workers.available) {
      return card(`${D}（端對端加密）`, {}, emptyState("lock", "這台伺服器沒有啟用加密模式",
        `端對端加密需要安裝 secure 套件（pip install \"localllm-outsider-provider[secure]\"）。沒有使用「必須加密」的金鑰時不需要${D}。`));
    }
    const add = button(`新增別台電腦的${D}`, {kind: "primary", iconName: "plus", onclick: () => createWorker()});
    const desc = `${D}握有解密的鑰匙，替「必須加密」的金鑰解開內容、交給模型；用戶端用它的指紋確認身分。` +
      `同一台電腦不用在這裡新增：「連線」頁打開「內建的${D}」就好（它叫 this computer）。只有模型在另一台電腦時，才在這裡新增、拿註冊碼。`;
    if (!workers.workers.length) {
      return card(`${D}（端對端加密）`, {desc}, emptyState("lock", `還沒有${D}`,
        `同一台電腦：到「連線」頁打開內建的${D}。別台電腦：按新增，拿一次性的註冊碼。`, add));
    }
    const sorted = [...workers.workers].sort((a, b) => !!a.revoked_at - !!b.revoked_at);   // revoked last
    return card(`${D}（端對端加密）`, {desc, actions: add, cls: "flush"},
      h("div", {class: "table-wrap"}, h("table", {class: "table"},
        h("thead", {}, h("tr", {}, h("th", {}, "名稱"), h("th", {}, "狀態"), h("th", {}, "模型"), h("th", {}, "指紋"),
          h("th", {}, "最後上線"), h("th", {}, h("span", {class: "sr-only"}, "動作")))),
        h("tbody", {}, sorted.map((w) => h("tr", {class: w.revoked_at ? "row-revoked" : ""},
          h("td", {class: "cell-name"}, h("strong", {}, w.name), h("div", {class: "muted small"}, h("code", {}, w.id))),
          h("td", {}, h("div", {class: "stack-xs"}, workerState(w),
            !w.registered && !w.revoked_at && w.reg_expires_at
              ? h("span", {class: "muted small"}, `註冊期限 ${fmtDateTime(w.reg_expires_at)}`) : null)),
          h("td", {}, (w.models || []).length ? h("div", {class: "chips"}, w.models.map((m) => h("span", {class: "chip"}, m)))
            : h("span", {class: "muted"}, "–")),
          h("td", {}, (w.keys || []).length ? h("div", {class: "stack-xs"}, w.keys.map((k) =>
            h("span", {class: "btn-row"}, h("code", {}, k.key_id), copyButton(k.key_id, "指紋"))))
            : h("span", {class: "muted"}, "–")),
          h("td", {class: "muted small nowrap"}, fmtAgo(w.last_seen_at)),
          h("td", {class: "col-actions"}, w.revoked_at ? null
            : iconButton("trash", `撤銷 ${w.name}`, () => revokeWorker(w), {kind: "ghost-danger"}))))))));
  }

  function createWorker() {
    const name = h("input", {class: "input", name: "name", required: true, autocomplete: "off", placeholder: "例如：gpu box"});
    formDialog({
      title: `新增別台電腦的${D}`,
      submitLabel: "新增",
      size: "sm",
      body: [field("名稱", name, {hint: "給自己辨認用，例如機器名稱。"}),
        h("p", {class: "field-hint"}, `同一台電腦不用新增：「連線」頁打開內建的${D}就好。`)],
      onSubmit: async (form) => {
        if (!name.value.trim()) { showFieldError(form, {field: "name", message: "請輸入名稱。"}); return false; }
        const r = await api("POST", "/workers", {name: name.value.trim()});
        loadWorkers();
        tokenDialog(r.worker, r.registration_token);
        return true;
      },
    });
  }

  function tokenDialog(worker, token) {
    const ctl = openDialog({
      title: `${D}註冊碼`,
      dismissable: false,
      body: [
        alertBox("warn", "這組註冊碼只會顯示這一次", `在${D}那台電腦上執行 llmop decryptor run --reg-token <註冊碼>。用戶端用不到它。`
          + (worker.reg_expires_at ? `註冊期限：${fmtDateTime(worker.reg_expires_at)}。` : "")),
        h("div", {class: "field"}, h("span", {class: "field-label"}, `「${worker.name}」的註冊碼`),
          h("div", {class: "copy-box copy-box-lg"}, h("code", {class: "copy-value"}, token),
            copyButton(token, "註冊碼", {label: "複製", kind: "primary"}))),
      ],
      footer: [button("我已複製，關閉", {kind: "primary", onclick: () => ctl.close()})],
    });
  }

  function revokeWorker(w) {
    return confirmAction({
      title: `撤銷${D}`,
      message: `確定要撤銷「${w.name}」嗎？`,
      detail: `它會立刻斷線而且不能再連回來；使用「必須加密」金鑰的請求在沒有其他${D}時會失敗。這個動作無法復原。`,
      confirmLabel: `撤銷${D}`,
      danger: true,
      action: async () => {
        await api("DELETE", "/workers/" + encodeURIComponent(w.id), {});
        toastOk(`已撤銷「${w.name}」。`);
        loadWorkers();
      },
    });
  }

  // ---------------------------------------------------------------- password
  function passwordTab() {
    const current = h("input", {class: "input", type: "password", name: "current_password", autocomplete: "current-password", required: true});
    const next = h("input", {class: "input", type: "password", name: "new_password", autocomplete: "new-password", required: true, minlength: "8"});
    const again = h("input", {class: "input", type: "password", name: "confirm_password", autocomplete: "new-password", required: true});
    const submit = button("變更密碼", {kind: "primary", type: "submit"});
    const form = h("form", {class: "form", novalidate: true},
      field("目前的密碼", current),
      field("新密碼", next, {hint: "至少 8 個字元。"}),
      field("再輸入一次新密碼", again),
      h("div", {class: "form-foot"}, h("div", {class: "spacer"}), submit));
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      clearFieldErrors(form);
      if (!current.value) return setFieldError(current, "請輸入目前的密碼。");
      if (next.value.length < 8) return setFieldError(next, "新密碼至少需要 8 個字元。");
      if (next.value !== again.value) return setFieldError(again, "兩次輸入的新密碼不一樣。");
      busy(submit, async () => {
        try {
          await api("POST", "/password", {current_password: current.value, new_password: next.value});
          form.reset();
          toastOk("管理密碼已變更，下次登入請使用新密碼。");
        } catch (e) {
          if (e.code === "bad_password") setFieldError(current, "目前的密碼不正確。");
          else if (!showFieldError(form, e)) toastError(e, "密碼沒有變更");
        }
      });
      return undefined;
    });
    return card("管理密碼", {cls: "card-narrow",
      desc: "登入這個管理頁用的密碼。新密碼的雜湊會寫進設定檔；忘記密碼時，在終端機執行 llmop set-password。"}, form);
  }

  renderTabs();
  load();
  return {
    setSub(sub) {
      const next = TABS.some(([k]) => k === sub) ? sub : "backend";
      if (next === tab) return;
      tab = next;
      render();
    },
    refresh: async (auto) => {
      if (tab === "workers") return loadWorkers(auto);
      if (auto) return undefined;       // never redraw a form the user may be filling in
      return load();
    },
    destroy() { destroyed = true; },
  };
}
