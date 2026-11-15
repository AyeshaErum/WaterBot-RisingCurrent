// Farm view: one verdict for the farmer's own crop. No crop recommendations.

const AR = {
  "Farm view": "عرض المزرعة", "Technical view": "العرض الفني", "RO analysis": "تحليل التحلية", "Alerts": "التنبيهات",
  "Your crop": "محصولك", "Send plan to WhatsApp": "إرسال الخطة عبر واتساب", "RO plan today": "خطة التحلية اليوم",
  "What to do today": "ماذا تفعل اليوم", "Savings today": "التوفير اليوم", "Water tank": "خزان الماء",
  "Water conditions": "حالة المياه", "min / max over the last 24 h": "الأدنى / الأعلى خلال آخر 24 ساعة",
  "Based on assumptions (RO recovery, energy use, daily volume) – see Technical view":
    "بناءً على افتراضات (استرداد التحلية، استهلاك الطاقة، الحجم اليومي) – انظر العرض الفني",
  "Well water check": "فحص مياه البئر", "Water check for": "فحص المياه لمحصول",
  "Salt level vs your crop's limit": "مستوى الملوحة مقارنة بحد محصولك",
  "sensor offline": "الحساس غير متصل", "updated": "آخر تحديث", "Acknowledge": "تأكيد الاستلام",
  "limit": "الحد", "Getting saltier": "تزداد ملوحة", "Stable": "مستقر", "Improving": "تتحسن",
  "Not enough data yet": "لا توجد بيانات كافية بعد", "No RO needed today": "لا حاجة لمياه التحلية اليوم",
  "kWh energy saved": "كيلوواط ساعة موفرة", "m³ brine avoided": "م³ محلول ملحي أقل", "m³ less pumping": "م³ ضخ أقل",
  "Provisional – not trusted:": "نتيجة مبدئية – غير موثوق:", "sensor not trusted": "الحساس غير موثوق",
  "Cannot reach the monitor backend": "لا يمكن الوصول إلى جهاز المراقبة", "Well monitor offline": "جهاز المراقبة غير متصل",
  "last seen": "آخر ظهور", "more": "أخرى", "suspect": "مشكوك فيه", "Fix the water first": "عالج المياه أولاً",
  "online": "متصل", "offline": "غير متصل", "Monitor": "جهاز المراقبة", "Open alerts": "تنبيهات مفتوحة",
  "Readings (24 h)": "قراءات (24 ساعة)", "Salt trend": "اتجاه الملوحة", "limit in": "الحد خلال", "min": "دقيقة", "h": "ساعة", "days": "يوم", "none": "لا يوجد",
  "Mix ratio": "نسبة الخلط", "Run RO": "تشغيل التحلية", "Clean RO water": "مياه محلاة", "Target salt level": "الملوحة المستهدفة",
  "Mode": "الوضع", "Blend": "خلط", "No RO": "بدون تحلية", "Treat first": "عالج أولاً", "Unknown": "غير معروف",
  "RO water": "مياه التحلية", "well water": "مياه البئر", "well": "بئر", "AI explanation": "شرح بالذكاء الاصطناعي",
  "Explanation (offline template)": "شرح (قالب دون اتصال)", "min": "الأدنى", "max": "الأعلى",
  "ok": "سليم", "Sending…": "جارٍ الإرسال…", "Sent ✓": "تم الإرسال ✓", "Dry-run: logged, not sent": "تجربة: سُجلت ولم تُرسل",
  "SCENARIO – test data, not live": "سيناريو – بيانات اختبار وليست حية", "REPLAY of recorded session": "إعادة تشغيل جلسة مسجلة",
  "reaches the limit in about": "تصل إلى الحد خلال حوالي", "minutes": "دقيقة",
  "Salt level history": "سجل مستوى الملوحة", "Today": "اليوم", "Last 7 days": "آخر 7 أيام", "Salt level": "مستوى الملوحة",
  "readings": "قراءة", "No readings in this range yet.": "لا توجد قراءات في هذه الفترة بعد.",
  "Unusual readings detected – check the sensors and the water source.": "تم رصد قراءات غير معتادة – افحص الحساسات ومصدر المياه.",
  "Some readings look unusual:": "بعض القراءات تبدو غير معتادة:",
  "Outlook": "التوقعات", "pH balance": "توازن الحموضة", "Water clarity": "صفاء المياه",
  "Already outside the safe range": "خارج النطاق الآمن حالياً",
  "may go outside the safe range in about": "قد تخرج عن النطاق الآمن خلال حوالي",
  "Risk is rising": "الخطر في ازدياد", "No problem expected in the next": "لا يُتوقع حدوث مشكلة خلال",
  "Watch": "راقب", "Soon": "قريباً", "Now": "الآن", "Sensor not trusted": "الحساس غير موثوق",
  "Based on the recent trend – a forecast, not a guarantee": "بناءً على الاتجاه الأخير – توقع وليس ضماناً",
};
let lang = "en";
try { lang = localStorage.getItem("lang") || "en"; } catch (e) { /* storage blocked: default EN */ }
const t = s => (lang === "ar" && AR[s]) || s;
const $ = id => document.getElementById(id);
const cropName = c => lang === "ar" && c.name_ar ? c.name_ar : c.crop.replace("_", " ").replace(/^./, m => m.toUpperCase());
const sensorName = x => lang === "ar" ? x.ar : x.name;
let snap = null, lastError = null;

function applyLang() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  document.querySelectorAll("[data-i18n]").forEach(el => { el.textContent = t(el.dataset.i18n); });
  $("lang").querySelector("span").textContent = lang === "ar" ? "English" : "العربية";
}
$("lang").onclick = () => {
  lang = lang === "ar" ? "en" : "ar";
  try { localStorage.setItem("lang", lang); } catch (e) { /* ignore */ }
  applyLang();
  if (snap) render(snap, lastError);
};

// ---------- pieces ----------

function renderHead(s) {
  const crop = s.crops.find(c => c.crop === s.selected_crop);
  $("greeting").textContent = `${t("Water check for")} ${cropName(crop)}`;
  $("subline").textContent = `${s.well_name} · ${new Date().toLocaleDateString(lang === "ar" ? "ar" : "en-GB", { weekday: "long", day: "numeric", month: "long" })}`;
  const sel = $("crop-select");
  if (document.activeElement !== sel) {
    sel.innerHTML = s.crops.map(c => `<option value="${esc(c.crop)}" ${c.crop === s.selected_crop ? "selected" : ""}>${esc(cropName(c))}</option>`).join("");
  }
}
$("crop-select").onchange = e => api("/api/v1/settings", { method: "POST", body: { selected_crop: e.target.value } }).catch(() => {});

function renderVerdict(s) {
  const v = s.verdict;
  $("verdict").className = `card verdict st-${v.status}`;
  $("v-icon").textContent = STATUS_ICON[v.status];
  $("v-headline").textContent = lang === "ar" ? v.headline_ar : v.headline_en;
  $("v-headline-2").textContent = lang === "ar" ? v.headline_en : v.headline_ar;
  $("v-headline-2").dir = lang === "ar" ? "ltr" : "rtl";
  $("v-reason").textContent = v.reasons[0] || "";
  const names = v.excluded_sensors.map(k => sensorName(SENSORS.find(x => x.key === k)));
  $("v-provisional").textContent = v.provisional ? `${t("Provisional – not trusted:")} ${names.join(", ")}` : "";

  // long segmented salt meter: zones coloured by the crop limit, filled up to the current value
  const limit = s.crops.find(c => c.crop === s.selected_crop).limit_mgL;
  const trusted = !v.excluded_sensors.includes("tds_mgL");
  const tds = s.smoothed.tds_mgL, max = Math.max(limit * 1.6, (tds || 0) * 1.05), n = 40;
  const zone = p => (p * max > limit ? "var(--critical)" : p * max > 0.9 * limit ? "var(--warning)" : "var(--good)");
  let segs = "";
  for (let i = 0; i < n; i++) {
    const p = (i + 0.5) / n;
    segs += `<span style="background:${zone(p)};opacity:${trusted && p * max <= tds ? 1 : 0.22}"></span>`;
  }
  const side = lang === "ar" ? "right" : "left";
  $("salt-meter").innerHTML = segs + (trusted && tds != null ? `<div class="marker" style="${side}:${Math.min(100, (tds / max) * 100)}%"></div>` : "");
  $("salt-value").textContent = trusted ? fmt(tds) : "—";
  $("salt-title").textContent = trusted ? t("Salt level vs your crop's limit") : t("sensor not trusted");
  $("salt-limit").textContent = `${t("limit")} ${fmt(limit)}`;
  $("salt-max").textContent = fmt(max);
}

function renderPlan(s) {
  const b = s.blend;
  const mode = { blend: ["Blend", "st-warning"], no_ro: ["No RO", "st-good"], treat_first: ["Treat first", "st-critical"], unknown: ["Unknown", "st-unknown"] }[b.mode];
  const rows = [];
  if (b.mode === "blend") {
    rows.push(["sliders", "Mix ratio", `${fmt(b.ro_pct)}% RO / ${fmt(b.well_pct)}% ${t("well")}`],
              ["clock", "Run RO", `${fmt(b.ro_hours, 1)} h`],
              ["droplet", "Clean RO water", `${fmt(b.ro_water_m3, 1)} m³`],
              ["target", "Target salt level", `${fmt(b.inputs.Ct)} mg/L`]);
  } else if (b.mode === "no_ro") {
    rows.push(["check", "Run RO", "0 h"]);
  }
  $("ro-plan").innerHTML = rows.map(([ic, label, val]) =>
    `<div class="list-row"><div class="ic-circle">${icon(ic)}</div><div class="label">${esc(t(label))}</div><div class="value">${esc(val)}</div></div>`).join("") +
    `<div class="list-row"><div class="ic-circle">${icon("filter")}</div><div class="label">${esc(t("Mode"))}</div>
      <div class="value"><span class="pill ${mode[1]}"><span class="dot"></span>${esc(t(mode[0]))}</span></div></div>`;
}

function renderKpis(s) {
  const open = s.alerts_open || [];
  const f = s.forecast;
  const arrow = !f ? "" : { rising: "↑ ", falling: "↓ ", stable: "→ " }[f.trend];
  const eta = m => m < 60 ? `${fmt(m)} ${t("min")}` : m < 2880 ? `${fmt(m / 60, 1)} ${t("h")}` : `${fmt(m / 1440)} ${t("days")}`;
  const trend = !f ? t("Not enough data yet") : arrow + t({ rising: "Getting saltier", falling: "Improving", stable: "Stable" }[f.trend]);
  const sub = f && f.minutes_to_limit != null ? `${t("limit in")} ~${eta(f.minutes_to_limit)}` : "";
  const cells = [
    ["wifi", "Monitor", s.device.online ? `${t("online")} · ${agoText(s.device.last_seen_s)}` : t("offline")],
    ["bell", "Open alerts", open.length ? `${open.length}` : t("none")],
    ["activity", "Readings (24 h)", fmt(s.stats_24h ? s.stats_24h.count : null)],
    ["trend", "Salt trend", trend, sub],
  ];
  $("kpis").innerHTML = cells.map(([ic, label, val, sub]) =>
    `<div class="kpi"><div class="ic-circle">${icon(ic)}</div><div style="min-width:0"><div class="label">${esc(t(label))}</div>
      <div class="value" title="${esc(val)}">${esc(val)}</div>${sub ? `<div class="label">${esc(sub)}</div>` : ""}</div></div>`).join("");
}

const TODO_ICONS = [
  [/^Set blend/, "sliders"], [/^Run RO/, "clock"], [/^Target/, "target"], [/^Irrigate/, "leaf"], [/^No RO/, "check"],
  [/^Do not irrigate/, "ban"], [/^Correct pH/, "flask"], [/^(Check|Do not rely)/, "search"], [/^pH/, "alert"], [/^Turbidity/, "waves"],
];
function renderTodo(s) {
  const items = (s.actions || []).filter(a => !a.startsWith("Saves"));  // savings have their own card
  $("todo").innerHTML = items.slice(0, 4).map(a => {
    const ic = (TODO_ICONS.find(([re]) => re.test(a)) || [, "check"])[1];
    return `<li><div class="ic-circle">${icon(ic)}</div><span>${esc(a)}</span></li>`;
  }).join("");
}

function renderSavings(s) {
  const b = s.blend;
  if (b.mode !== "blend") {
    const msg = b.mode === "no_ro" ? ["check", "No RO needed today"] : b.mode === "treat_first" ? ["ban", "Fix the water first"] : ["search", "—"];
    $("savings").innerHTML = `<div class="list-row"><div class="ic-circle">${icon(msg[0])}</div><div class="label">${esc(t(msg[1]))}</div></div>`;
    return;
  }
  const sv = b.savings;
  $("savings").innerHTML = [
    ["zap", sv.energy_kwh, "kWh energy saved"], ["recycle", sv.brine_m3, "m³ brine avoided"], ["activity", sv.pumped_m3, "m³ less pumping"],
  ].map(([ic, x, label]) => `<div class="list-row"><div class="ic-circle">${icon(ic)}</div>
      <div class="label">${esc(t(label))}</div><div class="value">${fmt(x.abs, 1)} <span class="small muted">−${fmt(x.pct)}%</span></div></div>`).join("");
}

function renderTank(s) {
  const h = s.health.water_level_cm, level = s.readings.water_level_cm;
  if (h.trust === "offline" || level === null) {
    $("tank-water").style.height = "0";
    $("tank-label").textContent = t("sensor offline");
    return;
  }
  $("tank-water").style.height = `${Math.max(0, Math.min(100, (level / s.thresholds.tank_depth_cm) * 100))}%`;
  $("tank-label").textContent = `${fmt(level, 1)} cm` + (h.trust === "suspect" ? ` (${t("suspect")})` : "");
}

function renderConditions(s) {
  const st = s.stats_24h || {};
  $("conditions").innerHTML = SENSORS.map(x => {
    const h = s.health[x.key], v = s.smoothed[x.key], mm = st[x.key] || {};
    const off = h.trust === "offline";
    const pill = h.trust === "ok" ? "" : `<span class="pill ${TRUST_CLASS[h.trust]}"><span class="dot"></span>${esc(t(h.trust === "offline" ? "sensor offline" : "suspect"))}</span>`;
    return `<div class="cond">
      <div class="name"><span style="display:flex;gap:8px;align-items:center">${icon(x.icon)} ${esc(sensorName(x))}</span>${pill}</div>
      <div class="line">
        <div class="val">${off ? "—" : fmt(v, x.dec)}<span class="u">${esc(x.unit)}</span></div>
        ${meter(off ? 0 : meterFraction(s, x.key, v), sensorTone(s, x.key))}
      </div>
      <div class="mm"><b>${esc(t("min"))}</b>${fmt(mm.min, x.dec)} &nbsp; <b>${esc(t("max"))}</b>${fmt(mm.max, x.dec)}</div>
    </div>`;
  }).join("");
}

// Outlook: one line per thing the farmer cares about, from the forecast (details live in Technical > Predictive).
const OUTLOOK = [
  { keys: ["tds_high"], label: "Salt level", ic: "droplet" },
  { keys: ["ph_low", "ph_high"], label: "pH balance", ic: "flask" },
  { keys: ["turbidity_high"], label: "Water clarity", ic: "waves" },
  { keys: ["tank_low"], label: "Water tank", ic: "tank" },
];
const RISK_ORDER = ["active", "high", "medium", "low", "unknown"];
const RISK_PILL = { active: ["Now", "st-critical"], high: ["Soon", "st-critical"], medium: ["Watch", "st-warning"],
                    low: ["ok", "st-good"], unknown: ["Not enough data yet", "st-unknown"] };
const spanText = m => (m < 60 ? `${fmt(m)} ${t("minutes")}` : m < 2880 ? `${fmt(m / 60, m % 60 ? 1 : 0)} ${t("h")}` : `${fmt(m / 1440)} ${t("days")}`);

function renderOutlook(s) {
  const p = s.predictions;
  $("outlook-card").hidden = !p;
  if (!p) return;
  $("outlook").innerHTML = OUTLOOK.map(o => {
    const hs = p.hazards.filter(h => o.keys.includes(h.key));
    const worst = hs.reduce((a, b) => (RISK_ORDER.indexOf(b.risk) < RISK_ORDER.indexOf(a.risk) ? b : a));
    const etas = hs.map(h => h.eta_min).filter(m => m != null);
    const text = worst.risk === "active" ? t("Already outside the safe range")
      : worst.risk === "unknown" ? t(hs.some(h => h.reason.startsWith("Sensor")) ? "Sensor not trusted" : "Not enough data yet")
      : etas.length ? `${t("may go outside the safe range in about")} ${spanText(Math.min(...etas))}`
      : worst.risk === "low" ? `${t("No problem expected in the next")} ${spanText(p.max_horizon_min)}`
      : t("Risk is rising");
    const [label, cls] = RISK_PILL[worst.risk];
    return `<div class="list-row"><div class="ic-circle">${icon(o.ic)}</div>
      <div class="label">${esc(t(o.label))}<div class="small muted">${esc(text)}</div></div>
      <div class="value"><span class="pill ${cls}"><span class="dot"></span>${esc(t(label))}</span></div></div>`;
  }).join("");
}

// Plain-language notice when the anomaly detector has confirmed unusual readings (details live in the Technical view).
function renderAnomaly(s) {
  const on = !!s.health.anomaly;
  $("anomaly-note").hidden = !on;
  if (!on) return;
  const names = (s.health.anomaly_drivers || []).map(k => sensorName(SENSORS.find(x => x.key === k) || { name: k, ar: k }));
  $("anomaly-text").textContent = names.length ? `${t("Some readings look unusual:")} ${names.join("، ")}` :
    t("Unusual readings detected – check the sensors and the water source.");
}

// Salt history: Today / Last 7 days, with the crop limit as a dashed line.
let saltHours = 24, saltSeries = null, saltChart = null, saltDrawn = "";
const saltCss = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

async function loadSalt() {
  try { saltSeries = await api(`/api/v1/history/series?hours=${saltHours}&points=120`); } catch (e) { return; }
  saltDrawn = "";
  if (snap) renderSalt(snap);
}

function renderSalt(s) {
  if (!saltSeries || typeof Chart === "undefined") return;
  const crop = s.crops.find(c => c.crop === s.selected_crop), limit = crop.limit_mgL;
  const key = `${limit}|${lang}|${saltSeries.points.length}|${saltSeries.points.length ? saltSeries.points[saltSeries.points.length - 1].ts : ""}`;
  if (key === saltDrawn) return;  // nothing changed since last draw
  saltDrawn = key;
  const pts = saltSeries.points, loc = lang === "ar" ? "ar" : "en-GB";
  $("salt-hist-note").textContent = pts.length ? `${fmt(saltSeries.summary.count)} ${t("readings")}` : t("No readings in this range yet.");
  const label = ts => new Date(ts).toLocaleString(loc, saltHours > 24 ? { weekday: "short", hour: "2-digit", minute: "2-digit" }
                                                                   : { hour: "2-digit", minute: "2-digit" });
  if (!saltChart) {
    saltChart = new Chart($("salt-history"), {
      type: "line",
      data: { labels: [], datasets: [
        { data: [], borderColor: saltCss("--series"), borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.2 },
        { data: [], borderColor: saltCss("--critical"), borderWidth: 1.5, borderDash: [6, 4], pointRadius: 0 },
      ] },
      options: { animation: false, responsive: true, maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { display: false } },
        scales: { x: { ticks: { color: saltCss("--muted"), maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
                  y: { ticks: { color: saltCss("--muted") }, grid: { color: saltCss("--grid") }, suggestedMin: 0, suggestedMax: limit * 1.1 } } },
    });
  }
  const ds = saltChart.data.datasets;
  saltChart.data.labels = pts.map(p => label(p.ts));
  ds[0].data = pts.map(p => p.tds_mgL); ds[0].label = t("Salt level");
  ds[1].data = pts.map(() => limit); ds[1].label = `${t("limit")} ${fmt(limit)}`;
  saltChart.options.scales.y.suggestedMax = limit * 1.1;
  saltChart.update();
}

$("salt-range").onclick = e => {
  const b = e.target.closest("[data-hours]");
  if (!b) return;
  saltHours = Number(b.dataset.hours);
  $("salt-range").querySelectorAll(".btn-seg").forEach(x => x.classList.toggle("active", x === b));
  loadSalt();
};

$("send-plan").onclick = async () => {
  const b = $("send-plan");
  b.disabled = true;
  $("send-toast").textContent = t("Sending…");
  try {
    const r = await api("/api/v1/actions/send_plan", { method: "POST" });
    $("send-toast").textContent = r.status === "sent" ? t("Sent ✓") : r.status === "dry_run" ? t("Dry-run: logged, not sent") : `✕ ${r.error}`;
  } catch (e) { $("send-toast").textContent = `✕ ${e.message}`; }
  b.disabled = false;
};

// ---------- main ----------

function render(s, err) {
  renderChrome(s, err, t);
  if (!s) return;
  renderHead(s); renderVerdict(s); renderPlan(s); renderInsight($("insight"), s); renderKpis(s);
  renderTodo(s); renderSavings(s); renderTank(s); renderConditions(s); renderAnomaly(s); renderOutlook(s); renderSalt(s);
}

applyLang();
loadSalt();
setInterval(loadSalt, 60000);
startPolling((s, err) => { snap = s; lastError = err; render(s, err); }, t);
