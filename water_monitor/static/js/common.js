// Shared by farm.js and tech.js: fetching, formatting, banners, polling.
// Every value shown comes from the backend snapshot; nothing here is a sensor value.

const SENSORS = [
  { key: "tds_mgL", name: "Salinity (TDS)", unit: "mg/L", dec: 0 },
  { key: "ph", name: "pH", unit: "", dec: 2 },
  { key: "turbidity_ntu", name: "Turbidity", unit: "NTU", dec: 2 },
  { key: "water_level_cm", name: "Water level", unit: "cm", dec: 1 },
  { key: "temp_c", name: "Temperature", unit: "°C", dec: 1 },
];
const STATUS_ICON = { SAFE: "✓", BLEND: "!", TREAT: "✕", UNKNOWN: "?" };
const TRUST_CLASS = { ok: "st-good", suspect: "st-warning", offline: "st-unknown" };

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
  if (s === null) return "never";
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

function localTime(isoTs) {
  return isoTs ? new Date(isoTs).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
}

// Banners shared by both views: test data, device offline, backend unreachable.
function renderBanners(el, snap, error, t = s => s) {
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
  el.innerHTML = parts.join("");
}

// Poll /api/v1/state every 2 s; call onState(snap, error). Also ticks "updated Xs ago" every second.
function startPolling(onState, onTick) {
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
  setInterval(() => onTick && onTick(last), 1000);
}

async function ackAlert(id) {
  await api(`/api/v1/alerts/${id}/ack`, { method: "POST" });
}
