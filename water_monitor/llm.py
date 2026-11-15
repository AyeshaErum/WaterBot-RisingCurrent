"""Words for the snapshot numbers (CLAUDE.md 6.11). Rules decide, the LLM only explains.

- Templates: always on, offline; used for the dashboard summary and as fallback.
- LLM (LLM_PROVIDER=openrouter | gemini) is called ONLY:
    1. when an alert opens (one analysis per batch of new alerts) -> dashboard + NAO, or
    2. when the farmer asks: "Explain with AI" button, chat bubble, or NAO question (/api/v1/ask).
"""
import json
import os
import re
import threading
import time

import requests

from config import CONFIG

SENSOR_NAMES = {"tds_mgL": "salinity (TDS)", "ph": "pH", "turbidity_ntu": "turbidity",
                "water_level_cm": "water level", "temp_c": "temperature"}

def _crop(snap):
    return snap["selected_crop"].replace("_", " ")


def _limit(snap):
    return CONFIG["crops"][snap["selected_crop"]]["limit_mgL"]


def _not_trusted(snap):
    return [SENSOR_NAMES[s] for s in snap["verdict"]["excluded_sensors"]]


# ---------- templates (offline, always available) ----------

def action_lines(snap):
    v, b, crop = snap["verdict"], snap.get("blend") or {}, _crop(snap)
    if v["status"] == "BLEND" and b.get("mode") == "blend":
        s = b["savings"]
        return [f"Set blend: {b['ro_pct']:.0f}% RO water / {b['well_pct']:.0f}% well water",
                f"Run RO {b['ro_hours']:.1f} h today ({b['ro_water_m3']:.1f} m³ clean water)",
                f"Target irrigation TDS: {b['inputs']['Ct']:,.0f} mg/L – recheck after mixing",
                f"Saves {s['energy_kwh']['abs']:.1f} kWh and {s['brine_m3']['abs']:.1f} m³ brine today vs treating everything"]
    if v["status"] == "SAFE":
        return [f"Irrigate {crop} with well water as normal", "No RO treatment needed today", *v["warnings"]]
    if v["status"] == "TREAT":
        return ["Do not irrigate", *v["reasons"], "Correct pH / filter first – mixing with RO water cannot fix this"]
    return ["Do not rely on the current reading", "Check the salinity (TDS) sensor and its cable"]


def action_plan_text(snap):
    b = snap.get("blend") or {}
    lines = [f"RisingCurrents action plan – {CONFIG['site']['well_name']} – {_crop(snap).title()}"]
    lines += [f"{i}. {a}" for i, a in enumerate(action_lines(snap), 1)]
    if b.get("mode") == "blend":
        i = b["inputs"]
        lines.append(f"(Assumptions: RO recovery {i['r'] * 100:.0f}%, {i['E']} kWh/m³)")
    return "\n".join(lines)


def template_narrative(snap):
    v, b, crop, limit = snap["verdict"], snap.get("blend") or {}, _crop(snap), _limit(snap)
    tds = snap["smoothed"].get("tds_mgL")
    status = v["status"]
    if status == "SAFE":
        text = (f"Salinity is {tds:,.0f} mg/L, below the {crop} limit of {limit:,} mg/L, "
                f"so the water is safe to irrigate {crop}. No RO treatment is needed today.")
        speech = f"The water is safe for {crop}."
    elif status == "BLEND" and b.get("mode") == "blend":
        s = b["savings"]
        text = (f"Salinity is {tds:,.0f} mg/L, above the {crop} limit of {limit:,} mg/L, so do not use it directly on {crop}. "
                f"Mixing {b['ro_pct']:.0f}% RO water with {b['well_pct']:.0f}% well water brings it to about "
                f"{b['blended_tds']:,.0f} mg/L. That means running the RO unit for {b['ro_hours']:.1f} hours today "
                f"to make {b['ro_water_m3']:.1f} m³ of clean water. Compared with treating all "
                f"{b['inputs']['V']:.0f} m³, this saves about {s['energy_kwh']['abs']:.1f} kWh of energy and "
                f"{s['brine_m3']['abs']:.1f} m³ of brine (based on assumptions).")
        speech = (f"The water is too salty for {crop}. Mix {b['ro_pct']:.0f} percent RO water. "
                  f"Run the RO for {b['ro_hours']:.1f} hours.")
    elif status == "TREAT":
        text = (f"Do not irrigate {crop} with this water. " + ". ".join(v["reasons"]) +
                ". Mixing with RO water cannot fix this; correct the pH or filter the water first.")
        speech = "Do not irrigate. The water needs treatment first. Please check the dashboard."
    else:
        why = "; ".join(snap["health"]["tds_mgL"]["reasons"]) or "no data"
        text = (f"The system cannot judge the water right now because the salinity sensor is not trusted ({why}). "
                f"Check the sensor before irrigating.")
        speech = "I cannot judge the water right now. The salt sensor needs checking."
    if v["warnings"]:
        text += " Also: " + "; ".join(v["warnings"]) + "."
    nt = [n for n in _not_trusted(snap) if n != "salinity (TDS)"]
    if nt and status != "UNKNOWN":
        text += f" Note: {', '.join(nt)} not trusted, so this result is provisional."
    return {"dashboard_explanation": text, "nao_speech": speech,
            "whatsapp_actions": "\n".join(f"{i}. {a}" for i, a in enumerate(action_lines(snap), 1)),
            "generated_by": "template"}


# ---------- LLM (only on alert or on request) ----------

PROVIDER = (os.getenv("LLM_PROVIDER") or "").strip().lower() or None
DEFAULT_MODEL = {"gemini": "gemini-2.5-flash", "openrouter": "openrouter/free"}
STATUS = {"provider": PROVIDER, "model": (os.getenv("LLM_MODEL") or "").strip() or DEFAULT_MODEL.get(PROVIDER),
          "served_by": None, "last_ok": None, "last_error": None, "calls": 0}
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

ANALYSIS_PROMPT = """You explain irrigation-water test results to farmers in Qatar.
Use ONLY numbers that appear in the JSON. Do not calculate, estimate or round differently.
Talk only about the farmer's selected crop. Do not suggest growing other crops.
If a sensor is listed as not trusted, say the result is provisional.
Focus on the open alerts: what is wrong, why it matters for the crop, and what to do now.
Return JSON only, no code fences, with exactly these string fields:
"dashboard_explanation": 3-5 plain sentences,
"nao_speech": at most 3 short spoken sentences, no symbols, no unit abbreviations (say "milligrams per litre"),
"whatsapp_actions": a numbered checklist (one item per line) with exact values from the JSON."""

ASK_PROMPT = """You are Rising Currents, a farm water assistant in Qatar. Answer the farmer's question using ONLY the live
data in the JSON (sensor readings, trust, verdict, RO blend plan, forecast, ML prediction, alerts).
Rules: at most 3 short plain sentences, no markdown, no symbols except units. Use only numbers from the JSON;
never calculate new numbers. If a sensor is not trusted, say so. If the data cannot answer the question, say so.
Talk about the farmer's selected crop; mention other crops only if the farmer asks about them
(their limits are in "crop_limits_mgL"). Answer in the same language as the question (Arabic or English).
If "conversation_so_far" is present, it is your earlier spoken talk with the farmer: use it to understand
follow-up questions ("why?", "and for how long?"), but take numbers only from live_data."""


def _compact(snap):
    b = snap.get("blend") or {}
    r1 = lambda x, d=1: None if x is None else round(x, d)
    blend = {"mode": b.get("mode"), "message": b.get("message")}
    if b.get("mode") in ("blend", "no_ro"):
        s = b["savings"]
        blend.update(ro_percent=r1(b["ro_pct"], 0), well_percent=r1(b["well_pct"], 0),
                     blended_tds_mgL=r1(b["blended_tds"], 0), target_tds_mgL=r1(b["inputs"]["Ct"], 0),
                     ro_hours=r1(b["ro_hours"]), ro_water_m3=r1(b["ro_water_m3"]),
                     daily_volume_m3=b["inputs"]["V"], energy_saved_kwh=r1(s["energy_kwh"]["abs"]),
                     brine_avoided_m3=r1(s["brine_m3"]["abs"]), less_pumping_m3=r1(s["pumped_m3"]["abs"]),
                     assumptions="RO recovery, kWh per m3, RO water TDS and daily volume are assumptions")
    return {
        "well": CONFIG["site"]["well_name"], "crop": _crop(snap), "crop_limit_mgL": _limit(snap),
        "verdict": {k: snap["verdict"][k] for k in ("status", "headline_en", "reasons", "warnings", "provisional")},
        "sensors_not_trusted": _not_trusted(snap),
        "sensor_trust": {SENSOR_NAMES[k]: {"trust": v["trust"], "reasons": v["reasons"]}
                         for k, v in snap["health"].items() if k in SENSOR_NAMES},
        "readings": {k: r1(v, 2) for k, v in snap["smoothed"].items()},
        "min_max_24h": {k: v for k, v in (snap.get("stats_24h") or {}).items() if k != "count"},
        "blend": blend, "forecast": snap.get("forecast"), "source_ml": snap.get("source_ml"),
        "open_alerts": [a["message"] for a in snap.get("alerts_open", [])],
        "action_checklist": action_lines(snap),
        "crop_limits_mgL": {c: v["limit_mgL"] for c, v in CONFIG["crops"].items()},
        "data_source": snap.get("source"),
    }


def _call_gemini(system, user):
    key = os.getenv("LLM_API_KEY")
    if not key:
        raise RuntimeError("LLM_API_KEY not set")
    r = requests.post(
        GEMINI_URL.format(model=STATUS["model"]),
        headers={"x-goog-api-key": key},  # header, not ?key=, so the key never lands in logs/URLs
        json={"systemInstruction": {"parts": [{"text": system}]},
              "contents": [{"role": "user", "parts": [{"text": user}]}],
              "generationConfig": {"temperature": 0.2}},
        timeout=CONFIG["llm"]["timeout_s"])
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    cand = (r.json().get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    if not text:
        raise RuntimeError(f"empty reply (finishReason={cand.get('finishReason')})")
    STATUS["served_by"] = STATUS["model"]
    return text


def _call_openrouter(system, user):
    key = os.getenv("LLM_API_KEY")
    if not key:
        raise RuntimeError("LLM_API_KEY not set")
    r = requests.post(
        OPENROUTER_URL,
        headers={"Authorization": f"Bearer {key}", "X-Title": "Rising Currents"},
        json={"model": STATUS["model"], "temperature": 0.2,
              "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
        timeout=CONFIG["llm"]["timeout_s"])
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    body = r.json()
    if body.get("error"):
        raise RuntimeError(str(body["error"])[:200])
    text = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if not text:
        raise RuntimeError("empty reply")
    STATUS["served_by"] = body.get("model")  # openrouter/free routes to a concrete free model
    return text


PROVIDERS = {"gemini": _call_gemini, "openrouter": _call_openrouter}


def _llm(system, user, deadline_s):
    """One LLM call with a hard wall-clock deadline (free models can take minutes)."""
    call = PROVIDERS.get(STATUS["provider"])
    if not call:
        raise RuntimeError("LLM off" if not STATUS["provider"] else
                           f"unsupported LLM_PROVIDER {STATUS['provider']!r} (use openrouter or gemini)")
    box = {}

    def run():
        try:
            box["text"] = call(system, user)
        except Exception as e:
            box["err"] = e
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(deadline_s)
    STATUS["calls"] += 1
    try:
        if th.is_alive():
            raise TimeoutError(f"no reply within {deadline_s} s")
        if "err" in box:
            raise box["err"]
        STATUS.update(last_ok=time.time(), last_error=None)
        return box["text"]
    except Exception as e:
        STATUS["last_error"] = f"{type(e).__name__}: {e}"[:300]
        STATUS["last_error_at"] = time.time()
        print(f"[llm] {STATUS['last_error']}")
        raise


def _parse(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    if not text.startswith("{"):  # free models sometimes add a sentence around the JSON
        text = text[text.find("{"):text.rfind("}") + 1]
    data = json.loads(text)
    keys = ("dashboard_explanation", "nao_speech", "whatsapp_actions")
    for k in keys:  # some free models return lists instead of strings
        if isinstance(data.get(k), list):
            items = [str(x).strip() for x in data[k]]
            if k == "whatsapp_actions":
                data[k] = "\n".join(x if re.match(r"^\d+[.)]", x) else f"{i}. {x}" for i, x in enumerate(items, 1))
            else:
                data[k] = " ".join(items)
    if not all(isinstance(data.get(k), str) and data[k].strip() for k in keys):
        raise ValueError("LLM JSON missing fields")
    return {k: data[k].strip() for k in keys}


# ---- 1) analysis: on alert open, or when the farmer presses "Explain with AI" ----

ANALYSIS = {"status": "none"}   # none | pending | ready
_analysis_lock = threading.Lock()
_rerun = {}                     # newer alert arrived while busy -> analyse once more when done


def request_analysis(snap, trigger, alert_ids=(), on_ready=None):
    """Start one background analysis. trigger: 'alert' | 'asked'. Returns False if one is already running."""
    with _analysis_lock:
        if ANALYSIS.get("status") == "pending":
            _rerun.update(snap=snap, trigger=trigger, alert_ids=list(alert_ids), on_ready=on_ready)
            return False
        ANALYSIS.clear()
        ANALYSIS.update(status="pending", trigger=trigger, alert_ids=list(alert_ids), requested_at=time.time(),
                        verdict=snap["verdict"]["status"], crop=snap["selected_crop"])

    def work():
        try:
            payload = json.dumps(_compact(snap), ensure_ascii=False)
            result = {**_parse(_llm(ANALYSIS_PROMPT, payload, CONFIG["llm"]["analysis_timeout_s"])),
                      "generated_by": "llm"}
        except Exception as e:
            result = {**template_narrative(snap), "llm_error": str(e)[:200]}
        ANALYSIS.update(status="ready", ready_at=time.time(), **result)
        if on_ready:
            on_ready(dict(ANALYSIS))
        if _rerun:
            nxt = dict(_rerun); _rerun.clear()
            request_analysis(nxt["snap"], nxt["trigger"], nxt["alert_ids"], nxt["on_ready"])
    threading.Thread(target=work, daemon=True).start()
    return True


# ---- 2) ask: chat bubble and NAO questions ----

STATUS_COLOR = {"SAFE": "green", "BLEND": "yellow", "TREAT": "red", "UNKNOWN": "white"}


def keyword_answer(question, snap):
    """Offline answers from the snapshot (used when the LLM is off, slow or failing)."""
    q = question.lower()
    v, crop = snap["verdict"], _crop(snap)
    tds = snap["smoothed"].get("tds_mgL")
    tds_ok = "tds_mgL" not in v["excluded_sensors"]
    ar = bool(re.search(r"[؀-ۿ]", question))
    for c, cfg in CONFIG["crops"].items():
        name = c.replace("_", " ")
        if c != snap["selected_crop"] and (name in q or (cfg.get("name_ar") and cfg["name_ar"] in question)):
            if not tds_ok:
                return f"I cannot judge it for {name}: the salinity sensor is not trusted."
            ok = tds <= cfg["limit_mgL"]
            return (f"Salinity is {tds:,.0f} mg/L; the {name} limit is {cfg['limit_mgL']:,} mg/L, "
                    f"so it is {'within' if ok else 'above'} the limit for {name}.")
    if any(w in q for w in ("fix", "resolve", "solve", "remed")):
        return template_narrative(snap)["nao_speech"]
    if any(w in q for w in ("what should", "what do", "action", "plan", "do now")) or "ماذا" in question:
        return " ".join(f"{i}. {a}." for i, a in enumerate(action_lines(snap)[:3], 1))
    if any(w in q for w in ("worse", "trend", "getting", "future", "forecast")):
        f = snap.get("forecast")
        if not f:
            return "There is not enough data yet to see a trend."
        msg = {"rising": "Salinity is rising.", "falling": "Salinity is falling.",
               "stable": "Salinity is stable."}.get(f.get("trend"), "")
        if f.get("minutes_to_limit"):
            msg += f" At this rate it reaches the {crop} limit in about {f['minutes_to_limit']:.0f} minutes."
        return msg
    if any(w in q for w in ("alert", "wrong", "problem", "warning")):
        al = snap.get("alerts_open") or []
        if not al:
            return "There are no open alerts. The water is fine right now."
        return " ".join(a.get("speech") or a["message"] for a in al) + " Ask me how to fix it."
    for key, words, unit, dec in (("ph", ("ph", "acid"), "", 2), ("temp_c", ("temp",), " °C", 1),
                                  ("turbidity_ntu", ("turbid", "cloud", "dirty"), " NTU", 2),
                                  ("water_level_cm", ("level", "tank"), " cm", 1),
                                  ("tds_mgL", ("salt", "tds", "salin"), " mg/L", 0)):
        if any(w in q for w in words):
            h = snap["health"][key]
            val = snap["smoothed"].get(key)
            if h["trust"] != "ok" or val is None:
                return (f"The {SENSOR_NAMES[key]} sensor is {h['trust']} ({'; '.join(h['reasons'])}), "
                        f"so I cannot trust its value.")
            return f"{SENSOR_NAMES[key].capitalize()} is {val:,.{dec}f}{unit}."
    head = v["headline_ar"] if ar else v["headline_en"]
    return f"{head}. {v['reasons'][0] if v['reasons'] else ''}".strip()


def ask(question, snap, history=None, timeout_s=None):
    """Answer a free question from live data. Returns {answer, status_color, generated_by, error?}.
    history: earlier turns of a NAO conversation [{farmer, you}], so follow-ups like "why?" make sense."""
    out = {"status_color": STATUS_COLOR[snap["verdict"]["status"]]}
    if timeout_s and STATUS["last_error"] and time.time() - STATUS.get("last_error_at", 0) < 120:
        # voice: the LLM just failed (no credits / down) - answer instantly instead of waiting again
        return {**out, "answer": keyword_answer(question, snap), "generated_by": "template",
                "error": "LLM skipped: failed recently"}
    try:
        data = {"question": question, "live_data": _compact(snap)}
        if history:
            data["conversation_so_far"] = history
        payload = json.dumps(data, ensure_ascii=False)
        answer = _llm(ASK_PROMPT, payload, timeout_s or CONFIG["llm"]["ask_timeout_s"]).strip()
        answer = re.sub(r"^```\w*\s*|\s*```$", "", answer).replace("**", "").strip()
        if not answer:
            raise ValueError("empty answer")
        return {**out, "answer": answer, "generated_by": "llm"}
    except Exception as e:
        return {**out, "answer": keyword_answer(question, snap), "generated_by": "template", "error": str(e)[:200]}
