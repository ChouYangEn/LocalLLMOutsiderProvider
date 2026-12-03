// 儀表板: usage per key against its limits, cooldowns, a usage timeline and the latest requests.
// API: GET /dashboard, GET /keys/{id}/usage, GET /usage/recent.
import {api, qs, h, svg, clear, icon, badge, button, card, select, meter, emptyState, loadingBlock, errorBlock,
  toastError, countdown, fmtInt, fmtCompact, fmtWhen, fmtClock, fmtAgo, fmtMs, fmtHours, nowSec,
  KEY_STATES, COOLDOWN_REASONS} from "./core.js";

export const meta = {
  title: "儀表板",
  sub: "每把金鑰用了多少、離上限多遠、誰正在冷卻",
  interval: 10000,
};

const RANGES = [[24, "最近 24 小時"], [72, "最近 3 天"], [168, "最近 7 天"], [720, "最近 30 天"]];
const METRICS = [["requests", "請求數"], ["input", "輸入 tokens"], ["output", "輸出 tokens"]];
const PERIODS = [["window", "目前視窗"], ["24h", "24 小時"], ["7d", "7 天"], ["all", "全部"]];
const EVENT_STATES = {ok: ["成功", "good"], error: ["錯誤", "crit"], cancelled: ["已取消", "neutral"]};
const LOCAL = "__local__";

export function mount(root, ctx) {
  let hours = 24;
  let keyId = "";            // "" = every key
  let metric = "requests";
  let data = null;           // {dash, keyUsage, events, at}
  let destroyed = false;
  let seq = 0;
  let chartRedraw = null;
  let recentLimit = 20;

  const keySel = select([["", "全部金鑰"]], "", {"aria-label": "金鑰"});
  const rangeSel = select(RANGES.map(([v, l]) => [String(v), l]), "24", {"aria-label": "期間"});
  keySel.addEventListener("change", () => { keyId = keySel.value; load(); });
  rangeSel.addEventListener("change", () => { hours = Number(rangeSel.value); load(); });
  const body = h("div", {class: "page-body"});
  clear(root,
    h("div", {class: "toolbar"},
      h("label", {class: "inline-field"}, h("span", {}, "金鑰"), keySel),
      h("label", {class: "inline-field"}, h("span", {}, "趨勢期間"), rangeSel),
      h("div", {class: "spacer"}),
      h("span", {class: "live muted small"}, h("span", {class: "live-dot", "aria-hidden": "true"}), "每 10 秒自動更新")),
    body);
  clear(body, h("div", {class: "stat-grid"}, [1, 2, 3, 4].map(() => h("div", {class: "card stat"}, loadingBlock(2)))),
    h("div", {class: "card"}, loadingBlock(5)));

  const observer = new ResizeObserver(() => { if (chartRedraw) chartRedraw(); });

  async function load(auto = false) {
    const mine = ++seq;
    try {
      const realKey = keyId && keyId !== LOCAL ? keyId : null;
      const [dash, keyUsage, recent] = await Promise.all([
        api("GET", "/dashboard" + qs({hours})),
        realKey ? api("GET", `/keys/${encodeURIComponent(realKey)}/usage` + qs({hours, limit: 1})) : null,
        api("GET", "/usage/recent" + qs({limit: keyId === LOCAL ? 500 : recentLimit, key_id: realKey})),
      ]);
      if (destroyed || mine !== seq) return;
      let events = recent.events || [];
      if (keyId === LOCAL) events = events.filter((e) => !e.key_id).slice(0, recentLimit);
      data = {dash, keyUsage, events, at: nowSec()};
      ctx.markUpdated();
      render();
    } catch (e) {
      if (destroyed || mine !== seq || e.code === "not_logged_in") return;
      if (e.code === "not_found" && keyId) {      // the selected key is gone
        keyId = "";
        keySel.value = "";
        load(auto);
        return;
      }
      if (!data) clear(body, h("div", {class: "card"}, errorBlock(e, () => load())));
      else if (!auto) toastError(e, "儀表板更新失敗");
    }
  }

  function setKey(id) {
    keyId = id;
    keySel.value = id;
    load();
    window.scrollTo({top: 0, behavior: "smooth"});
  }

  function render() {
    const {dash, keyUsage, events} = data;
    const windowHours = fmtHours(dash.window_seconds / 3600);

    // Key filter options follow the keys that exist now.
    const options = [["", "全部金鑰"], ...dash.keys.map((k) => [k.key_id, k.name]), [LOCAL, "本機（免金鑰）"]];
    clear(keySel, options.map(([v, l]) => h("option", {value: v}, l)));
    keySel.value = options.some(([v]) => v === keyId) ? keyId : "";

    let scopeName = "全部金鑰";
    let usage = dash.totals;
    let timeline = dash.timeline;
    let rows = dash.keys;
    let showLocal = true;
    if (keyId === LOCAL) {
      scopeName = "本機（免金鑰）";
      usage = dash.local;
      timeline = null;
      rows = [];
    } else if (keyId && keyUsage) {
      scopeName = keyUsage.key.name;
      usage = keyUsage.key.usage;
      timeline = keyUsage.timeline;
      rows = dash.keys.filter((k) => k.key_id === keyId);
      showLocal = false;
    }

    clear(body,
      tiles(dash, usage, windowHours, rows),
      keysCard(dash, rows, showLocal, windowHours),
      h("div", {class: "grid-2 grid-2-wide"}, chartCard(timeline, scopeName), periodCard(usage, scopeName, windowHours)),
      recentCard(events, scopeName));
  }

  // ---------------------------------------------------------------- tiles
  function tile(iconName, label, value, foot) {
    return h("div", {class: "card stat"}, h("div", {class: "stat-label"}, icon(iconName), label),
      h("div", {class: "stat-value"}, value), h("div", {class: "stat-foot muted"}, foot));
  }

  function tiles(dash, usage, windowHours, rows) {
    const w = usage.window;
    const cooling = rows.filter((k) => k.quota && k.quota.cooldown && k.quota.cooldown.active).length;
    return h("div", {class: "stat-grid"},
      tile("chart", `請求數（${windowHours} 小時視窗）`, h("span", {class: "stat-number"}, fmtCompact(w.requests)),
        w.errors ? `其中 ${fmtInt(w.errors)} 次錯誤` : "沒有錯誤"),
      tile("chart", "輸入 tokens", h("span", {class: "stat-number", title: fmtInt(w.input)}, fmtCompact(w.input)),
        `24 小時 ${fmtCompact(usage["24h"].input)}`),
      tile("chart", "輸出 tokens", h("span", {class: "stat-number", title: fmtInt(w.output)}, fmtCompact(w.output)),
        `24 小時 ${fmtCompact(usage["24h"].output)}`),
      tile("clock", "冷卻中的金鑰", h("span", {class: "stat-number"}, String(keyId ? cooling : dash.cooldowns),
        cooling || (!keyId && dash.cooldowns) ? badge("需要留意", "warn") : null),
      `佇列：進行中 ${dash.queue.running}／${dash.queue.slots}，等待 ${dash.queue.waiting}`));
  }

  // ---------------------------------------------------------------- per key
  function cooldownCell(k, dash) {
    const q = k.quota;
    const live = (dash.queue.keys || {})[k.key_id];
    const parts = [];
    if (k.state !== "active") {
      const [label, kind] = KEY_STATES[k.state] || [k.state, "neutral"];
      parts.push(badge(label, kind));
    } else if (q && q.cooldown && q.cooldown.active) {
      const until = data.at + q.cooldown.retry_after;
      parts.push(badge("冷卻中", "crit"),
        h("div", {class: "cooldown"},
          h("div", {}, COOLDOWN_REASONS[q.cooldown.reason] || q.cooldown.reason),
          h("div", {}, "剩餘 ", h("strong", {}, countdown(until)), `，${fmtWhen(until)} 解除`)));
    } else {
      parts.push(badge("正常", "good"));
      if (q && q.next_release_at && (q.usage.input_tokens.used || q.usage.output_tokens.used)) {
        parts.push(h("div", {class: "muted small"}, `${fmtWhen(q.next_release_at)} 起開始釋出額度`));
      }
    }
    const running = (live && live.running) || (q && q.running) || 0;
    const waiting = (live && live.waiting) || 0;
    if (running || waiting) parts.push(h("div", {class: "muted small"}, `進行中 ${running}` + (waiting ? `，排隊 ${waiting}` : "")));
    return h("div", {class: "stack-xs"}, parts);
  }

  function keysCard(dash, rows, showLocal, windowHours) {
    if (!dash.keys.length && keyId !== LOCAL) {
      return card("各金鑰用量", {}, emptyState("key", "還沒有 API Key", "建立金鑰並開始使用後，這裡會顯示每把金鑰的用量與冷卻狀態。",
        h("a", {class: "btn btn-primary", href: "#/keys"}, "前往建立 API Key")));
    }
    const sorted = [...rows].sort((a, b) => {
      const ca = a.quota && a.quota.cooldown.active ? 1 : 0, cb = b.quota && b.quota.cooldown.active ? 1 : 0;
      return cb - ca || b.usage.window.total - a.usage.window.total;
    });
    const trs = sorted.map((k) => {
      const u = k.quota && k.quota.usage;
      return h("tr", {},
        h("td", {class: "cell-name"},
          keyId ? h("strong", {}, k.name)
            : h("button", {type: "button", class: "name-btn", title: "只看這把金鑰", onclick: () => setKey(k.key_id)}, k.name),
          h("div", {class: "muted small"}, k.effective_tier, k.custom_limits ? " · 自訂限制" : "",
            k.encryption === "required" ? " · 必須加密" : "")),
        h("td", {class: "cell-meter"}, u ? meter(u.input_tokens.used, u.input_tokens.limit) : "–"),
        h("td", {class: "cell-meter"}, u ? meter(u.output_tokens.used, u.output_tokens.limit) : "–"),
        h("td", {class: "cell-meter"}, u ? [meter(u.requests.used, u.requests.limit),
          h("div", {class: "muted small"}, `最近 1 分鐘 ${fmtInt(u.requests_last_minute.used)}` +
            (u.requests_last_minute.limit ? `／${fmtInt(u.requests_last_minute.limit)}` : ""))] : "–"),
        h("td", {}, cooldownCell(k, dash)),
        h("td", {class: "muted small nowrap col-last"}, fmtAgo(k.last_used_at)));
    });
    if (showLocal || keyId === LOCAL) {
      const w = dash.local.window;
      const live = (dash.queue.keys || {})[dash.local_subject];
      trs.push(h("tr", {class: "row-local"},
        h("td", {class: "cell-name"},
          keyId ? h("strong", {}, "本機（免金鑰）")
            : h("button", {type: "button", class: "name-btn", title: "只看本機呼叫", onclick: () => setKey(LOCAL)}, "本機（免金鑰）"),
          h("div", {class: "muted small"}, "這台電腦上不帶金鑰的呼叫，沒有上限")),
        h("td", {class: "cell-meter"}, meter(w.input, 0)),
        h("td", {class: "cell-meter"}, meter(w.output, 0)),
        h("td", {class: "cell-meter"}, meter(w.requests, 0)),
        h("td", {}, live && (live.running || live.waiting)
          ? h("span", {class: "muted small"}, `進行中 ${live.running}，排隊 ${live.waiting}`) : h("span", {class: "muted"}, "–")),
        h("td", {class: "col-last"})));
    }
    return card("各金鑰用量", {
      cls: "flush",
      desc: `用量以 ${windowHours} 小時滾動視窗計算；用完後會進入冷卻，等較早的用量離開視窗才恢復。`,
    }, h("div", {class: "table-wrap"}, h("table", {class: "table usage-table"},
      h("thead", {}, h("tr", {}, h("th", {}, "金鑰"), h("th", {}, "輸入 tokens"), h("th", {}, "輸出 tokens"),
        h("th", {}, "請求數"), h("th", {}, "狀態"), h("th", {class: "col-last"}, "最後使用"))),
      h("tbody", {}, trs))));
  }

  // ---------------------------------------------------------------- period totals
  function periodCard(usage, scopeName, windowHours) {
    return card("期間統計", {desc: scopeName, cls: "flush"},
      h("div", {class: "table-wrap"}, h("table", {class: "table num-table"},
        h("thead", {}, h("tr", {}, h("th", {}, "期間"), h("th", {class: "right"}, "請求"), h("th", {class: "right"}, "輸入"),
          h("th", {class: "right"}, "輸出"), h("th", {class: "right"}, "錯誤"))),
        h("tbody", {}, PERIODS.map(([key, label]) => {
          const u = usage[key] || {};
          return h("tr", {}, h("td", {}, key === "window" ? `${label}（${windowHours} 小時）` : label),
            h("td", {class: "right num"}, fmtInt(u.requests)),
            h("td", {class: "right num", title: fmtInt(u.input)}, fmtCompact(u.input)),
            h("td", {class: "right num", title: fmtInt(u.output)}, fmtCompact(u.output)),
            h("td", {class: "right num"}, fmtInt(u.errors)));
        })))));
  }

  // ---------------------------------------------------------------- chart
  function chartCard(timeline, scopeName) {
    const host = h("div", {class: "chart-wrap"});
    const seg = h("div", {class: "segmented", role: "group", "aria-label": "圖表指標"}, METRICS.map(([key, label]) =>
      h("button", {type: "button", class: "seg" + (metric === key ? " on" : ""), "aria-pressed": String(metric === key),
        onclick: () => { metric = key; render(); }}, label)));
    observer.disconnect();
    chartRedraw = null;
    if (!timeline) {
      clear(host, h("div", {class: "chart-empty muted"}, "本機呼叫沒有獨立的趨勢圖，請看右側的期間統計。"));
    } else {
      const series = buildSeries(timeline, data.dash.now || nowSec());
      chartRedraw = () => drawChart(host, series, timeline.bucket_seconds);
      observer.observe(host);
    }
    const metricLabel = METRICS.find(([k]) => k === metric)[1];
    return card("使用趨勢", {
      desc: `${scopeName} · ${RANGES.find(([v]) => v === hours)[1]} · 每${timeline && timeline.bucket_seconds >= 86400 ? "天" : "小時"}的${metricLabel}`,
      actions: seg,
    }, host);
  }

  // The API only returns buckets that have data; fill the gaps so time runs evenly.
  function buildSeries(timeline, now) {
    const b = timeline.bucket_seconds || 3600;
    const byStart = new Map();
    for (const p of timeline.points || []) {
      const ts = p.start != null ? p.start : p.ts;
      byStart.set(Math.floor(ts / b) * b, p);
    }
    const last = Math.floor(now / b) * b;
    const count = Math.max(1, Math.ceil((hours * 3600) / b));
    const out = [];
    for (let i = count - 1; i >= 0; i--) {
      const start = last - i * b;
      const p = byStart.get(start) || {};
      out.push({start, requests: p.requests || 0, input: p.input || 0, output: p.output || 0, errors: p.errors});
    }
    return out;
  }

  function niceMax(v) {
    if (v <= 4) return 4;          // whole-number ticks: 0 / 2 / 4
    const pow = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 2, 4, 5, 8, 10]) if (v <= m * pow) return m * pow;
    return 10 * pow;
  }

  function bucketLabel(start, bucket, withDate) {
    const d = new Date(start * 1000);
    const date = `${d.getMonth() + 1}/${d.getDate()}`;
    if (bucket >= 86400) return date;
    return withDate ? `${date} ${fmtClock(start)}` : fmtClock(start);
  }

  function drawChart(host, series, bucket) {
    const width = Math.max(320, Math.floor(host.clientWidth));
    if (host.dataset.w === String(width) && host.dataset.m === metric && host.dataset.sig === String(series.length) + data.at) return;
    host.dataset.w = String(width);
    host.dataset.m = metric;
    host.dataset.sig = String(series.length) + data.at;
    const height = 220, left = 46, right = 8, top = 12, bottom = 26;
    const plotW = width - left - right, plotH = height - top - bottom;
    const values = series.map((p) => p[metric]);
    const total = values.reduce((a, v) => a + v, 0);
    const max = niceMax(Math.max(...values));
    const slot = plotW / series.length;
    const barW = Math.max(1, Math.min(24, slot - 2));
    const y = (v) => top + plotH - (v / max) * plotH;
    const metricLabel = METRICS.find(([k]) => k === metric)[1];

    const chart = svg("svg", {class: "chart", viewBox: `0 0 ${width} ${height}`, width, height, role: "img",
      "aria-label": `${metricLabel}趨勢圖，合計 ${fmtInt(total)}`});
    for (const frac of [0, 0.5, 1]) {
      const yy = Math.round(y(max * frac)) + 0.5;
      chart.append(svg("line", {class: frac === 0 ? "axis-line" : "grid-line", x1: left, x2: width - right, y1: yy, y2: yy}),
        svg("text", {class: "tick", x: left - 8, y: yy + 4, "text-anchor": "end"}, fmtCompact(max * frac)));
    }
    const labelEvery = Math.max(1, Math.ceil(series.length / Math.max(2, Math.floor(plotW / 86))));
    const tip = h("div", {class: "chart-tip", hidden: true});
    const bars = [];
    series.forEach((p, i) => {
      const x = left + i * slot;
      const v = p[metric];
      const bh = v > 0 ? Math.max(2, (v / max) * plotH) : 0;
      const bx = x + (slot - barW) / 2, by = top + plotH - bh, r = Math.min(4, barW / 2, bh);
      const bar = v > 0 ? svg("path", {class: "bar", d:
        `M${bx},${top + plotH}V${by + r}Q${bx},${by} ${bx + r},${by}H${bx + barW - r}Q${bx + barW},${by} ${bx + barW},${by + r}V${top + plotH}Z`}) : null;
      if (bar) chart.append(bar);
      bars.push(bar);
      if ((series.length - 1 - i) % labelEvery === 0) {
        const prev = series[i - labelEvery];
        const newDay = !prev || new Date(prev.start * 1000).getDate() !== new Date(p.start * 1000).getDate();
        const anchor = i === series.length - 1 ? "end" : "middle";
        chart.append(svg("text", {class: "tick", x: anchor === "end" ? width - right : x + slot / 2, y: height - 8,
          "text-anchor": anchor}, bucketLabel(p.start, bucket, newDay && bucket < 86400 && series.length > 24)));
      }
      const hit = svg("rect", {class: "hit", x, y: top, width: slot, height: plotH});
      hit.addEventListener("pointerenter", () => {
        bars.forEach((b, j) => b && b.classList.toggle("dim", j !== i));
        clear(tip,
          h("div", {class: "tip-time"}, bucket >= 86400
            ? `${bucketLabel(p.start, 0, true)} – ${bucketLabel(p.start + bucket, 0, true)}`
            : `${bucketLabel(p.start, 0, true)} – ${fmtClock(p.start + bucket)}`),
          h("div", {class: "tip-row"}, h("strong", {}, fmtInt(p.requests)), h("span", {}, "請求")),
          h("div", {class: "tip-row"}, h("strong", {}, fmtInt(p.input)), h("span", {}, "輸入 tokens")),
          h("div", {class: "tip-row"}, h("strong", {}, fmtInt(p.output)), h("span", {}, "輸出 tokens")),
          p.errors != null ? h("div", {class: "tip-row"}, h("strong", {}, fmtInt(p.errors)), h("span", {}, "錯誤")) : null);
        tip.hidden = false;
        const cx = x + slot / 2;
        const tw = tip.offsetWidth;
        tip.style.left = Math.max(4, Math.min(width - tw - 4, cx - tw / 2)) + "px";
        tip.style.top = "4px";
      });
      chart.append(hit);
    });
    chart.addEventListener("pointerleave", () => {
      tip.hidden = true;
      bars.forEach((b) => b && b.classList.remove("dim"));
    });
    clear(host, chart, tip, total === 0 ? h("div", {class: "chart-empty chart-empty-over muted"}, "這段期間沒有請求") : null);
  }

  // ---------------------------------------------------------------- recent requests
  function recentCard(events, scopeName) {
    if (!events.length) {
      return card("最近的請求", {desc: scopeName}, emptyState("clock", "還沒有請求紀錄",
        "有人用 API Key 呼叫（或在本機呼叫 /v1）之後，最近的請求會列在這裡。"));
    }
    return card("最近的請求", {desc: `${scopeName} · 最新 ${events.length} 筆`, cls: "flush"},
      h("div", {class: "table-wrap"}, h("table", {class: "table recent-table"},
        h("thead", {}, h("tr", {}, h("th", {}, "時間"), h("th", {}, "金鑰"), h("th", {}, "模型"), h("th", {}, "狀態"),
          h("th", {class: "right"}, "輸入"), h("th", {class: "right"}, "輸出"), h("th", {class: "right"}, "耗時"),
          h("th", {class: "col-last"}, "端點"), h("th", {class: "col-last"}, "來源 IP"))),
        h("tbody", {}, events.map((e) => {
          const [label, kind] = EVENT_STATES[e.status] || [e.status, "neutral"];
          return h("tr", {},
            h("td", {class: "nowrap num", title: new Date(e.ts * 1000).toLocaleString()}, fmtWhen(e.ts, true)),
            h("td", {}, e.key_id ? (e.key_name || e.key_id) : h("span", {class: "muted"}, "本機（免金鑰）")),
            h("td", {}, e.model ? h("code", {}, e.model) : "–"),
            h("td", {}, badge(label, kind), e.error ? h("div", {class: "muted small err-text", title: e.error}, e.error) : null),
            h("td", {class: "right num"}, fmtInt(e.input_tokens)),
            h("td", {class: "right num"}, fmtInt(e.output_tokens)),
            h("td", {class: "right num nowrap"}, fmtMs(e.duration_ms)),
            h("td", {class: "muted small col-last"}, e.endpoint, e.stream ? h("span", {class: "chip chip-sm"}, "串流") : null),
            h("td", {class: "muted small num col-last"}, e.client_ip || "–"));
        })))),
      events.length >= recentLimit && recentLimit < 200 ? h("div", {class: "table-more"},
        button("顯示更多", {small: true, onclick: () => { recentLimit = Math.min(200, recentLimit * 2 + 10); load(); }})) : null);
  }

  load();
  return {
    refresh: (auto) => load(auto),
    destroy() { destroyed = true; observer.disconnect(); },
  };
}
