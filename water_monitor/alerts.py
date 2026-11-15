"""Open/close alerts from rules + health (CLAUDE.md 6.8).

Each condition returns True (problem), False (clearly fixed: back inside the limit
by `hysteresis`) or None (in between / can't tell -> keep the current state).
"""
import json
import time
from datetime import datetime

import numpy as np

import db
import notify_whatsapp

SENSOR_NAMES = {"tds_mgL": "Salinity (TDS)", "ph": "pH", "turbidity_ntu": "Turbidity",
                "water_level_cm": "Water level", "temp_c": "Temperature"}
ACTIONS = {
    "tds_high": "Mix with RO water before irrigating",
    "ph_low": "Do not irrigate – correct pH first",
    "ph_high": "Do not irrigate – correct pH first",
    "turbidity_high": "Do not irrigate – filter the water first",
    "level_drop": "Check the pump and the well",
    "sensor_fault": "Check the sensor and its cable",
    "anomaly": "Check the sensors and the water source",
    "predicted_breach": "Act before the limit is reached – see the dashboard",
}
SPEECH = {
    # NAO says "Alert!" first, then this (the issue), then the remediation from /ask
    "tds_high": "The water is too salty for {crop}. Salt is {value:,.0f} milligrams per litre, "
                "and the {crop} limit is {limit:,.0f}.",
    "ph_low": "The water is too acidic. The pH is {value:.1f}, below the safe minimum of {limit}.",
    "ph_high": "The water is too alkaline. The pH is {value:.1f}, above the safe maximum of {limit}.",
    "turbidity_high": "The water is very cloudy, {value:.0f} N T U.",
    "level_drop": "The water level is dropping fast.",
    "sensor_fault": "I am not getting any data from the well monitor.",
    "anomaly": "The readings look unusual.",
    "predicted_breach": "Early warning. The water is expected to go outside the safe range soon. Please check the dashboard.",
}

_fault_ticks = {}      # key -> consecutive ticks the fault has been seen
_ok_ticks = {}         # key -> consecutive ticks the sensor has been fine
STARTED = time.time()  # no sensor-fault alerts right after start-up: old readings look "offline"
_last_whatsapp = {}    # alert type -> time.time() of last alert_open sent


def _above(value, limit, h):
    if value is None:
        return None
    if value > limit:
        return True
    return False if value <= limit * (1 - h) else None


def _below(value, limit, h):
    if value is None:
        return None
    if value < limit:
        return True
    return False if value >= limit * (1 + h) else None


def level_rate_cm_per_min(rows, window_s=60):
    """Slope of water level over the last minute (negative = dropping). None if too few points."""
    pts = [(datetime.strptime(r["ts"], "%Y-%m-%dT%H:%M:%SZ").timestamp(), r["water_level_cm"])
           for r in rows if r.get("water_level_cm") is not None and r.get("ts")]
    if not pts:
        return None
    pts = [p for p in pts if p[0] >= pts[-1][0] - window_s]
    if len(pts) < 10:
        return None
    t, v = np.array(pts).T
    return float(np.polyfit((t - t[0]) / 60.0, v, 1)[0])


def conditions(snap, rows, cfg):
    """List of {type, sensor, severity, state, message, details}."""
    h, sm, crop = snap["health"], snap["smoothed"], snap["selected_crop"]
    hyst = cfg["alerts"]["hysteresis"]
    ok = lambda s: h[s]["trust"] == "ok"
    tds = sm["tds_mgL"] if ok("tds_mgL") else None
    ph = sm["ph"] if ok("ph") else None
    turb = sm["turbidity_ntu"] if ok("turbidity_ntu") else None
    limit = cfg["crops"][crop]["limit_mgL"]
    p, t = cfg["ph"], cfg["turbidity_ntu"]
    rate = level_rate_cm_per_min(rows) if ok("water_level_cm") else None
    drop = cfg["level"]["drop_cm_per_min_warn"]
    level_state = None if rate is None else (True if rate < -drop else (False if rate >= -drop * (1 - hyst) else None))

    def c(type_, state, message, value=None, lim=None, unit=None, sensor=None, rule=None, severity="critical"):
        return {"type": type_, "sensor": sensor, "severity": severity, "state": state, "message": message,
                "details": {"value": value, "limit": lim, "unit": unit, "sensor": sensor, "rule": rule,
                            "action": ACTIONS[type_]}}

    out = [
        c("tds_high", _above(tds, limit, hyst),
          f"TDS {tds or 0:,.0f} mg/L ({crop.replace('_', ' ')} limit {limit:,})",
          tds, limit, "mg/L", "tds_mgL", f"tds > {crop} limit"),
        c("ph_low", _below(ph, p["unsafe_min"], hyst), f"pH {ph or 0:.2f} (safe minimum {p['unsafe_min']})",
          ph, p["unsafe_min"], "pH", "ph", "ph < unsafe_min"),
        c("ph_high", _above(ph, p["unsafe_max"], hyst), f"pH {ph or 0:.2f} (safe maximum {p['unsafe_max']})",
          ph, p["unsafe_max"], "pH", "ph", "ph > unsafe_max"),
        c("turbidity_high", _above(turb, t["unsafe_above"], hyst),
          f"Turbidity {turb or 0:.1f} NTU (safe maximum {t['unsafe_above']})",
          turb, t["unsafe_above"], "NTU", "turbidity_ntu", "turbidity > unsafe_above"),
        c("level_drop", level_state,
          f"Water level dropping {abs(rate or 0):.2f} cm/min",
          rate, -drop, "cm/min", "water_level_cm", "level slope < -drop_cm_per_min_warn", "warning"),
        c("anomaly", bool(h.get("anomaly")), f"Unusual readings ({', '.join(SENSOR_NAMES.get(s, s) for s in h.get('anomaly_drivers') or []) or 'several sensors'}; "
          f"anomaly score {h.get('anomaly_score')})",
          h.get("anomaly_score"), None, None, None, "isolation forest", "warning"),
    ]

    # Sensor fault: only when the whole monitor is offline. Single "suspect" sensors (e.g. turbidity at
    # the ADC limit) are NOT alerts - they show in the Technical view and make the verdict provisional.
    n = cfg["alerts"]["fault_confirm_ticks"]
    warming_up = time.time() - STARTED < cfg["alerts"]["startup_grace_s"]
    faults = {"device": all(h[s]["trust"] == "offline" for s in SENSOR_NAMES)}
    for key, bad in faults.items():
        _fault_ticks[key] = _fault_ticks.get(key, 0) + 1 if bad else 0
        _ok_ticks[key] = 0 if bad else _ok_ticks.get(key, 0) + 1
        msg = "No data from the well monitor: " + "; ".join(h["tds_mgL"]["reasons"])
        # open after n bad ticks, close after n good ticks (no flapping), hold during start-up
        state = None if warming_up else (True if _fault_ticks[key] >= n else (False if _ok_ticks[key] >= n else None))
        out.append(c("sensor_fault", state, msg, sensor=key, rule="trust != ok", severity="warning"))

    # Early warnings from the forecast (analysis/predict.py): one alert per hazard, opened before the limit is crossed.
    for w in (snap.get("predictions") or {}).get("warnings", []):
        out.append({"type": "predicted_breach", "sensor": w["sensor"], "severity": "warning", "state": w["state"],
                    "message": w["message"], "details": w["details"]})
    return out


def _speech(cond, crop):
    d = cond["details"]
    return SPEECH[cond["type"]].format(crop=crop.replace("_", " "), value=d.get("value") or 0, limit=d.get("limit"))


def _robot_event(conn, kind, alert_id, type_, severity, speech):
    body = json.dumps({"alert_id": alert_id, "type": type_, "severity": severity, "speech": speech})
    conn.execute("INSERT INTO messages_log (ts, channel, kind, body, status) VALUES (?,?,?,?,?)",
                 (_now(), "robot", kind, body, "queued"))


def robot_event(kind, payload):
    """Queue an event for the NAO orchestrator (polls /api/v1/robot/events)."""
    conn = db.connect()
    try:
        conn.execute("INSERT INTO messages_log (ts, channel, kind, body, status) VALUES (?,?,?,?,?)",
                     (_now(), "robot", kind, json.dumps(payload, ensure_ascii=False), "queued"))
        conn.commit()
    finally:
        conn.close()


def _now():
    return db.utc_iso()


def process(snap, rows, cfg, conn):
    """Open/close alerts in the DB, notify. Returns (open alerts for the snapshot, ids opened this tick)."""
    well = cfg["site"]["well_name"]
    opened = []
    open_rows = {(r["type"], r["sensor"]): dict(r)
                 for r in conn.execute("SELECT * FROM alerts WHERE closed_at IS NULL")}
    for cond in conditions(snap, rows, cfg):
        key = (cond["type"], cond["sensor"])
        existing = open_rows.get(key)
        hhmm = datetime.now().strftime("%H:%M")
        if cond["state"] is True and not existing:
            cur = conn.execute(
                "INSERT INTO alerts (type, sensor, severity, message, details_json, opened_at) VALUES (?,?,?,?,?,?)",
                (cond["type"], cond["sensor"], cond["severity"], cond["message"],
                 json.dumps(cond["details"]), _now()))
            aid = cur.lastrowid
            opened.append(aid)
            icon = "🚨" if cond["severity"] == "critical" else "⚠️"
            kind = "EARLY WARNING" if cond["type"] == "predicted_breach" else "ALERT"
            body = (f"{icon} RisingCurrents {kind} – {well} – {hhmm}\n{cond['message']}\n"
                    f"Status: {snap['verdict']['headline_en']}\nOpen dashboard for plan")
            if time.time() - _last_whatsapp.get(cond["type"], 0) >= cfg["alerts"]["cooldown_s"]:
                _last_whatsapp[cond["type"]] = time.time()
                notify_whatsapp.send("alert_open", body)
                conn.execute("UPDATE alerts SET whatsapp_sent=1 WHERE id=?", (aid,))
            _robot_event(conn, "alert_open", aid, cond["type"], cond["severity"],
                         _speech(cond, snap["selected_crop"]))
        elif existing and cond["state"] is not False and cond["message"] != existing["message"]:
            # still open: keep the text live (current value, current crop); no new WhatsApp/NAO event
            conn.execute("UPDATE alerts SET message=?, details_json=? WHERE id=?",
                         (cond["message"], json.dumps(cond["details"]), existing["id"]))
        elif cond["state"] is False and existing:
            conn.execute("UPDATE alerts SET closed_at=? WHERE id=?", (_now(), existing["id"]))
            if cond["type"] == "predicted_breach":
                continue  # a forecast that no longer holds (or came true and has its own alert) isn't "good news"
            if existing["whatsapp_sent"]:
                notify_whatsapp.send("alert_resolved",
                                     f"✅ RisingCurrents – {well} – {hhmm}\nResolved: {existing['message']}\n"
                                     f"Status now: {snap['verdict']['headline_en']}")
            _robot_event(conn, "alert_resolved", existing["id"], cond["type"], existing["severity"],
                         "Good news. The problem is resolved.")
    conn.commit()
    out = [dict(r) for r in conn.execute(
        "SELECT id, type, sensor, severity, message, details_json, opened_at, acknowledged_at "
        "FROM alerts WHERE closed_at IS NULL ORDER BY severity='critical' DESC, id DESC")]
    for a in out:  # live spoken sentence (current value + crop) for NAO
        a["speech"] = _speech({"type": a["type"], "details": json.loads(a["details_json"] or "{}")},
                              snap["selected_crop"]) if a["type"] in SPEECH else a["message"]
    return out, opened
