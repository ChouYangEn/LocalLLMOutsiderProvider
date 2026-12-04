// 連線: where the API can be reached (local + tunnel), the tunnel switch, link rotation,
// the decryptor (encrypted keys) and the state of the LLM backend. API: GET /status,
// POST /tunnel, POST /tunnel/rotate, PUT /tunnel/rotation, POST /tunnel/link-copied,
// POST /decryptor.
import {api, h, clear, icon, badge, button, card, dl, copyBox, copyButton, maskGate, switchEl, alertBox, emptyState,
  loadingBlock, errorBlock, toastOk, toastError, formDialog, field, select, busy,
  fmtWhen, fmtDuration, fmtDateTime, fmtCompact, nowSec, TUNNEL_STATES, TERMS} from "./core.js";

export const meta = {
  title: "連線",
  sub: "API 可以從哪裡連進來，以及通道與 LLM 後端的狀態",
  interval: 10000,
};

const MODE_LABELS = {
  quick: "快速通道（每次啟動網址都會變）",
  named: "固定網域（named tunnel）",
  off: "停用",
};
const ROTATION_PRESETS = [[0, "關閉"], [6, "每 6 小時"], [12, "每 12 小時"], [24, "每天"], [168, "每 7 天"]];
const D = TERMS.decryptor;   // 解密端
const SOURCE_LABELS = {gateway: "沿用閘道（config.yaml）的後端", gateway_default: "沿用閘道（config.yaml）的後端（舊設定沒改過，自動沿用）",
  own: "自己的設定（解密端 config.json）"};
const ACTION_LABELS = {enable: `開啟內建的${D}`, follow_gateway: "改成沿用閘道的後端", restart: `重新啟動${D}`};
const ACTION_DONE = {enable: `內建的${D}已開啟，幾秒內會上線。`, disable: `內建的${D}已關閉。`,
  follow_gateway: `${D}改成沿用閘道的後端，已重新載入。`, restart: `${D}已重新啟動。`};

export function mount(root, ctx) {
  let status = null;       // last /status answer
  let backend = null;      // last backend probe (status.backend with ok != null)
  let signature = "";
  let destroyed = false;
  let pollTimer = null;
  let lastProbe = 0;
  let uptimeEl = null;

  clear(root, h("div", {class: "stat-grid"}, [1, 2, 3, 4].map(() => h("div", {class: "card stat"}, loadingBlock(2)))),
    h("div", {class: "card"}, loadingBlock(4)));

  async function load({probe = false, quiet = false} = {}) {
    try {
      const s = await api("GET", "/status" + (probe ? "" : "?probe=0"));
      if (destroyed) return;
      if (s.backend && s.backend.ok != null) {
        backend = s.backend;
        lastProbe = nowSec();
      }
      status = s;
      ctx.setSideStatus(s);
      ctx.markUpdated();
      render();
      schedulePoll();
    } catch (e) {
      if (destroyed || e.code === "not_logged_in") return;
      if (!status) clear(root, h("div", {class: "card"}, errorBlock(e, () => start())));
      else if (!quiet) toastError(e, "狀態更新失敗");
    }
  }

  // The first answer comes without asking the backend (fast); the probe follows.
  async function start() {
    await load({probe: false});
    await load({probe: true, quiet: true});
  }

  // While cloudflared is starting, look again every 2 seconds.
  function schedulePoll() {
    clearTimeout(pollTimer);
    if (status && status.tunnel.status === "starting") {
      pollTimer = setTimeout(() => load({quiet: true}), 2000);
    }
  }

  function render() {
    const s = status;
    const sig = JSON.stringify({...s, now: 0, uptime_seconds: 0, backend,
      tunnel: {...s.tunnel, rotation: {...(s.tunnel.rotation || {}), now: 0}}});
    if (sig === signature) {
      if (uptimeEl) uptimeEl.textContent = `已執行 ${fmtDuration(s.uptime_seconds)}`;
      return;
    }
    signature = sig;
    clear(root, alerts(s), tiles(s),
      h("div", {class: "grid-2"}, tunnelCard(s), localCard(s)),
      h("div", {class: "grid-2"}, decryptorCard(s), backendCard(s)),
      h("div", {class: "grid-2"}, queueCard(s), configCard(s)));
  }

  // ---------------------------------------------------------------- pieces
  function alerts(s) {
    const out = [];
    if (s.config && s.config.reload_error) {
      out.push(alertBox("crit", "設定檔有錯誤，目前沿用上一次的設定", s.config.reload_error));
    }
    for (const w of (s.config && s.config.warnings) || []) out.push(alertBox("warn", "設定提醒", w));
    const restart = (s.config && s.config.restart_needed) || [];
    if (restart.length) {
      out.push(alertBox("warn", "有設定要重新啟動 llmop 才會生效",
        restart.map((r) => `${r.setting}：目前用 ${r.running}，設定檔是 ${r.configured}`).join("；") +
        "。關掉 llmop 的視窗再重新開（免安裝版：Start.bat）。"));
    }
    const link = s.tunnel && s.tunnel.link;
    if (link && link.needs_resend) {
      out.push(alertBox("crit", "對外網址換了，之前給出去的已經失效",
        `${link.changed_at ? fmtWhen(link.changed_at) + " " : ""}換成新的網址（${link.host_changed ? "通道換了主機名稱" : "秘密路徑輪替了"}）。` +
        "到下面「公開通道」按複製，把新網址交給每位用戶端；他們執行 llmop client set-link --profile <名稱> <新網址>。key 和指紋都不用換。"));
    }
    for (const p of ((s.decryptor && s.decryptor.problems) || []).filter((x) => x.level === "crit")) {
      out.push(alertBox("crit", p.title, p.detail + "（詳見下面「" + D + "」卡）"));
    }
    if (!s.backend.model) {
      out.push(alertBox("warn", "還沒有選擇模型", "請到「設定 › 後端與模型」選擇要提供的模型，否則請求會失敗。"));
    }
    return out.length ? h("div", {class: "stack"}, out) : null;
  }

  function tile(iconName, label, value, foot) {
    return h("div", {class: "card stat"},
      h("div", {class: "stat-label"}, icon(iconName), label),
      h("div", {class: "stat-value"}, value),
      h("div", {class: "stat-foot muted"}, foot));
  }

  function backendBadge() {
    if (!backend) return badge("檢查中…", "neutral");
    return backend.ok ? badge("正常", "good") : badge("連不上", "crit");
  }

  function tiles(s) {
    const t = s.tunnel;
    const [tLabel, tKind] = TUNNEL_STATES[t.status] || [t.status, "neutral"];
    uptimeEl = h("span", {}, `已執行 ${fmtDuration(s.uptime_seconds)}`);
    return h("div", {class: "stat-grid"},
      tile("monitor", "本機 API", badge("運作中", "good"), uptimeEl),
      tile("globe", "公開通道", badge(tLabel, tKind),
        t.status === "ready" ? `連線於 ${fmtWhen(t.ready_at)}` : t.enabled ? "等待連線" : "外部目前連不進來"),
      tile("cpu", "LLM 後端", backendBadge(), s.backend.model ? `模型 ${s.backend.model}` : "尚未選擇模型"),
      tile("layers", "佇列", h("span", {class: "stat-number"}, `${s.queue.running}`,
        h("small", {class: "muted"}, ` ／ ${s.queue.slots} 進行中`)), `等待中 ${s.queue.waiting}`));
  }

  // ---------------------------------------------------------------- tunnel
  async function setTunnel(next) {
    try {
      const r = await api("POST", "/tunnel", {enabled: next});
      status = {...status, tunnel: r.tunnel};
      toastOk(next ? (r.tunnel.status === "ready" ? "通道已開啟，可以把連結交給使用者了。" : "正在啟動通道…") : "通道已關閉，外部無法再連線。");
    } finally {
      // Also after a failure: the status then carries last_error.
      await load({quiet: true});
    }
  }

  function tunnelCard(s) {
    const t = s.tunnel;
    const [label, kind] = TUNNEL_STATES[t.status] || [t.status, "neutral"];
    const on = t.enabled || t.status === "starting";
    const sw = switchEl({checked: on, label: "公開通道開關", onChange: setTunnel,
      errorTitle: on ? "通道沒有關閉" : "通道沒有開啟"});
    const body = [];

    if (t.status === "ready" && t.v1_url) {
      const copied = () => api("POST", "/tunnel/link-copied", {}).then(() => load({quiet: true}));
      const link = t.link || {};
      body.push(
        link.needs_resend ? alertBox("crit", "網址換了", "之前給出去的網址已經失效。按下面的複製，把新的交給每位用戶端（llmop client set-link）。")
          : link.copied ? h("p", {class: "field-hint"}, "✓ 這就是你上次複製出去的網址。網址換了（重開、斷線重連、輪替）這裡會用紅字提醒。")
            : h("p", {class: "field-hint"}, "快速通道每次重開都會換網址；複製出去之後，網址換了這裡會提醒你。"),
        h("div", {class: "field"}, h("span", {class: "field-label"}, "API 連結（交給用戶端；OpenAI 相容的 Base URL）"),
          copyBox(t.v1_url, {what: "公開 API 位址", masked: maskGate(t.v1_url, t.url), onCopy: copied}),
          h("span", {class: "field-hint"}, "交給拿 key 的人：這個連結＋一把 API Key（llmop client add-plain／add，或任何 OpenAI 相容工具）。" +
            "連結裡有一段秘密路徑，請私下給、不要公開張貼。")),
        s.encrypted_mode && s.encrypted_mode.available && t.e2e_url
          ? h("details", {class: "details"}, h("summary", {}, "加密入口（llmop client 會自己接，通常不用複製）"),
            h("div", {class: "field"},
              copyBox(t.e2e_url, {what: "加密位址", masked: maskGate(t.e2e_url, t.url), onCopy: copied}),
              h("span", {class: "field-hint"}, "用戶端一樣填上面那個 API 連結；SDK 自己會走這條。")))
          : null);
    } else if (t.status === "starting") {
      body.push(h("div", {class: "inline-status"}, h("span", {class: "spinner", "aria-hidden": "true"}),
        "正在啟動 cloudflared，通常需要幾秒鐘…"));
    } else if (t.status === "error") {
      body.push(alertBox("crit", "通道啟動失敗", t.last_error || "cloudflared 沒有成功啟動。"));
    } else {
      body.push(emptyState("globe", "通道目前關閉",
        "打開右上角的開關後，會取得一個公開網址，外面的使用者才連得到你的 LLM。本機 API 不受影響。"));
    }
    if (t.status !== "error" && t.last_error) body.push(alertBox("warn", "上一次的通道錯誤", t.last_error));

    body.push(dl([
      ["模式", t.mode === "quick" ? h("span", {}, MODE_LABELS.quick, " ",
        h("a", {class: "link", href: "#/settings/service"}, "改用固定網域 →")) : (MODE_LABELS[t.mode] || t.mode)],
      ["下次啟動時", t.remembered == null ? "依設定檔的 tunnel.enabled" : t.remembered ? "自動開啟（記住上次的選擇）" : "保持關閉（記住上次的選擇）"],
      t.status === "ready" ? ["連線時間", fmtDateTime(t.ready_at)] : null,
      t.restarts ? ["自動重啟次數", String(t.restarts)] : null,
    ]));
    body.push(rotationBlock(t));

    return card("公開通道", {
      iconName: "globe",
      desc: "透過 Cloudflare Tunnel 對外開放 API（一律需要 API Key）。管理頁不會對外。",
      actions: [badge(label, kind), h("span", {class: "switch-label"}, on ? "開啟" : "關閉"), sw],
    }, body);
  }

  function rotationBlock(t) {
    const r = t.rotation || {};
    const interval = Number(r.interval_seconds) || 0;
    const lines = [];
    lines.push(interval > 0
      ? `自動輪替：每 ${fmtDuration(interval)}` + (r.next_rotation_at ? `，下次 ${fmtWhen(r.next_rotation_at)}` : "")
      : "自動輪替：關閉");
    if (r.old_link_valid_until && r.old_link_valid_until > nowSec()) {
      lines.push(`舊連結仍可使用到 ${fmtWhen(r.old_link_valid_until)}`);
    }
    return h("div", {class: "subsection"},
      h("div", {class: "subsection-head"},
        h("div", {}, h("h3", {}, "連結輪替"),
          h("p", {class: "muted small"}, "懷疑連結外流時，可以換一段新的秘密路徑；舊連結在寬限時間內仍然有效。")),
        h("div", {class: "btn-row"},
          button("自動輪替…", {small: true, iconName: "clock", onclick: () => rotationDialog(r)}),
          button("立即輪替…", {small: true, iconName: "refresh", onclick: () => rotateDialog(t)}))),
      h("ul", {class: "meta-list muted small"}, lines.map((l) => h("li", {}, l))));
  }

  function rotateDialog(t) {
    const r = t.rotation || {};
    const grace = h("input", {class: "input", type: "number", name: "grace_seconds", min: "0", step: "1",
      value: String(Math.round((Number(r.grace_seconds) || 600) / 60))});
    const host = h("input", {type: "checkbox", name: "change_host"});
    formDialog({
      title: "輪替公開連結",
      submitLabel: "輪替連結",
      size: "sm",
      body: [
        alertBox("warn", "已經發出去的連結會失效",
          "輪替後要把新的位址再傳給每位使用者。API Key 不受影響，不需要重發。"),
        field("舊連結的寬限時間（分鐘）", grace, {hint: "在這段時間內，舊連結與新連結都能用。0 = 立刻失效。"}),
        t.mode === "quick"
          ? h("label", {class: "check"}, host, h("span", {}, "同時更換通道的主機名稱（會短暫中斷連線）"))
          : null,
      ],
      onSubmit: async () => {
        const res = await api("POST", "/tunnel/rotate",
          {change_host: host.checked, grace_seconds: Math.max(0, Math.round(Number(grace.value) || 0) * 60)});
        toastOk(res.old_link_valid_until && res.old_link_valid_until > nowSec()
          ? `連結已輪替，舊連結可用到 ${fmtWhen(res.old_link_valid_until)}。` : "連結已輪替，舊連結已失效。");
        await load({quiet: true});
        return true;
      },
    });
  }

  function rotationDialog(r) {
    const hours = (Number(r.interval_seconds) || 0) / 3600;
    const preset = ROTATION_PRESETS.some(([v]) => v === hours) ? String(hours) : "custom";
    const sel = select([...ROTATION_PRESETS.map(([v, l]) => [String(v), l]), ["custom", "自訂間隔"]], preset);
    const custom = h("input", {class: "input", type: "number", name: "interval_seconds", min: "1", step: "1",
      value: String(hours > 0 ? Math.round(hours * 100) / 100 : 24)});
    const customField = field("間隔（小時）", custom);
    const grace = h("input", {class: "input", type: "number", name: "grace_seconds", min: "0", step: "1",
      value: String(Math.round((Number(r.grace_seconds) || 600) / 60))});
    const sync = () => { customField.hidden = sel.value !== "custom"; };
    sel.addEventListener("change", sync);
    sync();
    formDialog({
      title: "自動輪替連結",
      size: "sm",
      body: [
        h("p", {class: "muted"}, "定期自動更換秘密路徑。每次輪替後，使用者都需要拿到新的位址，適合搭配會自動更新連結的用戶端。"),
        field("輪替頻率", sel), customField,
        field("舊連結的寬限時間（分鐘）", grace),
      ],
      onSubmit: async () => {
        const h2 = sel.value === "custom" ? Number(custom.value) || 0 : Number(sel.value);
        await api("PUT", "/tunnel/rotation",
          {interval_seconds: Math.round(h2 * 3600), grace_seconds: Math.max(0, Math.round(Number(grace.value) || 0) * 60)});
        toastOk(h2 > 0 ? "已開啟自動輪替。" : "已關閉自動輪替。");
        await load({quiet: true});
        return true;
      },
    });
  }

  // ---------------------------------------------------------------- local
  function localCard(s) {
    const l = s.local, p = s.public;
    return card("本機 API", {iconName: "monitor", desc: "只有這台電腦連得到（127.0.0.1），永遠開著。",
      actions: badge("運作中", "good")},
    h("div", {class: "field"}, h("span", {class: "field-label"}, "本機 API 位址（OpenAI 相容）"),
      copyBox(l.v1_url, {what: "本機 API 位址"}),
      h("span", {class: "field-hint"}, l.keyless
        ? "在這台電腦上呼叫不需要 API Key（不受金鑰限制，記在「本機」用量）。"
        : "在這台電腦上呼叫也需要 API Key。")),
    h("div", {class: "field"}, h("span", {class: "field-label"}, "管理頁"),
      copyBox(l.admin_url, {what: "管理頁網址"})),
    dl([
      ["串流回應", h("span", {class: "btn-row"},
        badge(l.streaming ? "本機：支援" : "本機：關閉", l.streaming ? "good" : "neutral", {dot: false}),
        badge(p.streaming ? "公開：支援" : "公開：關閉", p.streaming ? "good" : "neutral", {dot: false}))],
    ]),
    p.v1_url ? h("details", {class: "details"},
      h("summary", {}, "公開入口的本機位址（通道指向這裡）"),
      h("div", {class: "field"},
        copyBox(p.v1_url, {what: "公開入口位址", masked: maskGate(p.v1_url, p.listener)}),
        h("span", {class: "field-hint"}, "自己架反向代理或在區域網路測試時使用；同樣需要 API Key。"))) : null);
  }

  // ---------------------------------------------------------------- backend
  function backendCard(s) {
    const b = backend || s.backend;
    const probed = !!backend;
    const recheck = button("重新檢查", {small: true, iconName: "refresh"});
    recheck.addEventListener("click", () => busy(recheck, () => load({probe: true})));
    const models = (probed && backend.models) || [];
    const modelMissing = probed && backend.ok && s.backend.model && models.length > 0 && !models.includes(s.backend.model);
    return card("LLM 後端", {iconName: "cpu", desc: "所有請求都轉給這一台本機 LLM 伺服器。", actions: [backendBadge(), recheck]},
      probed && !backend.ok ? alertBox("crit", "連不上 LLM 後端", backend.error || "請確認 LLM 伺服器已啟動，位址與埠號正確。") : null,
      modelMissing ? alertBox("warn", "後端沒有列出目前選的模型", `「${s.backend.model}」不在後端回報的模型清單中，請確認模型名稱。`) : null,
      dl([
        ["類型", b.type || "–"],
        ["位址", h("code", {}, b.base_url || "–")],
        ["提供的模型", s.backend.model ? h("strong", {}, s.backend.model) : badge("尚未選擇", "warn")],
        ["後端上的模型", !probed ? h("span", {class: "muted"}, "檢查中…")
          : models.length ? h("div", {class: "chips"}, models.map((m) => {
            const c = backend.contexts && backend.contexts[m];
            return h("span", {class: "chip" + (m === s.backend.model ? " chip-on" : ""),
              title: c ? `context ${c.toLocaleString("en-US")} tokens（用戶端從 /v1/models 的 context_length 看得到）` : null},
            m, c ? h("small", {}, ` · context ${fmtCompact(c)}`) : null);
          }))
            : h("span", {class: "muted"}, backend.ok ? "後端沒有回報模型" : "–")],
        b.backends > 1 ? ["後端數量", String(b.backends)] : null,
      ]),
      h("div", {class: "card-foot"}, h("a", {class: "link", href: "#/settings/backend"}, "修改後端與模型 →")));
  }

  function queueCard(s) {
    return card("佇列", {iconName: "layers", desc: "同時處理的請求數與排隊情況。"},
      dl([
        ["同時處理（slots）", String(s.queue.slots)],
        ["進行中", String(s.queue.running)],
        ["等待中", String(s.queue.waiting)],
      ]),
      h("div", {class: "card-foot"}, h("a", {class: "link", href: "#/settings/service"}, "調整佇列 →")));
  }

  // ---------------------------------------------------------------- decryptor
  async function decryptorAction(action, btn) {
    await busy(btn, async () => {
      try {
        await api("POST", "/decryptor", {action});
        toastOk(ACTION_DONE[action]);
      } catch (e) {
        toastError(e, "沒有完成");
      }
      await load({quiet: true});
    });
  }

  function actionButton(action, kind = "") {
    const b = button(ACTION_LABELS[action], {small: true, kind});
    b.addEventListener("click", () => decryptorAction(action, b));
    return b;
  }

  function decryptorCard(s) {
    const d = s.decryptor || {};
    const bi = d.built_in || {};
    const desc = `「必須加密」的 key 要靠${D}：它握有解密的鑰匙，解開內容交給模型。同一台電腦時它就內建在 llmop 裡，不用另外開程式、不用註冊碼。`;
    if (!d.available) {
      return card(D, {iconName: "lock", desc}, emptyState("lock", "這台伺服器沒有啟用加密模式",
        "需要安裝 secure 套件（pip install \"localllm-outsider-provider[secure]\"；免安裝版已內含）。只用明文的 key 時不需要。"));
    }
    const online = d.online || [];
    const mine = online.find((x) => x.built_in);
    let state;
    if (!bi.enabled) state = badge("內建的沒開", "neutral");
    else if (mine && mine.models.length) state = badge("上線", "good");
    else if (mine) state = badge("上線但 0 個模型", "crit");
    else if (bi.state === "running" || bi.state === "starting") state = badge("連線中…", "warn");
    else state = badge("沒有啟動", "crit");
    const toggle = switchEl({checked: !!bi.enabled, label: `內建的${D}`,
      onChange: async (next) => {
        await api("POST", "/decryptor", {action: next ? "enable" : "disable"});
        toastOk(ACTION_DONE[next ? "enable" : "disable"]);
        await load({quiet: true});
      }, errorTitle: `內建的${D}沒有切換`});
    const body = [];
    for (const p of d.problems || []) {
      const box = alertBox(p.level === "crit" ? "crit" : "warn", p.title, p.detail);
      if (p.action && ACTION_LABELS[p.action]) box.lastChild.append(h("div", {class: "btn-row"}, actionButton(p.action, "primary")));
      body.push(box);
    }
    if (bi.enabled) {
      const fp = bi.key_id;
      body.push(dl([
        ["指紋（給用戶端）", fp ? h("span", {class: "btn-row"}, h("code", {}, fp), copyButton(fp, "指紋"))
          : h("span", {class: "muted"}, "還沒有金鑰")],
        ["公布的模型", mine ? (mine.models.length ? h("div", {class: "chips"}, mine.models.map((m) => h("span", {class: "chip"}, m)))
          : h("span", {class: "crit-text"}, "0 個（加密請求會失敗）")) : h("span", {class: "muted"}, "–")],
        ["後端", h("span", {}, (bi.backends || []).map((b) => `${b.kind} ${b.base_url}`).join("、") || "–",
          bi.backend_source ? h("div", {class: "muted small"}, SOURCE_LABELS[bi.backend_source] || bi.backend_source) : null)],
        ["設定檔", bi.config_path ? h("span", {class: "btn-row"}, h("code", {class: "break"}, bi.config_path),
          copyButton(bi.config_path, "設定檔路徑")) : "–"],
        ["改了設定", h("span", {class: "muted small"}, "config.yaml、這份設定檔或金鑰改了都會自動重新載入，不用重開 llmop。")],
      ]));
      if (fp) body.push(h("p", {class: "field-hint"}, "指紋請用另一個管道（當面、電話、另一個通訊軟體）交給用戶端，不要跟連結和 key 放在同一則訊息。"));
    } else {
      body.push(h("p", {class: "muted"}, `打開右上角的開關：建立${D}的鑰匙、後端沿用上面的 LLM 後端設定，幾秒內上線。只發明文的 key 可以不開。`));
    }
    const others = online.filter((x) => !x.built_in);
    if (others.length) {
      body.push(h("div", {class: "subsection"}, h("h3", {}, `別台電腦的${D}`),
        h("ul", {class: "meta-list small"}, others.map((o) => h("li", {}, `${o.name}：${o.models.length} 個模型`,
          o.key_ids.length ? h("span", {}, "，指紋 ", h("code", {}, o.key_ids[0]), copyButton(o.key_ids[0], "指紋")) : null)))));
    }
    const foot = [h("a", {class: "link", href: "#/settings/workers"}, `別台電腦的${D}（註冊碼）→`)];
    if (bi.enabled) foot.unshift(actionButton("restart"));
    return card(D, {iconName: "lock", desc, actions: [state, h("span", {class: "switch-label"}, bi.enabled ? "開啟" : "關閉"), toggle]},
      body, h("div", {class: "card-foot"}, foot));
  }

  // ---------------------------------------------------------------- config files
  function configCard(s) {
    const c = s.config || {};
    const bi = (s.decryptor && s.decryptor.built_in) || {};
    return card("設定檔", {iconName: "settings", desc: "多數設定在管理頁「設定」改，存檔就生效；CLI 只是輔助。"},
      dl([
        ["閘道設定（config.yaml）", c.path ? h("span", {class: "btn-row"}, h("code", {class: "break"}, c.path), copyButton(c.path, "設定檔路徑"))
          : "未使用設定檔"],
        [`${D}設定`, bi.config_path ? h("code", {class: "break"}, bi.config_path) : h("span", {class: "muted"}, "–")],
        ["存檔就生效", "後端、模型、佇列、等級、通道模式（下次開通道）、" + D + "的開關與後端"],
        ["要重開 llmop", "連接埠（listeners）、資料夾（server.data_dir）"],
      ]),
      h("div", {class: "card-foot"}, h("a", {class: "link", href: "#/settings/backend"}, "到「設定」→")));
  }

  start();
  return {
    refresh: (auto) => load({probe: !auto || nowSec() - lastProbe > 60, quiet: auto}),
    destroy() { destroyed = true; clearTimeout(pollTimer); },
  };
}
