// Technical view: every panel reads the snapshot (/api/v1/state) or the history/alerts/messages APIs.

const $ = id => document.getElementById(id);
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
let snap = null;
const hasChart = typeof Chart !== "undefined";  // CDN may be unreachable offline

// ---------- header + sensor cards ----------

const sensorLabel = key => (SENSORS.find(x => x.key === key) || { name: key }).name;
function anomalyText(s) {
  const h = s.health, m = s.anomaly_model;
  if (!m || !m.trained) return "learning – needs more data";
  const names = (h.anomaly_drivers || []).map(sensorLabel).join(", ");
  if (h.anomaly) return `ANOMALY · ${names}`;
  if (h.anomaly_flagged) return `unusual reading · ${names}`;
  return `normal · score ${fmt(h.anomaly_score, 2)}`;
}

function renderStatus(s) {
  const d = s.device, llm = s.services.llm;
  const llmText = !llm.provider ? "off – templates" : llm.last_error ? `last call failed · ${llm.calls} calls` :
    llm.last_ok ? `ok · ${llm.calls} calls · ${llm.served_by || llm.model}` : `idle – runs on alerts / when asked`;
  const cells = [
    ["wifi", "Device", d.online ? `online · ${agoText(d.last_seen_s)}` : `offline · ${agoText(d.last_seen_s)}`],
    ["activity", "Source · uptime", `${s.source || "—"} · ${d.uptime_s != null ? fmt(d.uptime_s / 60) + " min" : "—"}`],
    ["sparkles", "LLM", llmText],
    ["send", "WhatsApp", s.services.whatsapp === "live" ? "live (Twilio)" : "dry-run (logged only)"],
    ["alert", "Anomaly detector", anomalyText(s)],
  ];
  $("status-kpis").innerHTML = cells.map(([ic, label, val]) =>
    `<div class="kpi"><div class="ic-circle">${icon(ic)}</div><div style="min-width:0"><div class="label">${esc(label)}</div>
      <div class="value" title="${esc(label === "LLM" && llm.last_error ? llm.last_error : val)}">${esc(val)}</div></div></div>`).join("");
  $("subline").textContent = `${fmt(s.stats_24h ? s.stats_24h.count : null)} readings in 24 h · ` +
    `${fmt(d.buffered_recovered)} buffered readings recovered · crop: ${s.selected_crop}`;
}

function renderSensors(s) {
  const el = $("sensors");
  if (!el.children.length) {
    el.innerHTML = SENSORS.map(x => `<div class="cond" id="s-${x.key}">
        <div class="name"><span style="display:flex;gap:8px;align-items:center">${icon(x.icon)} ${esc(x.name)}</span><span data-badge></span></div>
        <div class="line"><div class="val"><span data-v>—</span><span class="u">${esc(x.unit)}</span></div><div data-meter></div></div>
        <div class="mm" data-mm></div>
        <div class="extra" data-volt></div>
        <div class="extra" data-reason></div>
        <div class="spark"><canvas data-spark></canvas></div></div>`).join("");
  }
  const st = s.stats_24h || {};
  for (const x of SENSORS) {
    const card = $(`s-${x.key}`), h = s.health[x.key], mm = st[x.key] || {};
    card.querySelector("[data-v]").textContent = fmt(s.readings[x.key], x.dec);
    card.querySelector("[data-meter]").innerHTML = meter(h.trust === "offline" ? 0 : meterFraction(s, x.key, s.readings[x.key]), sensorTone(s, x.key));
    card.querySelector("[data-mm]").innerHTML = `<b>min</b>${fmt(mm.min, x.dec)} &nbsp; <b>max</b>${fmt(mm.max, x.dec)}`;
    const volt = s.raw_volts[x.key];
    card.querySelector("[data-volt]").textContent = x.key === "temp_c" ? "digital sensor (DS18B20) – no voltage" :
      volt != null ? `raw ${fmt(volt, 3)} V` : "raw voltage not sent by firmware";
    card.querySelector("[data-badge]").innerHTML = `<span class="pill ${TRUST_CLASS[h.trust]}"><span class="dot"></span>${esc(h.trust)}</span>`;
    card.querySelector("[data-reason]").textContent = h.reasons.join("; ");
  }
}

function renderVerdict(s) {
  const v = s.verdict;
  const crop = s.crops.find(c => c.crop === s.selected_crop);
  $("verdict-detail").innerHTML = `
    <div class="st-${v.status}"><span class="pill"><span class="dot"></span>${STATUS_ICON[v.status]} ${esc(v.status)}</span>
      <b style="margin-inline-start:8px">${esc(v.headline_en)}</b></div>
    <p class="small" style="margin:8px 0 4px">Crop: <b>${esc(s.selected_crop)}</b> · limit ${fmt(crop.limit_mgL)} mg/L
      · smoothed TDS ${fmt(s.smoothed.tds_mgL, 1)} mg/L (mean of last 5)</p>
    <ul class="small" style="margin:4px 0;padding-inline-start:18px">
      ${v.reasons.map(r => `<li>${esc(r)}</li>`).join("")}
      ${v.warnings.map(r => `<li>⚠️ ${esc(r)}</li>`).join("")}
    </ul>
    ${v.provisional ? `<p class="small muted">Provisional – excluded sensors: ${esc(v.excluded_sensors.join(", "))}</p>` : ""}`;
  $("tds-limit-note").textContent = `· dashed = ${s.selected_crop} limit`;
}

// ---------- charts ----------

// Draws horizontal threshold lines and shaded ranges (keeps a single y-axis).
const bandsPlugin = {
  id: "bands",
  beforeDatasetsDraw(chart, _args, opts) {
    const { ctx, chartArea: a, scales: { y } } = chart;
    if (!a) return;
    ctx.save();
    for (const r of opts.ranges || []) {
      const top = y.getPixelForValue(r.to), bottom = y.getPixelForValue(r.from);
      ctx.fillStyle = r.color;
      ctx.fillRect(a.left, Math.max(a.top, top), a.right - a.left, Math.min(a.bottom, bottom) - Math.max(a.top, top));
    }
    for (const l of opts.lines || []) {
      const py = y.getPixelForValue(l.y);
      if (py < a.top || py > a.bottom) continue;
      ctx.strokeStyle = l.color; ctx.lineWidth = 1.5; ctx.setLineDash(l.dash || [6, 4]);
      ctx.beginPath(); ctx.moveTo(a.left, py); ctx.lineTo(a.right, py); ctx.stroke();
      ctx.setLineDash([]); ctx.fillStyle = l.color; ctx.font = "11px system-ui";
      ctx.fillText(l.label, a.left + 6, py - 4);
    }
    ctx.restore();
  },
};

// Readable y ranges: small sensor noise shouldn't fill the whole chart.
// suggestedMin/Max only widen the axis; real values outside still stretch it.
function yRange(key, data, s) {
  const v = data.filter(x => x != null);
  const lo = v.length ? Math.min(...v) : 25, hi = v.length ? Math.max(...v) : 25;
  const limit = s.crops.find(c => c.crop === s.selected_crop).limit_mgL, th = s.thresholds;
  const [min, max] = {
    tds_mgL: [0, limit * 1.1],                                   // crop limit always in view
    ph: [4, 10],                                                 // ok band + unsafe lines in view
    turbidity_ntu: [0, th.turbidity_ntu.prefilter_above * 2],    // pre-filter line in view
    water_level_cm: [0, th.tank_depth_cm],                       // empty .. full tank
    temp_c: [Math.floor(lo) - 2, Math.ceil(hi) + 2],
  }[key] || [undefined, undefined];
  return { suggestedMin: min, suggestedMax: max };
}

// Threshold lines / ranges per sensor, shared by the live and historical charts.
function thresholdOpts(s) {
  const limit = s.crops.find(c => c.crop === s.selected_crop).limit_mgL, th = s.thresholds;
  return {
    tds_mgL: { lines: [{ y: limit, color: css("--critical"), label: `${s.selected_crop} limit ${fmt(limit)}` }] },
    ph: { ranges: [{ from: th.ph.ok_min, to: th.ph.ok_max, color: css("--band") }],
          lines: [{ y: th.ph.unsafe_min, color: css("--critical"), label: `unsafe < ${th.ph.unsafe_min}` },
                  { y: th.ph.unsafe_max, color: css("--critical"), label: `unsafe > ${th.ph.unsafe_max}` }] },
    turbidity_ntu: { lines: [{ y: th.turbidity_ntu.prefilter_above, color: css("--warning"), label: `pre-filter > ${th.turbidity_ntu.prefilter_above}` }] },
  };
}

const anomalyDataset = () => ({ label: "Anomaly", data: [], showLine: false, borderWidth: 0, pointRadius: 5, pointHoverRadius: 7,
  pointBackgroundColor: css("--critical"), pointBorderColor: "#fff", pointBorderWidth: 1.5 });

const charts = {}, sparks = {};
function lineChart(canvas, spark = false) {
  const series = { data: [], borderColor: css("--series"), borderWidth: 2, pointRadius: 0,
    pointHoverRadius: 4, tension: 0.2, spanGaps: false };
  return new Chart(canvas, {
    type: "line",
    data: { labels: [], datasets: spark ? [series] : [series, anomalyDataset()] },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { display: false }, tooltip: { enabled: !spark }, bands: {} },
      scales: spark ? { x: { display: false }, y: { display: false } } : {
        x: { ticks: { color: css("--muted"), maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
        y: { ticks: { color: css("--muted") }, grid: { color: css("--grid") } },
      },
    },
    plugins: [bandsPlugin],
  });
}

async function refreshHistory() {
  if (!hasChart || !snap) return;
  let rows, anomalies = [];
  try {
    rows = await api(`/api/v1/history?hours=1&fields=${SENSORS.map(x => x.key).join(",")}`);
  } catch (e) { return; }
  try { anomalies = await api("/api/v1/anomalies?hours=1"); } catch (e) { /* markers are optional */ }
  const labels = rows.map(r => localTime(r.ts));
  const opts = thresholdOpts(snap);
  lastRows = rows;
  for (const x of SENSORS) {
    const data = rows.map(r => r[x.key]);
    const flagged = new Set(anomalies.filter(a => a.drivers.includes(x.key)).map(a => a.ts));
    if (!charts[x.key]) charts[x.key] = lineChart($(`c-${x.key}`));
    const c = charts[x.key];
    c.data.labels = labels; c.data.datasets[0].data = data; c.data.datasets[0].label = x.name;
    c.data.datasets[1].data = rows.map(r => (flagged.has(r.ts) ? r[x.key] : null));
    c.options.plugins.bands = opts[x.key] || {};
    Object.assign(c.options.scales.y, yRange(x.key, data, snap));
    c.update();
    const canvas = document.querySelector(`#s-${x.key} [data-spark]`);
    if (canvas) {
      if (!sparks[x.key]) sparks[x.key] = lineChart(canvas, true);
      sparks[x.key].data.labels = labels.slice(-60);
      sparks[x.key].data.datasets[0].data = data.slice(-60);
      Object.assign(sparks[x.key].options.scales.y, yRange(x.key, data.slice(-60), snap));
      sparks[x.key].update();
    }
  }
}

// ---------- forecast ----------

let lastRows = [], fcChart = null;
function renderForecast(s) {
  const f = s.forecast;
  if (!f) {
    $("fc-text").innerHTML = `<span class="muted">Not enough trusted TDS readings yet – the trend needs at least 15 recent readings from a trusted salinity sensor.</span>`;
  } else {
    const word = { rising: "Rising – getting saltier", falling: "Falling – improving", stable: "Stable" }[f.trend];
    const eta = f.minutes_to_limit != null ? ` · reaches the ${esc(s.selected_crop)} limit (${fmt(f.limit_mgL)} mg/L) in ~${fmt(f.minutes_to_limit, 1)} min` :
      f.trend === "rising" && f.current_fit_mgL >= f.limit_mgL ? " · already above the limit" : "";
    $("fc-text").innerHTML = `<b>${esc(word)}</b>${eta}<div class="muted">slope ${fmt(f.slope_mgL_per_min, 2)} ± ${fmt(f.slope_se, 2)} mg/L per min ·
      r² ${fmt(f.r2, 2)} · ${f.window_points} readings · stable if |slope| &lt; ${fmt(s.thresholds.forecast_stable, 1)}</div>`;
  }
  if (!hasChart) return;
  if (!fcChart) {
    fcChart = new Chart($("c-forecast"), {
      type: "line",
      data: { datasets: [
        { label: "Measured", data: [], borderColor: css("--series"), borderWidth: 2, pointRadius: 0, tension: 0.2 },
        { label: "Low", data: [], borderWidth: 0, pointRadius: 0, fill: false },
        { label: "Uncertainty", data: [], borderWidth: 0, pointRadius: 0, fill: "-1", backgroundColor: css("--band") },
        { label: "Projection", data: [], borderColor: css("--series"), borderWidth: 2, borderDash: [6, 4], pointRadius: 0 },
      ] },
      options: {
        animation: false, responsive: true, maintainAspectRatio: false,
        interaction: { mode: "nearest", axis: "x", intersect: false },
        plugins: { legend: { display: false }, bands: {},
          tooltip: { filter: i => i.dataset.label !== "Low",
            callbacks: { title: i => `${i[0].parsed.x >= 0 ? "+" : ""}${fmt(i[0].parsed.x, 1)} min` } } },
        scales: {
          x: { type: "linear", ticks: { color: css("--muted"), callback: v => `${v > 0 ? "+" : ""}${fmt(v, 1)} min` }, grid: { display: false } },
          y: { ticks: { color: css("--muted") }, grid: { color: css("--grid") } },
        },
      },
      plugins: [bandsPlugin],
    });
  }
  const ref = Date.parse(s.ts), m = ts => (Date.parse(ts) - ref) / 60000;
  const obs = lastRows.filter(r => r.tds_mgL != null).slice(-(f ? f.window_points : 60)).map(r => ({ x: m(r.ts), y: r.tds_mgL }));
  const p = f ? f.projection : [];
  const start = obs.length && f ? [{ x: obs[obs.length - 1].x, y: f.current_fit_mgL }] : [];
  const ds = fcChart.data.datasets;
  ds[0].data = obs;
  ds[1].data = start.concat(p.map(q => ({ x: m(q.ts), y: q.low })));
  ds[2].data = start.concat(p.map(q => ({ x: m(q.ts), y: q.high })));
  ds[3].data = start.concat(p.map(q => ({ x: m(q.ts), y: q.tds_mgL })));
  const limit = s.crops.find(c => c.crop === s.selected_crop).limit_mgL;
  fcChart.options.plugins.bands = { lines: [{ y: limit, color: css("--critical"), label: `${s.selected_crop} limit ${fmt(limit)}` }] };
  Object.assign(fcChart.options.scales.y, yRange("tds_mgL", [], s));
  fcChart.update();
}

// ---------- RO mixture panel ----------

let assumptionsBuilt = false;
function renderBlend(s) {
  const b = s.blend;
  const modeText = { blend: "Blend RO water with well water", no_ro: "No RO needed – well water is within the target",
    treat_first: "Treat first – blending cannot fix this", unknown: "Cannot plan – salinity sensor not trusted" };
  $("blend-mode").innerHTML = `<b>${esc(modeText[b.mode] || b.mode)}</b>` +
    (b.mode === "blend" ? ` · ${fmt(b.ro_pct, 1)}% RO / ${fmt(b.well_pct, 1)}% well water` : "");
  $("steps").innerHTML = b.steps.length
    ? `<tr><th>#</th><th>Step</th><th>Formula / values</th><th class="num">Result</th></tr>` +
      b.steps.map((st, i) => `<tr><td>${i + 1}</td><td>${esc(st.label)}</td>
        <td><div>${esc(st.formula)}</div><div class="muted">${esc(st.values)}</div></td>
        <td class="num"><b>${esc(st.result)}</b></td></tr>`).join("")
    : `<tr><td class="muted">${esc(b.message)}</td></tr>`;

  if (b.baseline) {
    $("compare").innerHTML = [["Energy", "energy_kwh", "kWh", b.energy_kwh], ["Brine", "brine_m3", "m³", b.brine_m3],
      ["Pumped from well", "pumped_m3", "m³", b.pumped_m3]].map(([name, key, unit, val]) => {
      const base = b.baseline[key], sv = b.savings[key];
      const w = v => `${base ? Math.max(0, (v / base) * 100) : 0}%`;
      return `<div class="crow"><div>${name}<div class="small muted">saves ${fmt(sv.abs, 2)} ${unit} (${fmt(sv.pct)}%)</div></div>
        <div class="bars">
          <div class="bar-line"><div class="bar base" style="width:${w(base)}"></div><span class="small">all RO ${fmt(base, 2)} ${unit}</span></div>
          <div class="bar-line"><div class="bar" style="width:${w(val)}"></div><span class="small">blend ${fmt(val, 2)} ${unit}</span></div>
        </div></div>`;
    }).join("");
  } else {
    $("compare").innerHTML = `<p class="muted small">${esc(b.message)}</p>`;
  }
  renderInsight($("insight"), s);

  if (!assumptionsBuilt) {  // build once so typing isn't overwritten by polling
    $("assumptions").innerHTML = b.assumptions.map(a => `<label>${esc(a.label)}${a.unit ? ` (${esc(a.unit)})` : ""}
        <input name="${esc(a.key)}" type="number" step="any" value="${a.value}" required>
        <span class="assumption">${esc(a.note || "assumption")}</span></label>`).join("");
    assumptionsBuilt = true;
  }
}

$("assumptions").onsubmit = async e => {
  e.preventDefault();
  const blend = Object.fromEntries(new FormData(e.target).entries());
  try {
    await api("/api/v1/settings", { method: "POST", body: { blend } });
    $("assume-toast").textContent = "Saved – the calculation updates within 2 s.";
  } catch (err) { $("assume-toast").textContent = `Not saved: ${err.message}`; }
};
$("reset-assumptions").onclick = async () => {
  const r = await api("/api/v1/settings", { method: "POST", body: { blend_reset: true } });
  for (const [k, v] of Object.entries(r.blend)) {
    const input = $("assumptions").querySelector(`[name="${k}"]`);
    if (input) input.value = v;
  }
  $("assume-toast").textContent = "Reset to config.yaml values.";
};
$("send-plan").onclick = async () => {
  $("send-plan").disabled = true;
  $("send-toast").textContent = "Sending…";
  try {
    const r = await api("/api/v1/actions/send_plan", { method: "POST" });
    $("send-toast").textContent = r.status === "sent" ? "Sent ✓" : r.status === "dry_run" ? "Dry-run: logged, not sent" : `Failed: ${r.error}`;
    $("plan-preview").hidden = false;
    $("plan-preview").textContent = r.body;
    refreshTables();
  } catch (e) { $("send-toast").textContent = `Failed: ${e.message}`; }
  $("send-plan").disabled = false;
};

// ---------- health, ML, tables ----------

function renderHealth(s) {
  $("health").innerHTML = `<tr><th>Sensor</th><th>Trust</th><th>Reasons</th></tr>` + SENSORS.map(x => {
    const h = s.health[x.key];
    return `<tr><td>${esc(x.name)}</td><td><span class="pill ${TRUST_CLASS[h.trust]}"><span class="dot"></span>${esc(h.trust)}</span></td>
      <td>${esc(h.reasons.join("; ") || "–")}</td></tr>`;
  }).join("");
  const m = s.anomaly_model;
  $("anomaly").textContent = !m || !m.trained
    ? "Anomaly detection: learning – the Isolation Forest trains once enough recent readings exist."
    : `Anomaly detection (Isolation Forest, trained on ${fmt(m.n_train)} readings from the last 24 h, ` +
      `retrained every 10 min): ${anomalyText(s)}.`;
}

function renderML(s) {
  const m = s.source_ml;
  if (!m) { $("ml").innerHTML = `<p class="muted">Contamination-source model not trained yet.</p>`; return; }
  $("ml").innerHTML = `<p>Prediction: <b>${esc(m.label)}</b> (${fmt(m.confidence * 100)}% confidence)</p>` +
    Object.entries(m.probabilities).map(([k, p]) => `<div class="compare"><div class="crow"><div>${esc(k)}</div>
      <div class="bar-line"><div class="bar" style="width:${p * 100}%"></div><span class="small">${fmt(p * 100)}%</span></div></div></div>`).join("");
}

async function refreshTables() {
  try {
    const alerts = await api("/api/v1/alerts?status=all");
    $("alerts").innerHTML = `<tr><th>Opened</th><th>Type</th><th>Message</th><th>Closed</th><th></th></tr>` +
      (alerts.length ? alerts.map(a => `<tr><td>${esc(localTime(a.opened_at))}</td>
        <td><span class="pill st-critical"><span class="dot"></span>${esc(a.type)}</span></td>
        <td>${esc(a.message)}</td><td>${a.closed_at ? esc(localTime(a.closed_at)) : "<b>open</b>"}</td>
        <td>${!a.closed_at && !a.acknowledged_at ? `<button class="btn" type="button" data-ack="${a.id}">Ack</button>` : a.acknowledged_at ? "acked" : ""}</td></tr>`).join("")
        : `<tr><td colspan="5" class="muted">No alerts yet.</td></tr>`);
    $("alerts").querySelectorAll("[data-ack]").forEach(b => { b.onclick = async () => { await ackAlert(b.dataset.ack); refreshTables(); }; });

    const msgs = await api("/api/v1/messages");
    $("messages").innerHTML = `<tr><th>Time</th><th>Kind</th><th>Status</th><th>Message</th></tr>` +
      (msgs.length ? msgs.map(m => `<tr><td>${esc(localTime(m.ts))}</td><td>${esc(m.kind)}</td>
        <td>${esc(m.status)}${m.error ? `<div class="small muted">${esc(m.error)}</div>` : ""}</td>
        <td style="white-space:pre-wrap">${esc(m.body)}</td></tr>`).join("")
        : `<tr><td colspan="4" class="muted">No messages yet.</td></tr>`);
  } catch (e) { /* backend down: banner already shows it */ }
}

// ---------- historical tab ----------

let histHours = 24, histBusy = false;
const histCharts = {};

function histChart(canvas) {
  return new Chart(canvas, {
    type: "line",
    data: { datasets: [
      { label: "Lowest", data: [], borderWidth: 0, pointRadius: 0, fill: false },
      { label: "Highest", data: [], borderWidth: 0, pointRadius: 0, fill: "-1", backgroundColor: css("--band") },
      { label: "Average", data: [], borderColor: css("--series"), borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.2 },
      anomalyDataset(),
    ] },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false,
      interaction: { mode: "nearest", axis: "x", intersect: false },
      plugins: { legend: { display: false }, bands: {},
        tooltip: { filter: i => i.dataset.label !== "Lowest" && i.dataset.label !== "Highest",
          callbacks: { title: i => new Date(i[0].parsed.x).toLocaleString([], { dateStyle: "medium", timeStyle: "medium" }) } } },
      scales: {
        x: { type: "linear", ticks: { color: css("--muted"), maxTicksLimit: 7, maxRotation: 0, callback: v => histTick(v) }, grid: { display: false } },
        y: { ticks: { color: css("--muted") }, grid: { color: css("--grid") } },
      },
    },
    plugins: [bandsPlugin],
  });
}

function histTick(ms) {
  const d = new Date(ms);
  return histHours > 24 ? d.toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })
                        : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

async function refreshHistorical() {
  if (histBusy || !snap) return;
  histBusy = true;
  try {
    const [series, anomalies] = await Promise.all([
      api(`/api/v1/history/series?hours=${histHours}&points=300`),
      api(`/api/v1/anomalies?hours=${histHours}`),
    ]);
    renderHistorical(series, anomalies);
  } catch (e) {
    $("hist-note").textContent = `Could not load history: ${e.message}`;
  } finally { histBusy = false; }
}

function renderHistorical(series, anomalies) {
  const pts = series.points, sum = series.summary, opts = thresholdOpts(snap);
  const slot = series.bucket_s >= 60 ? `${fmt(series.bucket_s / 60, series.bucket_s % 60 ? 1 : 0)} min` : `${series.bucket_s} s`;
  $("hist-note").textContent = pts.length ? `${fmt(sum.count)} readings · each chart point = average of ${slot}` : "No readings in this range yet.";
  $("hist-summary-hint").textContent = `last ${histHours >= 168 ? "7 days" : histHours + " h"}`;
  $("h-tds-note").textContent = `· dashed = ${snap.selected_crop} limit`;

  const count = key => anomalies.filter(a => a.drivers.includes(key)).length;
  $("hist-summary").innerHTML = `<tr><th>Sensor</th><th class="num">Min</th><th class="num">Average</th><th class="num">Max</th><th class="num">Anomalies</th></tr>` +
    SENSORS.map(x => { const m = sum[x.key];
      return `<tr><td>${esc(x.name)} <span class="muted">${esc(x.unit)}</span></td><td class="num">${fmt(m.min, x.dec)}</td>
        <td class="num">${fmt(m.avg, x.dec)}</td><td class="num">${fmt(m.max, x.dec)}</td>
        <td class="num">${count(x.key) ? `<b>${count(x.key)}</b>` : "–"}</td></tr>`; }).join("");

  $("hist-anomalies").innerHTML = `<tr><th>Time</th><th>Sensors</th><th class="num">Score</th></tr>` +
    (anomalies.length ? anomalies.map(a => `<tr><td>${esc(new Date(a.ts).toLocaleString([], { dateStyle: "short", timeStyle: "medium" }))}</td>
      <td>${esc(a.drivers.map(sensorLabel).join(", ") || "–")}</td><td class="num">${fmt(a.score, 2)}</td></tr>`).join("")
      : `<tr><td colspan="3" class="muted">No anomalies flagged in this range.</td></tr>`);

  if (!hasChart) return;
  for (const x of SENSORS) {
    if (!histCharts[x.key]) histCharts[x.key] = histChart($(`h-${x.key}`));
    const c = histCharts[x.key], xy = f => pts.map(p => ({ x: Date.parse(p.ts), y: p[f] }));
    const [lo, hi, avg, mark] = c.data.datasets;
    lo.data = xy(`${x.key}_min`); hi.data = xy(`${x.key}_max`); avg.data = xy(x.key);
    // red dot on the average line at the slot nearest each flagged reading
    mark.data = anomalies.filter(a => a.drivers.includes(x.key)).map(a => {
      const t = Date.parse(a.ts);
      const p = avg.data.reduce((b, q) => (q.y != null && (!b || Math.abs(q.x - t) < Math.abs(b.x - t)) ? q : b), null);
      return p && { x: t, y: p.y };
    }).filter(Boolean);
    c.options.plugins.bands = opts[x.key] || {};
    const all = lo.data.concat(hi.data).map(q => q.y);
    Object.assign(c.options.scales.y, yRange(x.key, all, snap));
    c.update();
  }
}

$("range").onclick = e => {
  const b = e.target.closest("[data-hours]");
  if (!b) return;
  histHours = Number(b.dataset.hours);
  $("range").querySelectorAll(".btn-seg").forEach(x => x.classList.toggle("active", x === b));
  refreshHistorical();
};

// ---------- predictive tab ----------

const RISK_CLASS = { active: "st-critical", high: "st-critical", medium: "st-warning", low: "st-good", unknown: "st-unknown" };
const RISK_TEXT = { active: "active now", high: "high", medium: "medium", low: "low", unknown: "unknown" };
const horizonText = m => (m < 60 ? `${m} min` : m < 1440 ? `${m / 60} h` : `${m / 1440} day`);
const predCharts = {};
let predBusy = false, lastPred = null;

function predChart(canvas) {
  return new Chart(canvas, {
    type: "line",
    data: { datasets: [
      { label: "Recent average", data: [], borderColor: css("--series"), borderWidth: 2, pointRadius: 0, tension: 0.2 },
      { label: "Low", data: [], borderWidth: 0, pointRadius: 0, fill: false },
      { label: "95 % band", data: [], borderWidth: 0, pointRadius: 0, fill: "-1", backgroundColor: css("--band") },
      { label: "Forecast", data: [], borderColor: css("--series"), borderWidth: 2, borderDash: [6, 4], pointRadius: 0 },
    ] },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false,
      interaction: { mode: "nearest", axis: "x", intersect: false },
      plugins: { legend: { display: false }, bands: {},
        tooltip: { filter: i => i.dataset.label !== "Low",
          callbacks: { title: i => `${i[0].parsed.x > 0 ? "+" : ""}${fmt(i[0].parsed.x, 0)} min` } } },
      scales: {
        x: { type: "linear", ticks: { color: css("--muted"), maxTicksLimit: 7, callback: v => `${v > 0 ? "+" : ""}${fmt(v, 0)} min` }, grid: { display: false } },
        y: { ticks: { color: css("--muted") }, grid: { color: css("--grid") } },
      },
    },
    plugins: [bandsPlugin],
  });
}

async function refreshPredictions() {
  if (predBusy || !snap) return;
  predBusy = true;
  try {
    lastPred = await api("/api/v1/predictions");
    renderPredictions(lastPred);
  } catch (e) {
    $("pred-kpis").innerHTML = `<div class="kpi"><div style="min-width:0"><div class="label">Predictions</div><div class="value">not ready: ${esc(e.message)}</div></div></div>`;
  } finally { predBusy = false; }
}

function renderPredictions(p) {
  const open = (snap.alerts_open || []).filter(a => a.type === "predicted_breach");
  const worst = ["active", "high", "medium", "low", "unknown"].find(r => p.hazards.some(h => h.risk === r));
  const cells = [
    ["trend", "Forecast range", p.max_horizon_min ? `up to ${horizonText(p.max_horizon_min)} ahead` : "not enough history yet"],
    ["alert", "Early warnings open", open.length ? String(open.length) : "none"],
    ["target", "Highest risk", worst ? RISK_TEXT[worst] : "—"],
    ["clock", "Warning lead time", `${horizonText(p.lead_min)} · opens at ≥ ${fmt(p.warn_probability * 100)} %`],
  ];
  $("pred-kpis").innerHTML = cells.map(([ic, label, val]) =>
    `<div class="kpi"><div class="ic-circle">${icon(ic)}</div><div style="min-width:0"><div class="label">${esc(label)}</div>
      <div class="value" title="${esc(val)}">${esc(val)}</div></div></div>`).join("");

  $("pred-warn-hint").textContent = `· looks ${horizonText(p.lead_min)} ahead`;
  $("pred-warnings").innerHTML = open.length
    ? open.map(a => `<div class="list-row"><div class="ic-circle">${icon("alert")}</div>
        <div class="label">${esc(a.message)}<div class="small muted">since ${esc(localTime(a.opened_at))}</div></div></div>`).join("")
    : `<div class="list-row"><div class="ic-circle">${icon("check")}</div>
        <div class="label">No early warnings – nothing is expected to cross a limit within ${esc(horizonText(p.lead_min))}.</div></div>`;

  const pc = v => (v == null ? `<td class="num muted" title="not enough history for this horizon">–</td>`
    : `<td class="num" style="${v >= 0.5 ? "font-weight:700;color:var(--critical)" : v >= 0.2 ? "font-weight:600;color:#a06b00" : ""}">${fmt(v * 100)} %</td>`);
  $("pred-risk").innerHTML = `<tr><th>Hazard</th><th>Risk</th>${p.horizons_min.map(h => `<th class="num">in ${esc(horizonText(h))}</th>`).join("")}<th>Why</th></tr>` +
    p.hazards.map(h => `<tr><td>${esc(h.label)}${h.limit != null ? `<div class="small muted">limit ${fmt(h.limit, h.sensor === "ph" ? 1 : 0)} ${esc(h.unit)}</div>` : ""}</td>
      <td><span class="pill ${RISK_CLASS[h.risk]}"><span class="dot"></span>${esc(RISK_TEXT[h.risk])}</span></td>
      ${p.horizons_min.map(m => (h.sensor ? pc(h.probs[String(m)]) : `<td class="num muted">–</td>`)).join("")}
      <td class="small">${esc(h.reason)}</td></tr>`).join("");

  if (!hasChart) return;
  const th = thresholdOpts(snap);
  const lines = key => (th[key] || {});
  for (const x of SENSORS) {
    if (!predCharts[x.key]) predCharts[x.key] = predChart($(`p-${x.key}`));
    const c = predCharts[x.key], f = p.forecasts[x.key];
    const [obs, lo, hi, proj] = c.data.datasets;
    if (!f) { for (const d of c.data.datasets) d.data = []; c.options.plugins.bands = lines(x.key); c.update(); continue; }
    obs.data = f.observed;
    proj.data = f.projection.map(q => ({ x: q.x, y: q.y }));
    lo.data = f.projection.map(q => ({ x: q.x, y: q.low }));
    hi.data = f.projection.map(q => ({ x: q.x, y: q.high }));
    c.options.plugins.bands = lines(x.key);
    Object.assign(c.options.scales.y, yRange(x.key, f.observed.map(q => q.y).concat(f.projection.map(q => q.y)), snap));
    c.update();
  }
  $("p-tds-note").textContent = `· dashed = ${snap.selected_crop} limit`;
}

// ---------- tabs ----------

const TABS = { live: "", history: "#historical", predictive: "#predictive" };
function showTab(name) {
  if (!(name in TABS)) name = "live";
  document.querySelectorAll(".tab").forEach(b => {
    const on = b.dataset.tab === name;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", on);
  });
  $("tab-live").hidden = name !== "live";
  $("tab-history").hidden = name !== "history";
  $("tab-predictive").hidden = name !== "predictive";
  history.replaceState(null, "", TABS[name] || location.pathname);
  if (name === "history") refreshHistorical();
  else if (name === "predictive") refreshPredictions();
  else Object.values(charts).forEach(c => c.resize());
}
document.querySelectorAll(".tab").forEach(b => { b.onclick = () => showTab(b.dataset.tab); });

// ---------- main ----------

startPolling((s, err) => {
  const first = !snap && s;
  snap = s;
  renderChrome(s, err);
  if (!s) return;
  $("wa-mode").textContent = s.services.whatsapp === "live" ? "· live" : "· dry-run";
  renderStatus(s); renderSensors(s); renderVerdict(s); renderBlend(s); renderForecast(s); renderHealth(s); renderML(s);
  if (first) {
    refreshHistory(); refreshTables();
    const fromHash = Object.keys(TABS).find(k => TABS[k] && TABS[k] === location.hash);
    if (fromHash) showTab(fromHash);
  }
});
setInterval(refreshHistory, 10000);
setInterval(refreshTables, 10000);
setInterval(() => { if (!$("tab-history").hidden) refreshHistorical(); }, 30000);
setInterval(() => { if (!$("tab-predictive").hidden) refreshPredictions(); }, 10000);
if (!hasChart) console.warn("Chart.js not loaded (offline?) – charts hidden");
