// Minimal placeholder admin page; see docs/ADMIN_API.md for the API it uses.
// Every string from the server goes through textContent (no HTML sinks).
"use strict";
let csrf = null;
const $ = (id) => document.getElementById(id);
const num = (n) => (n == null || n === 0 ? "-" : Number(n).toLocaleString());

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "onclick") el.onclick = v; else if (k === "class") el.className = v; else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}

async function api(method, path, body) {
  const opts = {method, headers: {}, credentials: "same-origin"};
  if (method !== "GET") opts.headers["X-CSRF-Token"] = csrf || "";
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await fetch("/admin/api" + path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((data.error && data.error.message) || ("HTTP " + r.status));
  return data;
}

async function boot() {
  const s = await api("GET", "/session");
  csrf = s.csrf_token;
  $("login").classList.toggle("hidden", s.logged_in);
  $("main").classList.toggle("hidden", !s.logged_in);
  if (s.logged_in) refresh();
}

function act(promise) { promise.then(refresh, show); }

async function refresh() {
  try {
    const [st, keys, tiers, dash] = await Promise.all([
      api("GET", "/status"), api("GET", "/keys"), api("GET", "/tiers"), api("GET", "/dashboard")]);
    const t = st.tunnel, b = st.backend;
    $("status").replaceChildren(
      h("p", {}, "Local API: ", h("code", {}, st.local.v1_url),
        st.local.keyless ? " (API key optional)" : " (API key required)"),
      h("p", {}, "Tunnel: ", h("b", {}, t.status), " ", t.v1_url ? h("code", {}, t.v1_url) : "", " ",
        h("button", {onclick: () => act(api("POST", "/tunnel", {enabled: !t.enabled}))},
          t.enabled ? "Switch off" : "Switch on"), " ",
        t.last_error ? h("span", {class: "err"}, t.last_error) : ""),
      h("p", {}, `Backend: ${b.type} ${b.base_url} model `, h("b", {}, b.model || "-"), " ",
        h("span", {class: b.ok ? "ok" : "err"}, b.ok ? "OK" : (b.error || ""))));
    $("nk-tier").replaceChildren(...Object.keys(tiers.tiers).map((n) => {
      const o = h("option", {}, n); o.selected = n === tiers.default_tier; return o;
    }));
    $("keys").replaceChildren(...keys.keys.map((k) => {
      const u = k.quota && k.quota.usage, cd = k.quota && k.quota.cooldown;
      return h("tr", {},
        h("td", {}, k.name, h("div", {class: "muted"}, k.note)),
        h("td", {}, h("code", {}, k.display)),
        h("td", {}, k.effective_tier + (k.custom_limits ? "*" : "")),
        h("td", {}, k.state),
        h("td", {}, u ? `${num(u.input_tokens.used)} / ${num(u.input_tokens.limit)}` : "-", h("br"),
          u ? `${num(u.output_tokens.used)} / ${num(u.output_tokens.limit)}` : ""),
        h("td", {}, cd && cd.active ? `${cd.reason} ${cd.retry_after}s` : "-"),
        h("td", {},
          h("button", {onclick: () => act(api("PATCH", "/keys/" + k.id, {enabled: !k.enabled}))},
            k.enabled ? "Disable" : "Enable"), " ",
          h("button", {onclick: () => confirm("Revoke this key?") && act(api("DELETE", "/keys/" + k.id))},
            "Revoke")));
    }));
    $("dash").replaceChildren(...["window", "24h", "7d", "all"].map((s) => h("div", {},
      `${s}: ${num(dash.totals[s].requests)} requests, ${num(dash.totals[s].input)} in / ${num(dash.totals[s].output)} out`)));
  } catch (e) { show(e); }
}

function show(e) { $("msg").textContent = e.message || String(e); }

$("login-form").onsubmit = async (ev) => {
  ev.preventDefault();
  try { await api("POST", "/login", {password: $("pw").value}); boot(); }
  catch (e) { $("login-err").textContent = e.message; }
};
$("logout").onclick = () => api("POST", "/logout").then(boot, show);
$("new-key").onsubmit = async (ev) => {
  ev.preventDefault();
  try {
    const r = await api("POST", "/keys", {name: $("nk-name").value, tier: $("nk-tier").value, note: $("nk-note").value});
    $("new-secret").replaceChildren("New key (shown once): ", h("code", {}, r.secret));
    refresh();
  } catch (e) { show(e); }
};
boot();
setInterval(() => { if (csrf) refresh(); }, 15000);
