// Farm view: one verdict for the farmer's own crop. No crop recommendations.

const AR = {
  "Well water check": "فحص مياه البئر", "Technical view": "العرض الفني", "Your crop": "محصولك",
  "What to do today": "ماذا تفعل اليوم", "Salt level (TDS)": "مستوى الملوحة", "Trend": "الاتجاه",
  "Water level": "مستوى الماء", "Savings today": "التوفير اليوم",
  "Based on assumptions (RO recovery, energy use, daily volume) – see Technical view":
    "بناءً على افتراضات (استرداد التحلية، استهلاك الطاقة، الحجم اليومي) – انظر العرض الفني",
  "sensor offline": "الحساس غير متصل", "updated": "آخر تحديث", "Acknowledge": "تأكيد الاستلام",
  "limit": "الحد", "Getting saltier": "تزداد ملوحة", "Stable": "مستقر", "Improving": "تتحسن",
  "Not enough data yet": "لا توجد بيانات كافية بعد", "reaches the limit in about": "تصل إلى الحد خلال حوالي",
  "min": "دقيقة", "No RO needed today": "لا حاجة لمياه التحلية اليوم", "kWh saved": "كيلوواط ساعة موفرة",
  "m³ brine avoided": "م³ محلول ملحي أقل", "m³ less pumping": "م³ ضخ أقل",
  "Provisional – not trusted:": "نتيجة مبدئية – غير موثوق:", "sensor not trusted": "الحساس غير موثوق",
  "Cannot reach the monitor backend": "لا يمكن الوصول إلى جهاز المراقبة", "Well monitor offline": "جهاز المراقبة غير متصل",
  "last seen": "آخر ظهور", "more": "أخرى", "suspect": "مشكوك فيه", "Fix the water first": "عالج المياه أولاً",
  "SCENARIO – test data, not live": "سيناريو – بيانات اختبار وليست حية", "REPLAY of recorded session": "إعادة تشغيل جلسة مسجلة",
};
let lang = "en";
try { lang = localStorage.getItem("lang") || "en"; } catch (e) { /* storage blocked: default EN */ }
const t = s => (lang === "ar" && AR[s]) || s;

function applyLang() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  document.querySelectorAll("[data-i18n]").forEach(el => { el.textContent = t(el.dataset.i18n); });
  document.getElementById("lang").textContent = lang === "ar" ? "English" : "العربية";
}
document.getElementById("lang").onclick = () => {
  lang = lang === "ar" ? "en" : "ar";
  try { localStorage.setItem("lang", lang); } catch (e) { /* ignore */ }
  applyLang();
  if (snap) render(snap, lastError);
};

const $ = id => document.getElementById(id);
const cropName = c => lang === "ar" && c.name_ar ? c.name_ar : c.crop.replace("_", " ").replace(/^./, m => m.toUpperCase());
let snap = null, lastError = null;

// ---------- pieces ----------

function renderVerdict(s) {
  const v = s.verdict;
  $("verdict").className = `verdict st-${v.status}`;
  $("v-icon").textContent = STATUS_ICON[v.status];
  $("v-headline").textContent = lang === "ar" ? v.headline_ar : v.headline_en;
  $("v-headline-2").textContent = lang === "ar" ? v.headline_en : v.headline_ar;
  $("v-headline-2").dir = lang === "ar" ? "ltr" : "rtl";
  $("v-reason").textContent = v.reasons[0] || "";
  const names = v.excluded_sensors.map(k => SENSORS.find(x => x.key === k).name);
  $("v-provisional").textContent = v.provisional ? `${t("Provisional – not trusted:")} ${names.join(", ")}` : "";
}

function renderAlert(s) {
  const open = s.alerts_open || [];
  if (!open.length) { $("alert").innerHTML = ""; return; }
  const unacked = open.filter(a => !a.acknowledged_at);
  const a = unacked[0] || open[0];
  const more = open.length > 1 ? ` (+${open.length - 1} ${t("more")})` : "";
  $("alert").innerHTML = `<div class="banner alert ${a.severity === "warning" ? "warning" : ""} ${a.acknowledged_at ? "acked" : ""}">
      <span>${a.severity === "critical" ? "🚨" : "⚠️"} ${esc(a.message)}${esc(more)}</span>
      ${a.acknowledged_at ? "" : `<button type="button" data-ack="${a.id}">${esc(t("Acknowledge"))}</button>`}
    </div>`;
  const btn = $("alert").querySelector("[data-ack]");
  if (btn) btn.onclick = async () => { btn.disabled = true; await ackAlert(btn.dataset.ack).catch(() => {}); };
}

function renderCrops(s) {
  $("crops").innerHTML = s.crops.map(c =>
    `<button type="button" data-crop="${esc(c.crop)}" aria-pressed="${c.crop === s.selected_crop}">${esc(cropName(c))}</button>`
  ).join("");
  $("crops").querySelectorAll("button").forEach(b => {
    b.onclick = async () => {
      $("crops").querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
      await api("/api/v1/settings", { method: "POST", body: { selected_crop: b.dataset.crop } }).catch(() => {});
    };
  });
}

const TODO_ICONS = [
  [/^Set blend/, "🔧"], [/^Run RO/, "⏱"], [/^Target/, "🎯"], [/^Irrigate/, "💧"], [/^No RO/, "✅"],
  [/^Do not irrigate/, "🚫"], [/^Correct pH/, "🧪"], [/^(Check|Do not rely)/, "🔍"], [/^pH/, "⚠️"], [/^Turbidity/, "🌫"],
];
function renderTodo(s) {
  const items = (s.actions || []).filter(a => !a.startsWith("Saves"));  // savings have their own tile
  $("todo").innerHTML = items.slice(0, 4).map(a => {
    const icon = (TODO_ICONS.find(([re]) => re.test(a)) || [, "•"])[1];
    return `<li><span class="ic" aria-hidden="true">${icon}</span><span>${esc(a)}</span></li>`;
  }).join("");
}

function polar(cx, cy, r, p) {  // p: 0 (left) .. 1 (right) along the top half-circle
  const a = Math.PI * (1 - p);
  return [cx + r * Math.cos(a), cy - r * Math.sin(a)];
}
function arc(cx, cy, r, p0, p1) {
  const [x0, y0] = polar(cx, cy, r, p0), [x1, y1] = polar(cx, cy, r, p1);
  return `M${x0.toFixed(1)},${y0.toFixed(1)} A${r},${r} 0 0 1 ${x1.toFixed(1)},${y1.toFixed(1)}`;
}
function renderGauge(s) {
  const crop = s.crops.find(c => c.crop === s.selected_crop);
  const limit = crop.limit_mgL;
  const trusted = !s.verdict.excluded_sensors.includes("tds_mgL");
  const tds = s.smoothed.tds_mgL;
  const max = Math.max(limit * 1.6, (tds || 0) * 1.05);
  const cx = 110, cy = 115, r = 88, gap = 0.006;
  const zones = [[0, 0.9 * limit, "var(--good)"], [0.9 * limit, limit, "var(--warning)"], [limit, max, "var(--critical)"]];
  let svg = zones.map(([a, b, col]) =>
    `<path d="${arc(cx, cy, r, a / max + (a ? gap : 0), b / max - (b < max ? gap : 0))}" stroke="${col}" stroke-width="18" fill="none"/>`
  ).join("");
  const [lx0, ly0] = polar(cx, cy, r - 14, limit / max), [lx1, ly1] = polar(cx, cy, r + 14, limit / max);
  const [tx, ty] = polar(cx, cy, r + 24, limit / max);
  svg += `<line x1="${lx0}" y1="${ly0}" x2="${lx1}" y2="${ly1}" stroke="var(--text)" stroke-width="2"/>`;
  svg += `<text x="${tx}" y="${Math.max(ty, 10)}" font-size="10" fill="var(--text-2)" text-anchor="middle">${esc(t("limit"))} ${fmt(limit)}</text>`;
  if (tds !== null && tds !== undefined && trusted) {
    const [nx, ny] = polar(cx, cy, r - 22, Math.min(tds, max) / max);
    svg += `<line x1="${cx}" y1="${cy}" x2="${nx}" y2="${ny}" stroke="var(--text)" stroke-width="4" stroke-linecap="round"/>`;
  }
  svg += `<circle cx="${cx}" cy="${cy}" r="7" fill="var(--text)"/>`;
  $("gauge").innerHTML = svg;
  $("g-value").textContent = trusted ? fmt(tds) : "—";
  $("g-note").textContent = trusted ? `${cropName(crop)} ${t("limit")}: ${fmt(limit)} mg/L` : t("sensor not trusted");
}

function renderTrend(s) {
  const f = s.forecast;
  if (!f) {
    $("t-arrow").textContent = "–";
    $("t-label").textContent = t("Not enough data yet");
    $("t-note").textContent = "";
    return;
  }
  const map = { rising: ["↑", "Getting saltier"], falling: ["↓", "Improving"], stable: ["→", "Stable"] };
  const [arrow, label] = map[f.trend] || ["–", "Stable"];
  $("t-arrow").textContent = arrow;
  $("t-label").textContent = t(label);
  $("t-note").textContent = f.minutes_to_limit != null ? `${t("reaches the limit in about")} ${fmt(f.minutes_to_limit)} ${t("min")}` : "";
}

function renderTank(s) {
  const h = s.health.water_level_cm, level = s.readings.water_level_cm;
  if (h.trust === "offline" || level === null) {
    $("tank-water").style.height = "0";
    $("tank-label").textContent = t("sensor offline");
    return;
  }
  const pct = Math.max(0, Math.min(100, (level / s.thresholds.tank_depth_cm) * 100));
  $("tank-water").style.height = `${pct}%`;
  $("tank-label").textContent = `${fmt(level, 1)} cm` + (h.trust === "suspect" ? ` (${t("suspect")})` : "");
}

function renderSavings(s) {
  const b = s.blend;
  if (!b || b.mode !== "blend") {
    const msg = b && b.mode === "no_ro" ? `✅ ${t("No RO needed today")}`
      : b && b.mode === "treat_first" ? `🚫 ${t("Fix the water first")}` : "—";
    $("savings").innerHTML = `<div class="saving"><div class="num" style="font-size:1.2rem">${esc(msg)}</div></div>`;
    return;
  }
  const sv = b.savings;
  $("savings").innerHTML = [
    ["⚡", fmt(sv.energy_kwh.abs, 1), "kWh saved", sv.energy_kwh.pct],
    ["💧", fmt(sv.brine_m3.abs, 1), "m³ brine avoided", sv.brine_m3.pct],
    ["🛢", fmt(sv.pumped_m3.abs, 1), "m³ less pumping", sv.pumped_m3.pct],
  ].map(([ic, n, label, pct]) =>
    `<div class="saving"><div class="num">${ic} ${n}</div><div>${esc(t(label))}</div><div class="small muted">−${fmt(pct)}%</div></div>`
  ).join("");
}

// ---------- main ----------

function render(s, err) {
  renderBanners($("banners"), s, err, t);
  if (!s) return;
  $("well").textContent = s.well_name || "";
  renderVerdict(s); renderAlert(s); renderCrops(s); renderTodo(s);
  renderGauge(s); renderTrend(s); renderTank(s); renderSavings(s);
}

applyLang();
startPolling((s, err) => { snap = s; lastError = err; render(s, err); },
  s => { $("updated").textContent = s ? `${t("updated")} ${agoText(secondsSince(s.ts))}` : "…"; });
