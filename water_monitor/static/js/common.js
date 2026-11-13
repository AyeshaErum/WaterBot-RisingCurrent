// Shared by farm.js and tech.js: fetching, formatting, icons, meters, banners, polling.
// Every value shown comes from the backend snapshot; nothing here is a sensor value.

const SENSORS = [
  { key: "tds_mgL", name: "Salinity (TDS)", ar: "الملوحة", unit: "mg/L", dec: 0, icon: "droplet" },
  { key: "ph", name: "pH", ar: "الحموضة", unit: "", dec: 2, icon: "flask" },
  { key: "temp_c", name: "Water temperature", ar: "حرارة الماء", unit: "°C", dec: 1, icon: "thermo" },
  { key: "turbidity_ntu", name: "Turbidity", ar: "العكارة", unit: "NTU", dec: 2, icon: "waves" },
  { key: "water_level_cm", name: "Water level", ar: "مستوى الماء", unit: "cm", dec: 1, icon: "tank" },
];
const STATUS_ICON = { SAFE: "✓", BLEND: "!", TREAT: "✕", UNKNOWN: "?" };
const TRUST_CLASS = { ok: "st-good", suspect: "st-warning", offline: "st-unknown" };

// Small stroke icon set (24×24, lucide-style), drawn inline so it works offline.
const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
  cpu: '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
  filter: '<path d="M22 3H2l8 9.46V19l4 2v-8.54L22 3z"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  send: '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
  droplet: '<path d="M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5C6 11.1 5 13 5 15a7 7 0 0 0 7 7z"/>',
  flask: '<path d="M10 2v7.5L4.7 20.5a1 1 0 0 0 .9 1.5h12.8a1 1 0 0 0 .9-1.5L14 9.5V2"/><path d="M8.5 2h7"/><path d="M7 16h10"/>',
  thermo: '<path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/>',
  waves: '<path d="M2 6c.6.5 1.2 1 2.5 1C7 7 7 5 9.5 5c2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/><path d="M2 12c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/><path d="M2 18c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/>',
  tank: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  wifi: '<path d="M5 12.55a11 11 0 0 1 14 0"/><path d="M1.5 9a16 16 0 0 1 21 0"/><path d="M8.5 16.1a6 6 0 0 1 7 0"/><circle cx="12" cy="20" r="1"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  trend: '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
  zap: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  sparkles: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/><path d="M19 3v4M17 5h4"/>',
  leaf: '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10Z"/><path d="M2 21c0-3 1.9-5.4 5.1-6C9.5 14.5 12 13 13 12"/>',
  ban: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
  check: '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
  alert: '<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3"/><path d="M12 9v4M12 17h.01"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15 15 0 0 1 4 10 15 15 0 0 1-4 10 15 15 0 0 1-4-10 15 15 0 0 1 4-10z"/>',
  recycle: '<path d="M7 19H4.8a1.8 1.8 0 0 1-1.6-2.7L7.2 9.5"/><path d="m11 19 4-3-4-3"/><path d="M15 16h4.2a1.8 1.8 0 0 0 1.6-2.7l-1.9-3.4"/><path d="m14.8 5-1.2-2a1.8 1.8 0 0 0-3.2 0l-2.3 4"/><path d="m5.5 7 2.2 1.2L9 6"/>',
};
function icon(name, cls = "i") {
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}
function hydrateIcons(root = document) {
  root.querySelectorAll("svg[data-icon]").forEach(el => {
    el.setAttribute("viewBox", "0 0 24 24");
    el.setAttribute("aria-hidden", "true");
    el.innerHTML = ICONS[el.dataset.icon] || "";
  });
}

// Segmented bar meter. fraction 0..1; colour can be a single CSS colour or fn(segmentFraction) -> colour.
function meter(fraction, color = "var(--series)", n = 18) {
  const on = Math.round(Math.max(0, Math.min(1, fraction ?? 0)) * n);
  let html = "";
  for (let i = 0; i < n; i++) {
    const c = typeof color === "function" ? color((i + 0.5) / n) : color;
    html += i < on ? `<span class="on" style="--c:${c}"></span>` : "<span></span>";
  }
  return `<div class="meter">${html}</div>`;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function fmt(v, dec = 0) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return Number(v).toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function secondsSince(isoTs) {
  return isoTs ? Math.max(0, Math.round((Date.now() - Date.parse(isoTs)) / 1000)) : null;
}

function agoText(s) {
  if (s === null || s === undefined) return "never";
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

function localTime(isoTs) {
  return isoTs ? new Date(isoTs).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
}

// Status of a sensor value for colouring meters (uses thresholds from the snapshot).
function sensorTone(s, key) {
  const v = s.smoothed[key], th = s.thresholds;
  if (s.health[key].trust !== "ok" || v == null) return "var(--unknown)";
  if (key === "tds_mgL") {
    const limit = s.crops.find(c => c.crop === s.selected_crop).limit_mgL;
    return v > limit ? "var(--critical)" : v > 0.9 * limit ? "var(--warning)" : "var(--good)";
  }
  if (key === "ph") {
    if (v < th.ph.unsafe_min || v > th.ph.unsafe_max) return "var(--critical)";
    return v < th.ph.ok_min || v > th.ph.ok_max ? "var(--warning)" : "var(--good)";
  }
  if (key === "turbidity_ntu") {
    return v > th.turbidity_ntu.unsafe_above ? "var(--critical)" : v > th.turbidity_ntu.prefilter_above ? "var(--warning)" : "var(--good)";
  }
  return "var(--series)";
}

// Display range for each meter (scale only, not data). TDS and level come from the snapshot.
function meterFraction(s, key, v) {
  if (v == null) return 0;
  const limit = s.crops.find(c => c.crop === s.selected_crop).limit_mgL;
  const max = { tds_mgL: limit * 1.6, ph: 14, temp_c: 50, turbidity_ntu: s.thresholds.turbidity_ntu.unsafe_above,
                water_level_cm: s.thresholds.tank_depth_cm }[key];
  return v / max;
}

// Shared chrome: banners, sidebar device box, bell count, alert banner.
function renderChrome(snap, error, t = x => x) {
  const parts = [];
  if (error) {
    parts.push(`<div class="banner offline">⚠ ${esc(t("Cannot reach the monitor backend"))} (${esc(error)})</div>`);
  } else if (snap) {
    if (snap.source && snap.source !== "esp32") {
      const label = snap.source === "replay" ? "REPLAY of recorded session" : "SCENARIO – test data, not live";
      parts.push(`<div class="banner test">🧪 ${esc(t(label))} (source: ${esc(snap.source)})</div>`);
    }
    if (!snap.device.online) {
      parts.push(`<div class="banner offline">📡 ${esc(t("Well monitor offline"))} – ${esc(t("last seen"))} ${esc(agoText(snap.device.last_seen_s))}</div>`);
    }
  }
  document.getElementById("banners").innerHTML = parts.join("");
  if (!snap) return;
  document.getElementById("side-well").textContent = snap.well_name || "";
  document.getElementById("side-device").innerHTML =
    `<span class="${snap.device.online ? "st-good" : "st-critical"}"><span class="dot"></span></span> ESP32 ${esc(snap.device.online ? t("online") : t("offline"))}`;
  const open = snap.alerts_open || [];
  document.getElementById("bell-count").textContent = open.filter(a => !a.acknowledged_at).length || "";

  const box = document.getElementById("alert");
  if (!open.length) { box.innerHTML = ""; return; }
  const a = open.find(x => !x.acknowledged_at) || open[0];
  const more = open.length > 1 ? ` (+${open.length - 1} ${t("more")})` : "";
  box.innerHTML = `<div class="banner alert ${a.severity === "warning" ? "warning" : ""} ${a.acknowledged_at ? "acked" : ""}">
      <span>${a.severity === "critical" ? "🚨" : "⚠️"} ${esc(a.message)}${esc(more)}</span>
      ${a.acknowledged_at ? "" : `<button class="btn" type="button" data-ack="${a.id}">${esc(t("Acknowledge"))}</button>`}
    </div>`;
  const btn = box.querySelector("[data-ack]");
  if (btn) btn.onclick = async () => { btn.disabled = true; await ackAlert(btn.dataset.ack).catch(() => {}); };
}

// Poll /api/v1/state every 2 s; call onState(snap, error). Also ticks "updated Xs ago" every second.
function startPolling(onState, t = x => x) {
  let last = null;
  async function poll() {
    try {
      last = await api("/api/v1/state");
      onState(last, null);
    } catch (e) {
      onState(last, e.message);
    }
  }
  poll();
  setInterval(poll, 2000);
  setInterval(() => {
    document.getElementById("updated").textContent = last ? `${t("updated")} ${agoText(secondsSince(last.ts))}` : "…";
  }, 1000);
}

async function ackAlert(id) {
  await api(`/api/v1/alerts/${id}/ack`, { method: "POST" });
}

hydrateIcons();
