"""Narrator: turns snapshot numbers into words (CLAUDE.md 6.11).

Rules decide, the LLM only explains. Templates always work offline; the LLM
(optional, LLM_PROVIDER=gemini, free tier) only rewrites numbers it is given.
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

SYSTEM_PROMPT = """You explain irrigation-water test results to farmers in Qatar.
Use ONLY numbers that appear in the JSON. Do not calculate, estimate or round differently.
Talk only about the farmer's selected crop. Do not suggest growing other crops.
If a sensor is listed as not trusted, say the result is provisional.
Return JSON only, no code fences, with exactly these string fields:
"dashboard_explanation": 4-6 plain sentences,
"nao_speech": at most 3 short spoken sentences, no symbols, no units abbreviations (say "milligrams per litre"),
"whatsapp_actions": a numbered checklist (one item per line) with exact values from the JSON."""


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
        speech = f"The water is safe for {crop}. Salt is {tds:,.0f} milligrams per litre."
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


# ---------- LLM (optional) ----------

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
STATUS = {"provider": os.getenv("LLM_PROVIDER") or None, "model": os.getenv("LLM_MODEL") or "gemini-2.5-flash",
          "last_ok": None, "last_error": None}
_state = {"result": None, "key": None, "tds": None, "at": 0.0, "running": False}
MIN_GAP_S = 10  # ponytail: hard floor between calls so noisy TDS can't trigger one every tick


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
        "readings": {k: r1(v, 2) for k, v in snap["smoothed"].items()},
        "blend": blend, "forecast": snap.get("forecast"), "source_ml": snap.get("source_ml"),
        "open_alerts": [a["message"] for a in snap.get("alerts_open", [])],
        "action_checklist": action_lines(snap),
    }


def _parse(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    data = json.loads(text)
    keys = ("dashboard_explanation", "nao_speech", "whatsapp_actions")
    if not all(isinstance(data.get(k), str) and data[k].strip() for k in keys):
        raise ValueError("LLM JSON missing fields")
    return {k: data[k].strip() for k in keys}


def _call_gemini(payload):
    key = os.getenv("LLM_API_KEY")
    if not key:
        raise RuntimeError("LLM_API_KEY not set")
    r = requests.post(
        GEMINI_URL.format(model=STATUS["model"]),
        headers={"x-goog-api-key": key},  # header, not ?key=, so the key never lands in logs/URLs
        json={"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
              "contents": [{"role": "user", "parts": [{"text": json.dumps(payload, ensure_ascii=False)}]}],
              "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}},
        timeout=CONFIG["llm"]["timeout_s"])
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    cand = (r.json().get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    if not text:
        raise RuntimeError(f"empty reply (finishReason={cand.get('finishReason')})")
    return text


def _generate(snap, key, tds):
    try:
        if STATUS["provider"] != "gemini":
            raise RuntimeError(f"unsupported LLM_PROVIDER {STATUS['provider']!r} (use gemini)")
        result = _parse(_call_gemini(_compact(snap)))
        _state.update(result=result, key=key, tds=tds)
        STATUS.update(last_ok=time.time(), last_error=None)
    except Exception as e:
        STATUS["last_error"] = f"{type(e).__name__}: {e}"[:300]
        print(f"[llm] {STATUS['last_error']}")
    finally:
        _state["running"] = False


def narrative(snap):
    """Called by the worker every tick. Returns LLM text if fresh for this verdict, else the template."""
    template = template_narrative(snap)
    if not STATUS["provider"]:
        return template
    key = (snap["verdict"]["status"], snap["selected_crop"])
    tds = snap["smoothed"].get("tds_mgL")
    age = time.time() - _state["at"]
    changed = (_state["tds"] and tds and
               abs(tds - _state["tds"]) / _state["tds"] * 100 > CONFIG["llm"]["regen_on_tds_change_pct"])
    if not _state["running"] and age > MIN_GAP_S and (
            key != _state["key"] or changed or age > CONFIG["llm"]["min_regen_interval_s"]):
        _state.update(running=True, at=time.time())
        threading.Thread(target=_generate, args=(snap, key, tds), daemon=True).start()
    if _state["result"] and _state["key"] == key:
        return {**_state["result"], "generated_by": "llm"}
    return template  # LLM text is stale (verdict changed) or not ready yet
