// Entry point of the admin page: session check, login form, app shell and page routing.
// The pages live in page-*.js; shared helpers in core.js. API: docs/ADMIN_API.md.
import {$, $$, api, setCsrf, onUnauthorized, ApiError, clear, h, badge, toastError, dialogOpen, busy,
  fmtClock, fmtCountdown, nowSec, button, TUNNEL_STATES} from "./core.js";
import * as connection from "./page-connection.js";
import * as keys from "./page-keys.js";
import * as dashboard from "./page-dashboard.js";
import * as settings from "./page-settings.js";

const PAGES = {connection, keys, dashboard, settings};
const DEFAULT_PAGE = "connection";

const state = {
  loggedIn: false,
  version: "",
  page: null,        // {name, ctl}
  timer: null,
  sideTimer: null,
  lockTimer: null,
};

// ------------------------------------------------------------------ theme
for (const btn of $$("[data-action=theme]")) {
  btn.addEventListener("click", () => window.llmopTheme.toggle());
}

// ------------------------------------------------------------------ boot
async function boot() {
  let session;
  try {
    session = await api("GET", "/session");
  } catch (e) {
    clear($("#boot"), h("div", {class: "boot-error"}, h("strong", {}, "連不上 llmop 伺服器"),
      h("p", {class: "muted"}, e.message), button("再試一次", {kind: "primary", onclick: () => location.reload()})));
    return;
  }
  state.version = session.version || "";
  $("#boot").hidden = true;
  if (session.logged_in) {
    setCsrf(session.csrf_token);
    showApp();
  } else {
    showLogin(session);
  }
}

// ------------------------------------------------------------------ login
function showLogin(session, notice = null) {
  stopPage();
  state.loggedIn = false;
  setCsrf(null);
  for (const dlg of $$("dialog[open]")) dlg.close();
  $("#app").hidden = true;
  $("#login-view").hidden = false;
  $("#login-version").textContent = state.version ? ` llmop ${state.version}` : "";
  const noticeEl = $("#login-notice");
  noticeEl.hidden = !notice;
  noticeEl.textContent = notice || "";
  setLoginError(null);
  const ready = !session || session.password_set !== false;
  $("#login-setup").hidden = ready;
  $("#login-form").hidden = !ready;
  const pw = $("#login-password");
  pw.value = "";
  if (ready) pw.focus();
}

function setLoginError(message) {
  const el = $("#login-error");
  el.hidden = !message;
  el.textContent = message || "";
  $("#login-password").classList.toggle("invalid", !!message);
}

function lockLogin(seconds) {
  const submit = $("#login-submit");
  const until = nowSec() + seconds;
  clearInterval(state.lockTimer);
  const tick = () => {
    const left = until - nowSec();
    if (left <= 0) {
      clearInterval(state.lockTimer);
      submit.disabled = false;
      setLoginError(null);
      return;
    }
    submit.disabled = true;
    setLoginError(`登入失敗次數過多，請在 ${fmtCountdown(left)} 後再試。`);
  };
  tick();
  state.lockTimer = setInterval(tick, 1000);
}

$("#login-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const pw = $("#login-password");
  if (!pw.value) {
    setLoginError("請輸入管理密碼。");
    pw.focus();
    return;
  }
  setLoginError(null);
  busy($("#login-submit"), async () => {
    try {
      const r = await api("POST", "/login", {password: pw.value});
      setCsrf(r.csrf_token);
      pw.value = "";
      showApp();
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
      if (e.code === "bad_password") {
        setLoginError("密碼不正確，請再試一次。");
        pw.select();
      } else if (e.code === "too_many_attempts") {
        // after busy() has given the button back
        setTimeout(() => lockLogin(e.retryAfter || 60), 0);
      } else if (e.code === "password_not_set") {
        showLogin({password_set: false});
      } else {
        setLoginError(e.message);
      }
    }
  });
});

$("#logout-btn").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
  try {
    await api("POST", "/logout", {});
  } catch (e) {
    if (e.code !== "not_logged_in") { toastError(e, "登出失敗"); return; }
  }
  showLogin(null, "你已登出。");
}));

// Any "401 not_logged_in" from the API ends up here: the session is over.
onUnauthorized(() => {
  if (!state.loggedIn) return;
  showLogin(null, "登入已逾時，請重新登入。");
});

// ------------------------------------------------------------------ app shell
function showApp() {
  state.loggedIn = true;
  $("#login-view").hidden = true;
  $("#app").hidden = false;
  $("#side-version").textContent = state.version ? `llmop ${state.version}` : "";
  route();
  // The connection page loads /status itself and passes it on; elsewhere ask once, with a backend probe.
  refreshSideStatus(parseHash().name !== "connection");
  clearInterval(state.sideTimer);
  state.sideTimer = setInterval(() => refreshSideStatus(false), 30000);
}

function stopPage() {
  clearInterval(state.timer);
  clearInterval(state.sideTimer);
  if (state.page && state.page.ctl && state.page.ctl.destroy) state.page.ctl.destroy();
  state.page = null;
  clear($("#view"));
}

function parseHash() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  return {name: PAGES[parts[0]] ? parts[0] : DEFAULT_PAGE, sub: parts[1] || null};
}

function route() {
  if (!state.loggedIn) return;
  const {name, sub} = parseHash();
  const mod = PAGES[name];
  for (const a of $$(".nav a")) {
    const on = a.dataset.nav === name;
    a.classList.toggle("active", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  if (state.page && state.page.name === name) {
    if (state.page.ctl.setSub) state.page.ctl.setSub(sub);
    return;
  }
  clearInterval(state.timer);
  if (state.page && state.page.ctl.destroy) state.page.ctl.destroy();
  const view = clear($("#view"));
  $("#page-title").textContent = mod.meta.title;
  $("#page-sub").textContent = mod.meta.sub || "";
  $("#updated-at").textContent = "";
  document.title = `${mod.meta.title}｜llmop 管理`;
  window.scrollTo(0, 0);
  const ctx = {
    sub,
    version: state.version,
    markUpdated: () => { $("#updated-at").textContent = `更新於 ${fmtClock(nowSec(), true)}`; },
    setSideStatus,
  };
  state.page = {name, ctl: mod.mount(view, ctx)};
  if (mod.meta.interval) {
    state.timer = setInterval(() => autoRefresh(), mod.meta.interval);
  }
}

function autoRefresh() {
  if (!state.loggedIn || !state.page || document.visibilityState !== "visible" || dialogOpen()) return;
  state.page.ctl.refresh(true);
}

window.addEventListener("hashchange", route);
window.addEventListener("llmop:refresh", autoRefresh);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") autoRefresh();
});

$("#refresh-btn").addEventListener("click", (ev) => {
  if (!state.page) return;
  busy(ev.currentTarget, async () => {
    await state.page.ctl.refresh(false);
    refreshSideStatus(false);
  });
});

// ------------------------------------------------------------------ sidebar status
let lastBackendOk = null;

/** Tunnel and backend state at a glance, under the menu. Pages that load /status pass it here. */
function setSideStatus(status) {
  if (!status) return;
  if (status.backend && status.backend.ok != null) lastBackendOk = status.backend.ok;
  const [tLabel, tKind] = TUNNEL_STATES[status.tunnel.status] || [status.tunnel.status, "neutral"];
  const backend = lastBackendOk == null ? ["檢查中", "neutral"] : lastBackendOk ? ["正常", "good"] : ["連不上", "crit"];
  clear($("#side-status"),
    h("a", {class: "side-row", href: "#/connection"}, h("span", {}, "通道"), badge(tLabel, tKind)),
    h("a", {class: "side-row", href: "#/connection"}, h("span", {}, "LLM 後端"), badge(backend[0], backend[1])));
}

async function refreshSideStatus(probe) {
  if (!state.loggedIn || document.visibilityState !== "visible") return;
  try {
    setSideStatus(await api("GET", "/status" + (probe ? "" : "?probe=0")));
  } catch (e) { /* the page itself reports errors */ }
}

boot();
