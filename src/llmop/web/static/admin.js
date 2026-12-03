// Minimal placeholder admin page; see docs/ADMIN_API.md for the API it uses.
"use strict";
let csrf = null;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const num = (n) => (n == null ? "-" : Number(n).toLocaleString());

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

async function refresh() {
  try {
    const [st, keys, tiers, dash] = await Promise.all([
      api("GET", "/status"), api("GET", "/keys"), api("GET", "/tiers"), api("GET", "/dashboard")]);
    const t = st.tunnel;
    $("status").innerHTML =
      `<p>Local API: <code>${esc(st.local.v1_url)}</code> (${st.local.keyless ? "API key optional" : "API key required"})</p>` +
      `<p>Tunnel: <b>${esc(t.status)}</b> ${t.v1_url ? `<code>${esc(t.v1_url)}</code>` : ""} ` +
      `<button id="tun">${t.enabled ? "Switch off" : "Switch on"}</button> ` +
      `${t.last_error ? `<span class="err">${esc(t.last_error)}</span>` : ""}</p>` +
      `<p>Backend: ${esc(st.backend.type)} ${esc(st.backend.base_url)} model <b>${esc(st.backend.model || "-")}</b> ` +
      `<span class="${st.backend.ok ? "ok" : "err"}">${st.backend.ok ? "OK" : esc(st.backend.error || "")}</span></p>`;
    $("tun").onclick = () => api("POST", "/tunnel", {enabled: !t.enabled}).then(refresh, show);
    $("nk-tier").innerHTML = Object.keys(tiers.tiers).map((n) =>
      `<option ${n === tiers.default_tier ? "selected" : ""}>${esc(n)}</option>`).join("");
    $("keys").innerHTML = keys.keys.map((k) => {
      const u = k.quota && k.quota.usage, cd = k.quota && k.quota.cooldown;
      return `<tr><td>${esc(k.name)}<div class="muted">${esc(k.note)}</div></td><td><code>${esc(k.display)}</code></td>` +
        `<td>${esc(k.effective_tier)}${k.custom_limits ? "*" : ""}</td><td>${esc(k.state)}</td>` +
        `<td>${u ? `${num(u.input_tokens.used)} / ${num(u.input_tokens.limit || null)}<br>${num(u.output_tokens.used)} / ${num(u.output_tokens.limit || null)}` : "-"}</td>` +
        `<td>${cd && cd.active ? `${esc(cd.reason)} ${cd.retry_after}s` : "-"}</td>` +
        `<td><button data-act="toggle" data-id="${k.id}" data-on="${k.enabled}">${k.enabled ? "Disable" : "Enable"}</button> ` +
        `<button data-act="revoke" data-id="${k.id}">Revoke</button></td></tr>`;
    }).join("");
    $("dash").innerHTML = ["window", "24h", "7d", "all"].map((s) =>
      `${s}: ${num(dash.totals[s].requests)} requests, ${num(dash.totals[s].input)} in / ${num(dash.totals[s].output)} out`).join("<br>");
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
    $("new-secret").innerHTML = `New key (shown once): <code>${esc(r.secret)}</code>`;
    refresh();
  } catch (e) { show(e); }
};
$("keys").onclick = async (ev) => {
  const b = ev.target.closest("button"); if (!b) return;
  try {
    if (b.dataset.act === "revoke" && confirm("Revoke this key?")) await api("DELETE", "/keys/" + b.dataset.id);
    if (b.dataset.act === "toggle") await api("PATCH", "/keys/" + b.dataset.id, {enabled: b.dataset.on !== "true"});
    refresh();
  } catch (e) { show(e); }
};
boot();
setInterval(() => { if (csrf) refresh(); }, 15000);
