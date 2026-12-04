// Shared helpers of the admin page: DOM building, the JSON API client, formatting,
// toasts, dialogs and small widgets. See docs/ADMIN_API.md for the API.
// Every string from the server is put in the page as text (no HTML sinks).

const SVG_NS = "http://www.w3.org/2000/svg";
const PROPS = new Set(["value", "checked", "disabled", "selected", "hidden", "readOnly", "required",
  "open", "tabIndex", "colSpan", "htmlFor", "placeholder", "title", "type", "name", "id"]);

// ------------------------------------------------------------------ DOM
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function appendKids(el, kids) {
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false || kid === "") continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
}

/** h("div", {class: "x", onclick: fn}, child, "text", [more]) */
export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  appendKids(el, kids);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) {
      if (PROPS.has(k) && v === false) el[k] = false;
      continue;
    }
    if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);   // (null is skipped above)
    else if (k === "style") for (const [p, val] of Object.entries(v)) el.style.setProperty(p, val);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (PROPS.has(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  return el;
}

export function svg(tag, attrs, ...kids) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null && v !== false) el.setAttribute(k, v);
  for (const kid of kids.flat()) {
    if (kid != null) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export function icon(name, cls = "") {
  return svg("svg", {class: ("icon " + cls).trim(), "aria-hidden": "true", focusable: "false"},
    svg("use", {href: "#i-" + name}));
}

export function clear(el, ...kids) {
  el.replaceChildren();
  appendKids(el, kids);
  return el;
}

// ------------------------------------------------------------------ API
let csrf = null;
let onLoggedOut = null;

export function setCsrf(token) { csrf = token || null; }
export function onUnauthorized(fn) { onLoggedOut = fn; }

export class ApiError extends Error {
  constructor(status, code, message, field, retryAfter) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.field = field || null;
    this.retryAfter = retryAfter || null;
  }
}

export function qs(params) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) if (v != null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? "?" + s : "";
}

/** api("GET", "/keys") / api("PATCH", "/keys/" + id, {enabled: false}). Throws ApiError. */
export async function api(method, path, body) {
  const opts = {method, headers: {Accept: "application/json"}, credentials: "same-origin", cache: "no-store"};
  if (method !== "GET") {
    opts.headers["Content-Type"] = "application/json";
    opts.headers["X-CSRF-Token"] = csrf || "";
    opts.body = JSON.stringify(body === undefined ? {} : body);
  }
  let res;
  try {
    res = await fetch("/admin/api" + path, opts);
  } catch (e) {
    throw new ApiError(0, "network", "連不上 llmop 伺服器，請確認它還在執行。");
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) {
    const err = (data && data.error) || {};
    const error = new ApiError(res.status, err.code || "http_" + res.status,
      err.message || "HTTP " + res.status, err.field, Number(res.headers.get("Retry-After")) || null);
    if (res.status === 401 && error.code === "not_logged_in" && onLoggedOut) onLoggedOut();
    throw error;
  }
  return data || {};
}

// ------------------------------------------------------------------ labels
// The decryptor (formerly "worker") - same names as src/llmop/terms.py (a test checks it).
export const TERMS = {decryptor: "解密端", decryptorEn: "decryptor"};
export const KEY_STATES = {
  active: ["使用中", "good"],
  disabled: ["已停用", "neutral"],
  expired: ["已過期", "warn"],
  revoked: ["已撤銷", "crit"],
};
export const TUNNEL_STATES = {
  off: ["關閉", "neutral"],
  starting: ["啟動中", "warn"],
  ready: ["已連線", "good"],
  error: ["錯誤", "crit"],
  stopped: ["已停止", "neutral"],
};
export const COOLDOWN_REASONS = {
  input_tokens: "輸入 tokens 已用完",
  output_tokens: "輸出 tokens 已用完",
  requests_per_window: "視窗內請求數已用完",
  requests_per_minute: "每分鐘請求數過多",
};
export const LIMIT_LABELS = {
  requests_per_minute: ["每分鐘請求數", "次／分"],
  max_concurrent: ["同時進行的請求", "個"],
  input_tokens_per_window: ["輸入 tokens（每視窗）", "tokens"],
  output_tokens_per_window: ["輸出 tokens（每視窗）", "tokens"],
  requests_per_window: ["請求數（每視窗）", "次"],
  max_output_tokens: ["單次回覆的輸出上限", "tokens"],
  priority: ["佇列優先序（1 最先）", ""],
};
const ERROR_HINTS = {
  invalid_json: "送出的資料格式不正確。",
  invalid_config: "這個變更會讓設定檔失效，所以沒有儲存。",
  bad_password: "密碼不正確。",
  csrf_failed: "頁面已過期，請重新整理後再試一次。",
  not_found: "找不到這個項目，可能已經被移除。",
  password_not_set: "尚未設定管理密碼，請在終端機執行 llmop set-password。",
  key_revoked: "這把金鑰已撤銷，不能再修改。",
  no_config_file: "伺服器沒有使用設定檔，無法儲存。",
  tunnel_unavailable: "通道目前無法使用。",
  no_api_link: "公開路徑目前無法使用。",
  no_backend: "尚未設定 LLM 後端。",
  request_too_large: "送出的資料太大。",
  too_many_attempts: "嘗試次數過多，請稍後再試。",
  tunnel_failed: "cloudflared 沒有成功啟動。",
  backend_error: "LLM 後端沒有回應或回報錯誤。",
};

// ------------------------------------------------------------------ formatting
const pad = (n) => String(n).padStart(2, "0");
export const nowSec = () => Date.now() / 1000;

export function fmtInt(n) {
  return n == null || Number.isNaN(Number(n)) ? "–" : Math.round(Number(n)).toLocaleString("en-US");
}

/** 1284 → "1,284"; 12900 → "12.9K"; 8000000 → "8M". */
export function fmtCompact(n) {
  if (n == null || Number.isNaN(Number(n))) return "–";
  const v = Number(n), a = Math.abs(v);
  if (a < 10000) return fmtInt(v);
  for (const [size, unit] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]]) {
    if (a >= size) {
      const x = v / size, ax = Math.abs(x);
      const s = ax >= 100 ? x.toFixed(0) : ax >= 10 ? x.toFixed(1) : x.toFixed(2);
      return (s.includes(".") ? s.replace(/0+$/, "").replace(/\.$/, "") : s) + unit;
    }
  }
  return fmtInt(v);
}

export function fmtDateTime(ts) {
  if (!ts) return "–";
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fmtClock(ts, seconds = false) {
  if (!ts) return "–";
  const d = new Date(ts * 1000);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}` + (seconds ? ":" + pad(d.getSeconds()) : "");
}

/** Today → "14:05", another day → "12/03 14:05". */
export function fmtWhen(ts, seconds = false) {
  if (!ts) return "–";
  const d = new Date(ts * 1000), today = new Date();
  if (d.getFullYear() !== today.getFullYear()) return fmtDateTime(ts);
  const sameDay = d.toDateString() === today.toDateString();
  return (sameDay ? "" : `${pad(d.getMonth() + 1)}/${pad(d.getDate())} `) + fmtClock(ts, seconds);
}

export function fmtAgo(ts) {
  if (!ts) return "從未";
  const s = nowSec() - ts;
  if (s < 45) return "剛剛";
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} 分鐘前`;
  if (s < 86400) return `${Math.round(s / 3600)} 小時前`;
  if (s < 86400 * 30) return `${Math.round(s / 86400)} 天前`;
  return fmtDateTime(ts).slice(0, 10);
}

export function fmtDuration(sec) {
  if (sec == null) return "–";
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s} 秒`;
  if (s < 3600) return `${Math.floor(s / 60)} 分鐘`;
  const hr = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (s < 86400) return m ? `${hr} 小時 ${m} 分` : `${hr} 小時`;
  const d = Math.floor(s / 86400), rh = Math.floor((s % 86400) / 3600);
  return rh ? `${d} 天 ${rh} 小時` : `${d} 天`;
}

/** Remaining seconds → "4:59:45" / "21:05". */
export function fmtCountdown(sec) {
  const s = Math.max(0, Math.ceil(sec));
  const hr = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return hr ? `${hr}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`;
}

export function fmtMs(ms) {
  if (ms == null) return "–";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)} 秒`;
  return `${Math.floor(ms / 60000)} 分 ${pad(Math.round((ms % 60000) / 1000))} 秒`;
}

export function fmtHours(hours) {
  const v = Number(hours);
  return Number.isInteger(v) ? String(v) : String(Math.round(v * 100) / 100);
}

// ------------------------------------------------------------------ toasts
const TOAST_ICONS = {success: "check-circle", error: "x-circle", warn: "alert", info: "info"};

// A modal <dialog> covers everything outside it, so while one is open the toast list
// lives inside the topmost dialog (it is position: fixed either way).
function placeToasts(leaving = null) {
  const box = $("#toasts");
  const open = $$("dialog[open]").filter((d) => d !== leaving);
  const host = open.length ? open[open.length - 1] : document.body;
  if (box.parentElement !== host) host.append(box);
  return box;
}

export function toast(message, {kind = "info", title = null, timeout = null} = {}) {
  const box = placeToasts();
  const el = h("div", {class: `toast toast-${kind}`, role: kind === "error" ? "alert" : "status"},
    icon(TOAST_ICONS[kind] || "info"),
    h("div", {class: "toast-text"}, title ? h("strong", {}, title) : null, h("span", {}, message)),
    h("button", {class: "btn icon-btn btn-ghost btn-sm", type: "button", "aria-label": "關閉通知",
      onclick: () => dismiss()}, icon("x")));
  let timer = null;
  function dismiss() {
    clearTimeout(timer);
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 180);
  }
  box.append(el);
  while (box.children.length > 4) box.firstElementChild.remove();
  timer = setTimeout(dismiss, timeout || (kind === "error" ? 9000 : 4500));
  return dismiss;
}

export const toastOk = (message, title = null) => toast(message, {kind: "success", title});

/** Shows an API error. The server's message is shown as is, under a Chinese headline. */
export function toastError(err, title = "操作沒有完成") {
  if (err && err.code === "not_logged_in") return;
  if (!(err instanceof ApiError)) {
    console.error(err);
    toast(String((err && err.message) || err), {kind: "error", title});
    return;
  }
  const hint = ERROR_HINTS[err.code];
  toast(hint && err.code !== "network" ? `${hint} ${err.message}` : err.message, {kind: "error", title});
}

// ------------------------------------------------------------------ small widgets
export function badge(text, kind = "neutral", {dot = true, title = null} = {}) {
  return h("span", {class: `badge badge-${kind}`, title}, dot ? h("span", {class: "dot", "aria-hidden": "true"}) : null, text);
}

export function button(label, {kind = "", iconName = null, onclick = null, type = "button", small = false,
  title = null, disabled = false, cls = ""} = {}) {
  return h("button", {type, title, disabled,
    class: ["btn", kind && "btn-" + kind, small && "btn-sm", cls].filter(Boolean).join(" "), onclick},
  iconName ? icon(iconName) : null, label ? h("span", {}, label) : null);
}

export function iconButton(iconName, label, onclick, {kind = "ghost", small = true} = {}) {
  return h("button", {type: "button", class: `btn icon-btn btn-${kind}${small ? " btn-sm" : ""}`,
    "aria-label": label, title: label, onclick}, icon(iconName));
}

/** Runs an async action with the button disabled and showing a spinner. */
export async function busy(btn, fn) {
  if (!btn) return fn();
  if (btn.disabled) return undefined;
  btn.disabled = true;
  btn.classList.add("is-busy");
  try {
    return await fn();
  } finally {
    btn.disabled = false;
    btn.classList.remove("is-busy");
  }
}

/** An on/off switch (role="switch"). onChange(next, el) may return a promise; on failure it flips back. */
export function switchEl({checked, label, onChange, disabled = false, errorTitle = undefined}) {
  const el = h("button", {type: "button", class: "switch", role: "switch", "aria-checked": String(!!checked),
    "aria-label": label, title: label, disabled}, h("span", {class: "switch-knob", "aria-hidden": "true"}));
  el.addEventListener("click", async () => {
    const next = el.getAttribute("aria-checked") !== "true";
    el.setAttribute("aria-checked", String(next));
    if (!onChange) return;
    el.disabled = true;
    el.classList.add("is-busy");
    try {
      await onChange(next, el);
    } catch (e) {
      el.setAttribute("aria-checked", String(!next));
      toastError(e, errorTitle);
    } finally {
      el.disabled = false;
      el.classList.remove("is-busy");
    }
  });
  return el;
}
export const switchValue = (el) => el.getAttribute("aria-checked") === "true";

export function select(options, value, attrs = {}) {
  const el = h("select", {class: "input select", ...attrs},
    options.map(([v, label]) => h("option", {value: v}, label)));
  el.value = value == null ? "" : String(value);
  return el;
}

export function field(label, control, {hint = null, cls = ""} = {}) {
  return h("label", {class: ("field " + cls).trim()},
    h("span", {class: "field-label"}, label), control, hint ? h("span", {class: "field-hint"}, hint) : null);
}

export async function copyText(text, what = "內容") {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = h("textarea", {class: "sr-only", readOnly: true, "aria-hidden": "true"});
      ta.value = text;
      document.body.append(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      if (!ok) throw new Error("copy failed");
    }
    toast(`已複製${what}`, {kind: "success", timeout: 2000});
    return true;
  } catch (e) {
    toast("瀏覽器不允許自動複製，請手動選取文字後複製。", {kind: "warn"});
    return false;
  }
}

export function copyButton(getText, what = "內容", {label = null, kind = "", onCopy = null} = {}) {
  const btn = h("button", {type: "button", "aria-label": "複製" + what, title: "複製" + what,
    class: ["btn", "btn-sm", kind && "btn-" + kind, label ? "" : "icon-btn"].filter(Boolean).join(" ")},
  icon("copy"), label ? h("span", {}, label) : null);
  btn.addEventListener("click", async () => {
    const ok = await copyText(typeof getText === "function" ? getText() : getText, what);
    if (!ok) return;
    if (onCopy) Promise.resolve().then(onCopy).catch(() => {});
    const use = btn.querySelector("use");
    use.setAttribute("href", "#i-check");
    btn.classList.add("copied");
    setTimeout(() => { use.setAttribute("href", "#i-copy"); btn.classList.remove("copied"); }, 1500);
  });
  return btn;
}

/**
 * A read-only value with a copy button. `masked` is what is shown until the eye button is
 * pressed (for links that contain the secret path); copy always copies the real value.
 */
export function copyBox(value, {what = "內容", masked = null, onCopy = null} = {}) {
  const code = h("code", {class: "copy-value"}, masked || value);
  const box = h("div", {class: "copy-box"}, code);
  if (masked && masked !== value) {
    let shown = false;
    const eye = iconButton("eye", "顯示完整連結", () => {
      shown = !shown;
      code.textContent = shown ? value : masked;
      eye.querySelector("use").setAttribute("href", shown ? "#i-eye-off" : "#i-eye");
      eye.setAttribute("aria-label", shown ? "隱藏秘密路徑" : "顯示完整連結");
      eye.title = eye.getAttribute("aria-label");
    });
    box.append(eye);
  }
  box.append(copyButton(value, what, {onCopy}));
  return box;
}

/** Hides the secret path of a public link: https://host/AbC•••••/v1 */
export function maskGate(full, prefix) {
  if (!full || !prefix || !full.startsWith(prefix + "/")) return full;
  const rest = full.slice(prefix.length + 1);
  const gate = rest.split("/")[0];
  return `${prefix}/${gate.slice(0, 3)}••••••${rest.slice(gate.length)}`;
}

/**
 * Usage meter: "1.18M / 8M" with a bar. limit 0 = no limit (no bar, the number alone).
 * The bar turns amber from 75 % and red from 95 %; the state is also written out.
 */
export function meter(used, limit, {label = null, compact = true} = {}) {
  const f = compact ? fmtCompact : fmtInt;
  const u = Number(used) || 0, l = Number(limit) || 0;
  const head = h("div", {class: "meter-head"}, label ? h("span", {class: "meter-label"}, label) : null);
  if (!l) {
    head.append(h("span", {class: "meter-num"}, h("strong", {}, f(u)), h("span", {class: "muted"}, " ／ 不限")));
    return h("div", {class: "meter-wrap meter-unlimited", title: `${fmtInt(u)}（沒有上限）`}, head);
  }
  const pct = Math.min(100, (u / l) * 100);
  const level = u >= l ? "crit" : pct >= 75 ? "warn" : "ok";
  head.append(h("span", {class: "meter-num"}, h("strong", {}, f(u)), h("span", {class: "muted"}, ` ／ ${f(l)}`)),
    h("span", {class: `meter-pct meter-pct-${level}`}, u >= l ? "已用完" : pct > 0 && pct < 1 ? "<1%" : `${Math.floor(pct)}%`));
  return h("div", {class: "meter-wrap", title: `${fmtInt(u)} / ${fmtInt(l)}`}, head,
    h("div", {class: `meter meter-${level}`, role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(l),
      "aria-valuenow": String(Math.min(u, l)), "aria-label": label || "用量"},
    h("div", {class: "meter-fill", style: {width: (u > 0 ? Math.max(pct, 1.5) : 0) + "%"}})));
}

export function emptyState(iconName, title, text, action = null) {
  return h("div", {class: "empty"}, h("div", {class: "empty-icon"}, icon(iconName)),
    h("h3", {}, title), text ? h("p", {class: "muted"}, text) : null, action);
}

export function loadingBlock(lines = 3) {
  return h("div", {class: "skeleton-block", role: "status", "aria-label": "載入中"},
    Array.from({length: lines}, (_, i) => h("div", {class: "skeleton", style: {width: `${[92, 78, 60, 85, 50][i % 5]}%`}})));
}

export function errorBlock(err, retry) {
  return h("div", {class: "empty empty-error", role: "alert"}, h("div", {class: "empty-icon"}, icon("alert")),
    h("h3", {}, "資料載入失敗"), h("p", {class: "muted"}, (err && err.message) || String(err)),
    retry ? button("再試一次", {iconName: "refresh", onclick: retry}) : null);
}

export function alertBox(kind, title, text = null) {
  const icons = {warn: "alert", crit: "x-circle", info: "info", good: "check-circle"};
  return h("div", {class: `alert alert-${kind}`, role: kind === "crit" ? "alert" : "note"}, icon(icons[kind] || "info"),
    h("div", {}, title ? h("strong", {}, title) : null, text ? h("p", {}, text) : null));
}

export function card(title, {desc = null, actions = null, cls = "", iconName = null} = {}, ...body) {
  return h("section", {class: ("card " + cls).trim()},
    title ? h("header", {class: "card-head"},
      h("div", {class: "card-title"}, iconName ? icon(iconName) : null,
        h("div", {}, h("h2", {}, title), desc ? h("p", {class: "muted"}, desc) : null)),
      actions ? h("div", {class: "card-actions"}, actions) : null) : null,
    body);
}

export function dl(rows) {
  return h("dl", {class: "dl"}, rows.filter(Boolean).map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}

// ------------------------------------------------------------------ dialogs
let openDialogs = 0;
export const dialogOpen = () => openDialogs > 0;

/** Opens a modal <dialog>. Returns {el, close(result)}; onClose(result) runs after it closed. */
export function openDialog({title, body, footer = null, size = "md", dismissable = true, onClose = null}) {
  let result;
  const dlg = h("dialog", {class: `dialog dialog-${size}`});
  const ctl = {el: dlg, close(r) { result = r; dlg.close(); }};
  appendKids(dlg, [
    h("header", {class: "dialog-head"}, h("h2", {}, title),
      dismissable ? iconButton("x", "關閉", () => ctl.close()) : null),
    h("div", {class: "dialog-body"}, body),
    footer ? h("footer", {class: "dialog-foot"}, footer) : null]);
  dlg.addEventListener("cancel", (e) => { if (!dismissable) e.preventDefault(); });
  let downOnBackdrop = false;
  dlg.addEventListener("mousedown", (e) => { downOnBackdrop = e.target === dlg; });
  dlg.addEventListener("click", (e) => { if (dismissable && downOnBackdrop && e.target === dlg) ctl.close(); });
  dlg.addEventListener("close", () => {
    openDialogs -= 1;
    placeToasts(dlg);          // move the toasts out before this dialog goes away
    dlg.remove();
    if (onClose) onClose(result);
  });
  document.body.append(dlg);
  openDialogs += 1;
  dlg.showModal();
  placeToasts();
  return ctl;
}

/**
 * Asks before a destructive action. `action` runs when confirmed (the button shows a
 * spinner); an API error is shown as a toast and the dialog stays open.
 * Resolves with the action's result, or undefined when cancelled.
 */
export function confirmAction({title, message, detail = null, confirmLabel = "確定", danger = false, action}) {
  return new Promise((resolve) => {
    const ok = button(confirmLabel, {kind: danger ? "danger" : "primary"});
    const cancel = button("取消", {onclick: () => ctl.close()});
    const ctl = openDialog({
      title, size: "sm",
      body: [h("p", {}, message), detail ? h("p", {class: "muted small"}, detail) : null],
      footer: [cancel, ok],
      onClose: resolve,
    });
    ok.addEventListener("click", () => busy(ok, async () => {
      try {
        const r = action ? await action() : true;
        ctl.close(r === undefined ? true : r);
      } catch (e) {
        toastError(e);
      }
    }));
    cancel.focus();
  });
}

/**
 * A dialog with a form. onSubmit(form) may throw an ApiError: an error with `field` is shown
 * under that input (matched by its name), anything else as a toast. A truthy return closes.
 */
let formSeq = 0;
export function formDialog({title, body, submitLabel = "儲存", size = "md", onSubmit, onClose = null}) {
  formSeq += 1;
  const id = "dialog-form-" + formSeq;
  const submit = button(submitLabel, {kind: "primary", type: "submit"});
  submit.setAttribute("form", id);
  const form = h("form", {class: "form", id, novalidate: true}, body);
  const ctl = openDialog({title, body: form, size, onClose,
    footer: [button("取消", {onclick: () => ctl.close()}), submit]});
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    clearFieldErrors(form);
    busy(submit, async () => {
      try {
        const r = await onSubmit(form);
        if (r) ctl.close(r);
      } catch (err) {
        if (!showFieldError(form, err)) toastError(err);
      }
    });
  });
  const first = form.querySelector("input:not([type=hidden]), select, textarea");
  if (first) first.focus();
  return ctl;
}

export function clearFieldErrors(root) {
  $$(".field-error.auto", root).forEach((el) => el.remove());
  $$(".invalid", root).forEach((el) => el.classList.remove("invalid"));
}

/** Marks the input whose name matches err.field and writes the message under it. */
export function showFieldError(root, err, fallbackName = null) {
  const name = (err && err.field) || fallbackName;
  if (!name) return false;
  const input = root.querySelector(`[name="${CSS.escape(name)}"]`) ||
    root.querySelector(`[data-field~="${CSS.escape(name)}"]`);
  if (!input) return false;
  setFieldError(input, err.message);
  return true;
}

export function setFieldError(input, message) {
  input.classList.add("invalid");
  const host = input.closest(".field") || input.parentElement;
  host.append(h("span", {class: "field-error auto", role: "alert"}, message));
  input.focus();
  input.addEventListener("input", () => {
    input.classList.remove("invalid");
    $$(".field-error.auto", host).forEach((el) => el.remove());
  }, {once: true});
}

// ------------------------------------------------------------------ countdowns
// Elements with data-until="<local unix seconds>" show the remaining time, updated every second.
// When one reaches zero a "llmop:refresh" event asks the current page to reload its data.
export function countdown(untilLocal, cls = "") {
  const left = untilLocal - nowSec();
  // Already over: plain text, so it cannot ask for a refresh every second.
  return h("span", {class: ("countdown num " + cls).trim(), dataset: left > 0 ? {until: String(untilLocal)} : null},
    fmtCountdown(left));
}

setInterval(() => {
  const now = nowSec();
  let ended = false;
  for (const el of document.querySelectorAll("[data-until]")) {
    const left = Number(el.dataset.until) - now;
    el.textContent = fmtCountdown(left);
    if (left <= 0) {
      delete el.dataset.until;
      ended = true;
    }
  }
  if (ended) window.dispatchEvent(new Event("llmop:refresh"));
}, 1000);
