// API Keys: list, create (the secret is shown once), inline settings per key, reset usage, revoke.
// API: GET/POST /keys, PATCH/DELETE /keys/{id}, POST /keys/{id}/reset-usage, GET /tiers,
// GET /backend/models (suggestions for the per-key model allowlist).
import {api, qs, h, clear, icon, badge, button, iconButton, copyBox, copyButton, switchEl, select, field, meter,
  alertBox, emptyState, loadingBlock, errorBlock, toastOk, toastError, toast, confirmAction, formDialog, openDialog,
  showFieldError, clearFieldErrors, countdown, busy, dl,
  fmtCompact, fmtAgo, fmtDateTime, fmtWhen, fmtHours, nowSec, KEY_STATES, COOLDOWN_REASONS, LIMIT_LABELS, TERMS} from "./core.js";

export const meta = {
  title: "API Keys",
  sub: "建立金鑰交給別人使用，並設定每把金鑰的等級與限制",
  interval: 15000,
};

const ENCRYPTION_OPTIONS = [["optional", "可選"], ["required", "必須加密"]];
const D = TERMS.decryptor;   // 解密端
const SIG_PLACEHOLDER = "例如 9fK2…（43 個字元）";
const SIG_HINT = "誰給你：拿這把 key 的人，在他自己的電腦執行 llmop client prepare，把印出的 public_key（43 個字元）交給你，貼在這裡。" +
  `不是註冊碼（llmop_reg_ 開頭），也不是${D}指紋（22 個字元）。「必須加密」時必填。`;

/** Why a pasted signing key is clearly wrong (null = looks fine). */
export function sigProblem(value) {
  const v = (value || "").trim();
  if (!v) return null;
  if (v.startsWith("llmop_reg_")) return "這是註冊碼（給別台電腦的解密端報到用），不是簽章公鑰。請向用戶端要 llmop client prepare 印出的 public_key。";
  if (v.startsWith("sk-llop-") || v.startsWith("llmop_sk_")) return "這是 API key，不是簽章公鑰。請向用戶端要 llmop client prepare 印出的 public_key。";
  // 22 characters: the decryptor fingerprint and the signing key ID (sig_key_id) are both this long.
  if (v.length === 22) return `這看起來是${D}指紋或簽章金鑰 ID（22 個字元），不是簽章公鑰（43 個字元）。請貼 llmop client prepare 印出的 public_key。`;
  if (!/^[A-Za-z0-9_-]{43}$/.test(v)) return "簽章公鑰是 43 個英數字（含 - 與 _）。請確認整串都貼上了、前後沒有空白或引號。";
  return null;
}

/** For the create / edit forms: is a decryptor online with models? (null = unknown) */
async function decryptorState() {
  try {
    const d = (await api("GET", "/decryptor")).decryptor;
    const online = (d.online || []).filter((x) => (x.models || []).length);
    return {available: d.available, online, fingerprints: online.flatMap((x) => x.key_ids || []).slice(0, 3)};
  } catch (e) {
    return null;
  }
}

function decryptorNote(st) {
  if (!st) return null;
  if (!st.available) return alertBox("crit", "這台伺服器沒有啟用加密模式", "「必須加密」的 key 建了也用不了。需要 secure 套件（免安裝版已內含）。");
  if (!st.online.length) {
    return alertBox("warn", `目前沒有${D}上線（或上線了但 0 個模型）`,
      `key 建得出來，但用戶端會連不上（fingerprint_mismatch）。先到「連線」頁讓${D}上線：同一台電腦按「開啟內建的${D}」。`);
  }
  return alertBox("info", `建好之後交給用戶端三樣：API 連結、這把 key、${D}指紋`,
    `指紋：${st.fingerprints.join("、")}（「連線」頁可以複製）。指紋請用另一個管道給。`);
}
const COLUMNS = 9;

const pad = (n) => String(n).padStart(2, "0");
function toLocalInput(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function fromLocalInput(value) {
  if (!value) return null;
  const t = new Date(value).getTime();
  return Number.isNaN(t) ? null : t / 1000;
}

/** "30 次／分 · 同時 2 · 輸入 8M · 輸出 600K（每 5 小時）" */
export function tierSummary(limits, windowHours) {
  if (!limits) return "";
  const v = (n, unit = "") => (n ? fmtCompact(n) + unit : "不限");
  return `每分鐘 ${v(limits.requests_per_minute, " 次")} · 同時 ${v(limits.max_concurrent)} · ` +
    `輸入 ${v(limits.input_tokens_per_window)} · 輸出 ${v(limits.output_tokens_per_window)}` +
    `（tokens／${fmtHours(windowHours)} 小時）`;
}

export function mount(root, ctx) {
  let keys = null;
  let tiers = null;
  let fetchedAt = 0;
  let includeRevoked = false;
  let filter = "";
  let expandedId = null;
  let editor = null;          // {id, el, dirty}
  let destroyed = false;

  const searchInput = h("input", {class: "input", type: "search", placeholder: "搜尋名稱、備註或金鑰尾碼", "aria-label": "搜尋金鑰"});
  searchInput.addEventListener("input", () => { filter = searchInput.value.trim().toLowerCase(); renderTable(); });
  const revokedBox = h("input", {type: "checkbox"});
  revokedBox.addEventListener("change", () => { includeRevoked = revokedBox.checked; load(); });
  const summary = h("span", {class: "muted small"});
  const tableHost = h("div", {});
  clear(root,
    h("div", {class: "toolbar"},
      h("div", {class: "search"}, icon("search"), searchInput),
      h("label", {class: "check"}, revokedBox, h("span", {}, "顯示已撤銷")),
      summary,
      h("div", {class: "spacer"}),
      button("建立 API Key", {kind: "primary", iconName: "plus", onclick: () => createDialog()})),
    tableHost);
  clear(tableHost, h("div", {class: "card"}, loadingBlock(5)));

  async function load(auto = false) {
    if (auto && userIsEditing()) return;
    try {
      const [k, t] = await Promise.all([
        api("GET", "/keys" + qs({include_revoked: includeRevoked ? 1 : null})),
        tiers && auto ? Promise.resolve(tiers) : api("GET", "/tiers"),
      ]);
      if (destroyed) return;
      if (auto && userIsEditing()) return;
      keys = k.keys;
      tiers = t;
      fetchedAt = nowSec();
      ctx.markUpdated();
      renderTable();
    } catch (e) {
      if (destroyed || e.code === "not_logged_in") return;
      if (!keys) clear(tableHost, h("div", {class: "card"}, errorBlock(e, () => load())));
      else if (!auto) toastError(e, "金鑰清單更新失敗");
    }
  }

  // Do not redraw the table under the user's hands (open dropdown, typing in a row).
  function userIsEditing() {
    const a = document.activeElement;
    return !!a && tableHost.contains(a) && ["SELECT", "INPUT", "TEXTAREA"].includes(a.tagName);
  }

  function replaceKey(key) {
    keys = keys.map((k) => (k.id === key.id ? key : k));
    fetchedAt = nowSec();
    if (!includeRevoked && key.state === "revoked") keys = keys.filter((k) => k.id !== key.id);
    renderTable();
  }

  function tierOptions() {
    return [["", `預設（${tiers.default_tier}）`], ...Object.keys(tiers.tiers).map((n) => [n, n])];
  }

  // ---------------------------------------------------------------- table
  function renderTable() {
    if (!keys || !tiers) return;
    const active = keys.filter((k) => k.state !== "revoked");
    const cooling = active.filter((k) => k.quota && k.quota.cooldown && k.quota.cooldown.active).length;
    summary.textContent = `${active.length} 把金鑰` + (cooling ? `，${cooling} 把冷卻中` : "");

    if (!keys.length) {
      clear(tableHost, h("div", {class: "card"}, emptyState("key", "還沒有 API Key",
        "建立一把金鑰，連同「連線」頁的 API 位址一起交給要使用你的 LLM 的人。每個人或每台裝置用一把，之後才能分別限制與撤銷。",
        button("建立第一把 API Key", {kind: "primary", iconName: "plus", onclick: () => createDialog()}))));
      return;
    }
    const shown = keys.filter((k) => !filter ||
      [k.name, k.note, k.display, k.id].some((s) => (s || "").toLowerCase().includes(filter)));
    shown.sort((a, b) => (a.state === "revoked") - (b.state === "revoked"));
    if (!shown.length) {
      clear(tableHost, h("div", {class: "card"}, emptyState("search", "沒有符合的金鑰", "換個關鍵字，或清除搜尋條件。")));
      return;
    }
    if (expandedId && !shown.some((k) => k.id === expandedId)) { expandedId = null; editor = null; }
    const body = h("tbody", {});
    for (const k of shown) {
      body.append(row(k));
      if (k.id === expandedId) {
        if (!editor || editor.id !== k.id || !editor.dirty) editor = buildEditor(k);
        body.append(h("tr", {class: "row-detail"}, h("td", {colSpan: COLUMNS}, editor.el)));
      }
    }
    clear(tableHost, h("div", {class: "card flush"}, h("div", {class: "table-wrap"},
      h("table", {class: "table keys-table"},
        h("thead", {}, h("tr", {},
          h("th", {class: "col-expand"}, h("span", {class: "sr-only"}, "展開")),
          h("th", {}, "名稱"), h("th", {}, "狀態"), h("th", {class: "col-tier"}, "等級"), h("th", {class: "col-enc"}, "加密"),
          h("th", {}, "啟用"), h("th", {class: "col-usage"}, `用量（${fmtHours(tiers.window_hours)} 小時視窗）`),
          h("th", {class: "col-last"}, "最後使用"), h("th", {class: "col-actions"}, h("span", {class: "sr-only"}, "動作")))),
        body))));
  }

  function toggleExpand(id) {
    expandedId = expandedId === id ? null : id;
    editor = null;
    renderTable();
  }

  function row(k) {
    const revoked = k.state === "revoked";
    const open = expandedId === k.id;
    const [stateLabel, stateKind] = KEY_STATES[k.state] || [k.state, "neutral"];
    const cd = k.quota && k.quota.cooldown;
    const expand = h("button", {type: "button", class: "btn icon-btn btn-ghost btn-sm expander" + (open ? " open" : ""),
      "aria-expanded": String(open), "aria-label": open ? `收合 ${k.name} 的設定` : `展開 ${k.name} 的設定`,
      title: open ? "收合" : "展開詳細設定", onclick: () => toggleExpand(k.id)}, icon("chevron"));

    const nameCell = h("td", {class: "cell-name"},
      h("button", {type: "button", class: "name-btn", onclick: () => toggleExpand(k.id), title: "展開詳細設定"}, k.name),
      h("div", {class: "muted small"}, h("code", {}, k.display), k.note ? h("span", {class: "note"}, k.note) : null));

    const statusCell = h("td", {}, h("div", {class: "stack-xs"}, badge(stateLabel, stateKind),
      cd && cd.active ? h("span", {class: "badge badge-warn", title: COOLDOWN_REASONS[cd.reason] || cd.reason},
        icon("clock"), "冷卻 ", countdown(fetchedAt + cd.retry_after)) : null,
      k.state === "active" && k.expires_at ? h("span", {class: "muted small"}, `到期 ${fmtWhen(k.expires_at)}`) : null));

    if (revoked) {
      return h("tr", {class: "row-revoked"}, h("td", {}, expand), nameCell, statusCell,
        h("td", {}, k.effective_tier), h("td", {}, k.encryption === "required" ? "必須加密" : "可選"),
        h("td", {}, "–"), h("td", {class: "col-usage muted small"}, `撤銷於 ${fmtDateTime(k.revoked_at)}`),
        h("td", {class: "col-last muted small"}, fmtAgo(k.last_used_at)), h("td", {}));
    }

    const tierSel = select(tierOptions(), k.tier || "", {class: "input select select-sm", "aria-label": `${k.name} 的等級`});
    tierSel.addEventListener("change", () => patch(k, {tier: tierSel.value || null}, tierSel, "等級已更新"));
    const encSel = select(ENCRYPTION_OPTIONS, k.encryption, {class: "input select select-sm", "aria-label": `${k.name} 的加密設定`});
    encSel.addEventListener("change", () => {
      if (encSel.value === "required" && !k.sig_public_key) {
        encSel.value = k.encryption;
        expandedId = k.id;
        editor = null;
        renderTable();
        const ta = editor && editor.el.querySelector("[name=sig_public_key]");
        if (editor) { editor.el.querySelector("[name=encryption]").value = "required"; editor.sync(); editor.dirty = true; }
        if (ta) ta.focus();
        toast("「必須加密」需要使用者的簽章公鑰，請貼上後按儲存。", {kind: "info"});
        return;
      }
      patch(k, {encryption: encSel.value}, encSel, "加密設定已更新");
    });
    const enabled = switchEl({checked: k.enabled, label: `${k.name}：啟用`, errorTitle: "沒有更新",
      onChange: async (next) => {
        const r = await api("PATCH", "/keys/" + k.id, {enabled: next});
        toastOk(next ? `已啟用「${k.name}」。` : `已停用「${k.name}」，使用它的請求會被拒絕。`);
        replaceKey(r.key);
      }});

    const u = k.quota && k.quota.usage;
    const usage = u ? h("div", {class: "mini-meters"},
      meter(u.input_tokens.used, u.input_tokens.limit, {label: "輸入"}),
      meter(u.output_tokens.used, u.output_tokens.limit, {label: "輸出"})) : "–";

    return h("tr", {class: open ? "row-open" : ""}, h("td", {}, expand), nameCell, statusCell,
      h("td", {class: "col-tier"}, h("div", {class: "stack-xs"}, tierSel,
        k.custom_limits ? h("span", {class: "badge badge-accent", title: "這把金鑰有自訂限制，展開可查看"}, "自訂限制") : null)),
      h("td", {class: "col-enc"}, encSel), h("td", {}, enabled), h("td", {class: "col-usage"}, usage),
      h("td", {class: "col-last muted small nowrap"}, fmtAgo(k.last_used_at)),
      h("td", {class: "col-actions"}, h("div", {class: "btn-row nowrap"},
        iconButton("reset", `重設 ${k.name} 的用量`, () => resetUsage(k)),
        iconButton("trash", `撤銷 ${k.name}`, () => revoke(k), {kind: "ghost-danger"}))));
  }

  async function patch(k, body, control, okText) {
    control.disabled = true;
    try {
      const r = await api("PATCH", "/keys/" + k.id, body);
      toastOk(`「${k.name}」${okText}。`);
      control.blur();
      replaceKey(r.key);
    } catch (e) {
      toastError(e, "沒有更新");
      control.disabled = false;
      control.blur();
      renderTable();
    }
  }

  function resetUsage(k) {
    return confirmAction({
      title: "重設用量",
      message: `要把「${k.name}」目前視窗的用量歸零嗎？`,
      detail: "冷卻會立刻解除，這把金鑰可以馬上繼續使用。歷史紀錄仍然保留在儀表板。",
      confirmLabel: "重設用量",
      action: async () => {
        const r = await api("POST", `/keys/${k.id}/reset-usage`, {});
        toastOk(`「${k.name}」的用量已重設。`);
        replaceKey(r.key);
      },
    });
  }

  function revoke(k) {
    return confirmAction({
      title: "撤銷 API Key",
      message: `確定要撤銷「${k.name}」（${k.display}）嗎？`,
      detail: "撤銷後，使用這把金鑰的請求會立刻被拒絕，而且無法復原。只是想暫停的話，關掉「啟用」開關就可以。",
      confirmLabel: "撤銷金鑰",
      danger: true,
      action: async () => {
        const r = await api("DELETE", "/keys/" + k.id, {});
        if (expandedId === k.id) { expandedId = null; editor = null; }
        toastOk(`已撤銷「${k.name}」。`);
        replaceKey(r.key);
      },
    });
  }

  // ---------------------------------------------------------------- limit inputs (editor + create)
  function limitInputs(custom) {
    const inputs = {};
    const grid = h("div", {class: "limits-grid", dataset: {field: "custom_limits"}},
      tiers.limit_fields.map((name) => {
        const [label] = LIMIT_LABELS[name] || [name];
        const input = h("input", {class: "input", type: "number", min: "0", step: "1", inputmode: "numeric",
          "aria-label": label, value: custom && custom[name] != null ? String(custom[name]) : ""});
        inputs[name] = input;
        return h("label", {class: "limit-row"}, h("span", {}, label), input);
      }));
    return {
      el: grid,
      setTier(tierName) {
        const base = tiers.tiers[tierName || tiers.default_tier] || {};
        for (const [name, input] of Object.entries(inputs)) {
          input.placeholder = base[name] === 0 ? "等級值：不限" : `等級值：${fmtCompact(base[name])}`;
        }
      },
      /** The custom_limits object, or null when every field is empty. */
      value() {
        const out = {};
        for (const [name, input] of Object.entries(inputs)) {
          const raw = input.value.trim();
          if (raw !== "") out[name] = Number(raw);
        }
        return Object.keys(out).length ? out : null;
      },
      clear() { for (const input of Object.values(inputs)) input.value = ""; },
    };
  }

  // ---------------------------------------------------------------- model allowlist (editor + create)
  let backendModels = null; // promise of the backend's model ids (fetched once per mount)
  function loadBackendModels() {
    if (!backendModels) {
      backendModels = api("GET", "/backend/models")
        .then((r) => (r.models || []).map((m) => (typeof m === "string" ? m : m && m.id)).filter(Boolean))
        .catch(() => []);
    }
    return backendModels;
  }
  /** Comma-separated input + clickable chips of the backend's models. Empty = all models. */
  function modelInput(current) {
    const input = h("input", {class: "input mono", name: "models", autocomplete: "off", spellcheck: "false",
      placeholder: "留空 = 全部模型", value: (current || []).join(", ")});
    const chips = h("div", {class: "chips"});
    const parse = () => [...new Set(input.value.split(",").map((x) => x.trim()).filter(Boolean))];
    const render = (ids) => {
      const on = new Set(parse());
      clear(chips, ids.map((id) => h("button", {type: "button", class: "chip chip-btn" + (on.has(id) ? " chip-on" : ""),
        onclick: () => {
          const list = parse();
          const next = list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
          input.value = next.join(", ");
          input.dispatchEvent(new Event("input", {bubbles: true}));
          render(ids);
        }}, id)));
    };
    loadBackendModels().then(render);
    input.addEventListener("input", () => loadBackendModels().then(render));
    return {
      el: h("div", {}, field("可用模型", input, {hint: "逗號分隔；留空 = 全部（預設）。點下方後端模型可加入／移除。"}), chips),
      /** The list, or null for "all models". */
      value() { const v = parse(); return v.length ? v : null; },
    };
  }

  // ---------------------------------------------------------------- inline editor
  function buildEditor(k) {
    const revoked = k.state === "revoked";
    const ed = {id: k.id, el: null, dirty: false, sync: () => {}};
    const info = dl([
      ["金鑰 ID", h("span", {class: "btn-row"}, h("code", {}, k.id), copyButton(k.id, "金鑰 ID"))],
      ["建立時間", fmtDateTime(k.created_at)],
      ["最後使用", k.last_used_at ? `${fmtDateTime(k.last_used_at)}（${fmtAgo(k.last_used_at)}）` : "從未使用"],
      k.usage_reset_at ? ["上次重設用量", fmtDateTime(k.usage_reset_at)] : null,
      k.revoked_at ? ["撤銷時間", fmtDateTime(k.revoked_at)] : null,
      ["累計用量", `${fmtCompact(k.usage.all.requests)} 次請求 · 輸入 ${fmtCompact(k.usage.all.input)} · 輸出 ${fmtCompact(k.usage.all.output)}`],
      k.sig_key_id ? ["簽章金鑰 ID", h("code", {}, k.sig_key_id)] : null,
    ]);
    if (revoked) {
      ed.el = h("div", {class: "editor"}, alertBox("info", "這把金鑰已撤銷", "已撤銷的金鑰不能再修改或恢復，只保留紀錄。"),
        h("div", {class: "editor-grid"}, h("fieldset", {}, h("legend", {}, "資訊"), info),
          h("fieldset", {}, h("legend", {}, "撤銷前的限制"),
            h("p", {class: "muted small"}, `${k.effective_tier}：${tierSummary(k.limits, tiers.window_hours)}`))));
      return ed;
    }

    const name = h("input", {class: "input", name: "name", maxlength: "60", required: true, value: k.name});
    const note = h("input", {class: "input", name: "note", value: k.note || "", placeholder: "例如：使用者、用途、聯絡方式"});
    const expires = h("input", {class: "input", type: "datetime-local", name: "expires_at", value: toLocalInput(k.expires_at)});
    const tierSel = select(tierOptions(), k.tier || "", {name: "tier"});
    const tierInfo = h("p", {class: "field-hint"});
    const limits = limitInputs(k.custom_limits);
    const models = modelInput(k.models);
    const enc = select(ENCRYPTION_OPTIONS, k.encryption, {name: "encryption"});
    const sig = h("textarea", {class: "input mono", name: "sig_public_key", rows: "2", spellcheck: "false",
      placeholder: SIG_PLACEHOLDER});
    sig.value = k.sig_public_key || "";
    const sigField = field("使用者的簽章公鑰", sig, {hint: SIG_HINT});

    ed.sync = () => {
      const t = tierSel.value || tiers.default_tier;
      tierInfo.textContent = tierSummary(tiers.tiers[t], tiers.window_hours);
      limits.setTier(tierSel.value);
      sigField.hidden = enc.value !== "required" && !sig.value;
    };
    tierSel.addEventListener("change", ed.sync);
    enc.addEventListener("change", ed.sync);

    const save = button("儲存變更", {kind: "primary", type: "submit"});
    const form = h("form", {class: "editor", novalidate: true},
      h("div", {class: "editor-grid"},
        h("fieldset", {}, h("legend", {}, "基本資料"),
          field("名稱", name),
          field("備註", note),
          field("到期時間（選填）", expires, {hint: "留空 = 永不過期。"}),
          models.el,
          h("div", {class: "editor-info"}, info)),
        h("fieldset", {}, h("legend", {}, "用量限制"),
          field("等級", tierSel), tierInfo,
          h("div", {class: "limits-head"}, h("strong", {}, "這把金鑰的自訂限制"),
            button("清除自訂", {small: true, kind: "ghost", onclick: () => { limits.clear(); ed.dirty = true; }})),
          h("p", {class: "field-hint"}, "留空 = 沿用等級的值；填 0 = 這一項不限制。"),
          limits.el),
        h("fieldset", {}, h("legend", {}, "加密"),
          field("端對端加密", enc, {hint: "可選：一般 /v1 與加密 /e2e/v1 都能用。必須加密：只接受加密路徑。"}),
          sigField)),
      h("div", {class: "editor-foot"},
        button("重設用量", {iconName: "reset", onclick: () => resetUsage(k)}),
        button("撤銷金鑰", {iconName: "trash", kind: "danger-outline", onclick: () => revoke(k)}),
        h("div", {class: "spacer"}),
        button("取消", {onclick: () => toggleExpand(k.id)}),
        save));
    form.addEventListener("input", () => { ed.dirty = true; });
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      clearFieldErrors(form);
      const body = {};
      if (name.value.trim() !== k.name) body.name = name.value.trim();
      if (note.value !== (k.note || "")) body.note = note.value;
      if ((tierSel.value || null) !== (k.tier || null)) body.tier = tierSel.value || null;
      if (enc.value !== k.encryption) body.encryption = enc.value;
      if ((sig.value.trim() || null) !== (k.sig_public_key || null)) body.sig_public_key = sig.value.trim() || null;
      const bad = body.sig_public_key ? sigProblem(body.sig_public_key) : null;
      if (bad) { showFieldError(form, {field: "sig_public_key", message: bad}); return; }
      const exp = fromLocalInput(expires.value);
      if (toLocalInput(exp) !== toLocalInput(k.expires_at)) body.expires_at = exp;
      const custom = limits.value();
      if (JSON.stringify(custom || null) !== JSON.stringify(k.custom_limits || null)) body.custom_limits = custom;
      const mlist = models.value();
      if (JSON.stringify(mlist || []) !== JSON.stringify(k.models || [])) body.models = mlist || [];
      if (!Object.keys(body).length) {
        toast("沒有需要儲存的變更。", {kind: "info"});
        return;
      }
      busy(save, async () => {
        try {
          const r = await api("PATCH", "/keys/" + k.id, body);
          toastOk(`「${r.key.name}」已儲存。`);
          expandedId = null;
          editor = null;
          replaceKey(r.key);
        } catch (e) {
          if (!showFieldError(form, e)) toastError(e, "沒有儲存");
        }
      });
    });
    ed.el = form;
    ed.sync();
    return ed;
  }

  // ---------------------------------------------------------------- create
  function createDialog() {
    if (!tiers) return;
    const name = h("input", {class: "input", name: "name", maxlength: "60", required: true, autocomplete: "off",
      placeholder: "例如：小明的筆電"});
    const note = h("input", {class: "input", name: "note", autocomplete: "off", placeholder: "選填"});
    const tierSel = select(tierOptions(), "", {name: "tier"});
    const tierInfo = h("span", {class: "field-hint"});
    const enc = select(ENCRYPTION_OPTIONS, "optional", {name: "encryption"});
    const sig = h("textarea", {class: "input mono", name: "sig_public_key", rows: "2", spellcheck: "false",
      placeholder: SIG_PLACEHOLDER});
    const sigField = field("使用者的簽章公鑰", sig, {hint: SIG_HINT});
    const encNote = h("div", {"aria-live": "polite"});
    let encChecked = false;
    const expires = h("input", {class: "input", type: "datetime-local", name: "expires_at"});
    const limits = limitInputs(null);
    const models = modelInput([]);
    const sync = () => {
      tierInfo.textContent = tierSummary(tiers.tiers[tierSel.value || tiers.default_tier], tiers.window_hours);
      limits.setTier(tierSel.value);
      sigField.hidden = enc.value !== "required";
      encNote.hidden = enc.value !== "required";
      if (enc.value === "required" && !encChecked) {
        encChecked = true;
        decryptorState().then((st) => clear(encNote, decryptorNote(st)));
      }
    };
    tierSel.addEventListener("change", sync);
    enc.addEventListener("change", sync);
    sync();

    formDialog({
      title: "建立 API Key",
      submitLabel: "建立金鑰",
      body: [
        field("名稱", name, {hint: "給自己辨認用，建議寫使用者或裝置。最多 60 個字。"}),
        field("備註", note),
        h("div", {class: "form-row"},
          h("div", {}, field("等級", tierSel), tierInfo),
          field("端對端加密", enc, {hint: "必須加密：只接受用戶端用 llmop SDK 加密的請求，Cloudflare 與閘道看不到內容。"})),
        sigField, encNote,
        h("details", {class: "details"}, h("summary", {}, "進階：到期時間、可用模型與自訂限制"),
          field("到期時間", expires, {hint: "留空 = 永不過期。"}),
          models.el,
          h("p", {class: "field-hint"}, "自訂限制：留空 = 沿用等級的值；填 0 = 這一項不限制。"),
          limits.el),
      ],
      onSubmit: async (form) => {
        if (!name.value.trim()) {
          showFieldError(form, {field: "name", message: "請輸入名稱。"});
          return false;
        }
        const body = {name: name.value.trim(), note: note.value, tier: tierSel.value || null, encryption: enc.value};
        if (enc.value === "required") {
          body.sig_public_key = sig.value.trim() || null;
          const bad = body.sig_public_key ? sigProblem(body.sig_public_key)
            : "「必須加密」要先貼上用戶端的簽章公鑰（他執行 llmop client prepare 得到的 43 個字元）。";
          if (bad) { showFieldError(form, {field: "sig_public_key", message: bad}); return false; }
        }
        if (expires.value) body.expires_at = fromLocalInput(expires.value);
        const custom = limits.value();
        if (custom) body.custom_limits = custom;
        const mlist = models.value();
        if (mlist) body.models = mlist;
        const r = await api("POST", "/keys", body);
        load();
        secretDialog(r.key, r.secret);
        return true;
      },
    });
  }

  // The only time the secret is visible.
  function secretDialog(key, secret) {
    const infoHost = h("div", {class: "share"}, loadingBlock(2));
    const done = button("我已複製，關閉", {kind: "primary", onclick: () => ctl.close()});
    const ctl = openDialog({
      title: "API Key 已建立",
      dismissable: false,
      body: [
        alertBox("warn", "這把金鑰只會顯示這一次", "關閉這個視窗後就無法再看到完整金鑰。請現在複製並交給使用者；遺失的話只能撤銷後重新建立。"),
        h("div", {class: "field"}, h("span", {class: "field-label"}, `「${key.name}」的 API Key`),
          h("div", {class: "copy-box copy-box-lg"}, h("code", {class: "copy-value"}, secret),
            copyButton(secret, " API Key", {label: "複製", kind: "primary"}))),
        infoHost,
      ],
      footer: [done],
    });
    api("GET", "/status?probe=0").then((s) => {
      const ready = s.tunnel.status === "ready" && s.tunnel.v1_url;
      const base = ready ? s.tunnel.v1_url : s.local.v1_url;
      if (key.encryption === "required") {
        const online = ((s.decryptor && s.decryptor.online) || []).filter((x) => (x.models || []).length);
        const fps = online.flatMap((x) => x.key_ids || []);
        const link = ready ? s.tunnel.base_url : null;
        clear(infoHost,
          h("div", {class: "share-head"}, h("strong", {}, "給用戶端（加密）")),
          dl([
            ["API 連結", link ? h("span", {class: "btn-row"}, h("code", {class: "break"}, link), copyButton(link, "API 連結"))
              : h("span", {class: "muted"}, "公開通道目前關閉：到「連線」頁打開後再複製")],
            [`${D}指紋`, fps.length ? h("span", {class: "btn-row"}, h("code", {}, fps[0]), copyButton(fps[0], "指紋"))
              : h("span", {class: "crit-text"}, `目前沒有${D}上線（或 0 個模型）：用戶端會連不上，先到「連線」頁處理`)],
          ]),
          h("p", {class: "field-hint"}, "用戶端執行：llmop client add --profile <名稱> --api-link <API 連結> --fingerprint <指紋> --test，" +
            "再貼上這把 key。指紋請用另一個管道給。"));
        return;
      }
      const text = `Base URL: ${base}\nAPI Key: ${secret}` + (s.backend.model ? `\nModel: ${s.backend.model}` : "");
      clear(infoHost,
        h("div", {class: "share-head"}, h("strong", {}, "給使用者的連線資訊"),
          copyButton(text, "連線資訊", {label: "複製全部"})),
        dl([
          ["Base URL", h("code", {class: "break"}, base)],
          ["Model", s.backend.model ? h("code", {}, s.backend.model) : h("span", {class: "muted"}, "尚未選擇模型")],
        ]),
        ready ? null : h("p", {class: "field-hint"}, "公開通道目前關閉，上面是本機位址（只有這台電腦能用）。要給外面的人使用，請先到「連線」頁打開通道。"));
    }).catch(() => clear(infoHost));
    return ctl;
  }

  load();
  return {
    refresh: (auto) => load(auto),
    destroy() { destroyed = true; },
  };
}
