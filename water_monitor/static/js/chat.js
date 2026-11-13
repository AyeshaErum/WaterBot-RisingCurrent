// "Ask Rising Currents" chat bubble (bottom-right) + the AI-analysis strip helper.
// Questions go to /api/v1/ask: the LLM sees the live snapshot (or keyword answers when offline).

const CHAT_AR = {
  "Ask Rising Currents": "اسأل رايزنغ كرنتس", "Ask about the water…": "اسأل عن المياه…", "Send": "إرسال",
  "Is the water safe?": "هل الماء آمن؟", "What should I do today?": "ماذا أفعل اليوم؟", "Why is there an alert?": "لماذا يوجد تنبيه؟",
  "Send to WhatsApp": "أرسل عبر واتساب", "Sent to WhatsApp ✓": "أُرسلت عبر واتساب ✓", "Dry-run: logged, not sent": "تجربة: سُجلت ولم تُرسل",
  "AI answer from live data": "إجابة الذكاء الاصطناعي من البيانات الحية", "Offline answer (AI unavailable)": "إجابة دون اتصال (الذكاء الاصطناعي غير متاح)",
  "Thinking…": "جارٍ التفكير…", "Hi! Ask me anything about this well's water. I only use the live sensor data.":
    "مرحباً! اسألني أي شيء عن مياه هذا البئر. أستخدم بيانات الحساسات الحية فقط.",
  "AI analysis of the alert": "تحليل الذكاء الاصطناعي للتنبيه", "AI analysis (you asked)": "تحليل الذكاء الاصطناعي (بطلبك)",
  "Analysing with AI…": "جارٍ التحليل بالذكاء الاصطناعي…", "Summary (offline, no AI)": "ملخص (دون ذكاء اصطناعي)",
  "Explain with AI": "اشرح بالذكاء الاصطناعي", "AI unavailable – showing offline analysis": "الذكاء الاصطناعي غير متاح – تحليل دون اتصال",
};
const ct = s => (document.documentElement.lang === "ar" && CHAT_AR[s]) || s;

async function sendToWhatsApp(text, btn) {
  btn.disabled = true;
  try {
    const r = await api("/api/v1/actions/send_text", { method: "POST", body: { text } });
    btn.textContent = r.status === "sent" ? ct("Sent to WhatsApp ✓") : r.status === "dry_run" ? ct("Dry-run: logged, not sent") : `✕ ${r.error}`;
    if (r.status === "error") btn.title = r.error;
  } catch (e) { btn.textContent = `✕ ${e.message}`; }
}

// ---- AI analysis strip (both views). LLM runs only on alerts or when asked. ----
let lastInsightKey = "";
function renderInsight(el, s) {
  const a = s.analysis || { status: "none" };
  const open = (s.alerts_open || []).length;
  const showAnalysis = a.status === "pending" || (a.status === "ready" && (open || a.trigger === "asked"));
  let text, by, buttons;
  if (a.status === "pending") {
    text = ct("Analysing with AI…"); by = ""; buttons = "";
  } else if (showAnalysis) {
    // the LLM text is a snapshot of when it ran (show the time); the offline fallback is just the live template
    const llmText = a.generated_by === "llm";
    text = llmText ? a.dashboard_explanation : s.narrative.dashboard_explanation;
    by = llmText ? `${a.trigger === "alert" ? ct("AI analysis of the alert") : ct("AI analysis (you asked)")} · ${new Date(a.ready_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
      : ct("AI unavailable – showing offline analysis");
    buttons = `<button class="btn small-btn" data-wa>${icon("send")}${esc(ct("Send to WhatsApp"))}</button>`;
  } else {
    text = s.narrative.dashboard_explanation; by = ct("Summary (offline, no AI)");
    buttons = `<button class="btn small-btn" data-explain>${icon("sparkles")}${esc(ct("Explain with AI"))}</button>`;
  }
  const key = [a.status, a.ready_at, text, document.documentElement.lang].join("|");
  if (key === lastInsightKey) return;  // don't reset button state every poll
  lastInsightKey = key;
  el.innerHTML = `${icon("sparkles")}<div style="flex:1;min-width:0"><div>${esc(text)}</div>
    <div class="insight-foot"><span class="by">${esc(by)}</span><span>${buttons}</span></div></div>`;
  const wa = el.querySelector("[data-wa]");
  const src = a.generated_by === "llm" ? a : s.narrative;  // same text the strip shows
  if (wa) wa.onclick = () => sendToWhatsApp([src.dashboard_explanation, src.whatsapp_actions].filter(Boolean).join("\n\n"), wa);
  const ex = el.querySelector("[data-explain]");
  if (ex) ex.onclick = async () => { ex.disabled = true; await api("/api/v1/analysis", { method: "POST" }).catch(() => {}); };
}

// ---- chat bubble ----
(function chat() {
  const root = document.createElement("div");
  root.innerHTML = `
    <button class="chat-fab" id="chat-fab" type="button" aria-label="Ask Rising Currents">${icon("sparkles")}</button>
    <section class="chat-panel" id="chat-panel" hidden aria-label="Ask Rising Currents">
      <header><b>${esc(ct("Ask Rising Currents"))}</b><button class="chat-x" id="chat-x" type="button" aria-label="Close">✕</button></header>
      <div class="chat-msgs" id="chat-msgs" aria-live="polite"></div>
      <div class="chat-chips" id="chat-chips"></div>
      <form id="chat-form" class="chat-form"><input id="chat-input" autocomplete="off" maxlength="500" placeholder="${esc(ct("Ask about the water…"))}">
        <button class="btn primary" type="submit">${icon("send")}</button></form>
    </section>`;
  document.body.appendChild(root);
  const $c = id => document.getElementById(id);
  const msgs = $c("chat-msgs");

  function add(role, text, meta) {
    const div = document.createElement("div");
    div.className = `msg ${role}`;
    div.innerHTML = `<div class="bubble">${esc(text)}</div>` + (meta ? `<div class="meta">${meta}</div>` : "");
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;
    return div;
  }
  add("bot", ct("Hi! Ask me anything about this well's water. I only use the live sensor data."));
  $c("chat-chips").innerHTML = ["Is the water safe?", "What should I do today?", "Why is there an alert?"]
    .map(q => `<button type="button" class="chip">${esc(ct(q))}</button>`).join("");
  $c("chat-chips").querySelectorAll(".chip").forEach(b => { b.onclick = () => askQ(b.textContent); });

  async function askQ(q) {
    q = q.trim();
    if (!q) return;
    add("user", q);
    const wait = add("bot", ct("Thinking…"));
    try {
      const r = await api("/api/v1/ask", { method: "POST", body: { question: q } });
      wait.remove();
      const label = r.generated_by === "llm" ? ct("AI answer from live data") : ct("Offline answer (AI unavailable)");
      const m = add("bot", r.answer, `<span>${esc(label)}</span><button type="button" class="link-btn">${esc(ct("Send to WhatsApp"))}</button>`);
      const btn = m.querySelector(".link-btn");
      btn.onclick = () => sendToWhatsApp(`Q: ${q}\nA: ${r.answer}`, btn);
    } catch (e) {
      wait.querySelector(".bubble").textContent = `✕ ${e.message}`;
    }
  }
  $c("chat-form").onsubmit = e => { e.preventDefault(); const v = $c("chat-input").value; $c("chat-input").value = ""; askQ(v); };
  $c("chat-fab").onclick = () => { $c("chat-panel").hidden = !$c("chat-panel").hidden; if (!$c("chat-panel").hidden) $c("chat-input").focus(); };
  $c("chat-x").onclick = () => { $c("chat-panel").hidden = true; };
  if (location.hash === "#chat") $c("chat-panel").hidden = false;  // link straight to the chat
})();
