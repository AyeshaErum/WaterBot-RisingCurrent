"""Analysis loop: readings -> health -> rules -> one state snapshot (CLAUDE.md 4, 5.3)."""
import json
import time
from datetime import datetime, timedelta, timezone

import alerts
import db
import ingest
import llm
import notify_whatsapp
from analysis import anomaly, blend, forecast, health, predict, rules
from config import CONFIG

STATE = None  # latest snapshot, read by every consumer (dashboard, NAO, WhatsApp, LLM)
PREDICTIONS = None  # latest full prediction result (incl. chart series), served by /api/v1/predictions
SMOOTH_N = 5


def _mean_last(rows, field, n=SMOOTH_N):
    vals = [r[field] for r in rows if r.get(field) is not None][-n:]
    return round(sum(vals) / len(vals), 3) if vals else None


def blend_config():
    """config.yaml blend assumptions + overrides saved from the Technical view."""
    return {**CONFIG["blend"], **json.loads(db.get_setting("blend_overrides", "{}"))}


def build_snapshot(rows, device, crop, cfg, now=None, blend_cfg=None):
    """Pure function. rows: recent readings oldest -> newest (dicts)."""
    now = now or datetime.now(timezone.utc)
    latest = rows[-1] if rows else {}
    age_s = None
    if latest.get("ts"):
        seen = datetime.strptime(latest["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        age_s = (now - seen).total_seconds()

    h = health.evaluate(rows, cfg["health"], age_s or 0.0)
    smoothed = {s: _mean_last(rows, s) for s in health.SENSORS}
    verdict, crops = rules.evaluate(smoothed, h, crop, cfg)
    trusted_tds = None if "tds_mgL" in verdict["excluded_sensors"] else smoothed["tds_mgL"]
    limit = cfg["crops"][crop]["limit_mgL"]

    last_seen = device.get("last_seen")
    last_seen_s = round(now.timestamp() - last_seen) if last_seen else None
    return {
        "ts": db.utc_iso(now),
        "source": latest.get("source"),
        "well_name": cfg["site"]["well_name"],
        "device": {
            "online": last_seen_s is not None and last_seen_s <= cfg["esp32"]["offline_after_s"],
            "last_seen_s": last_seen_s,
            "uptime_s": device.get("uptime_s"),
            "buffered_recovered": device.get("buffered_recovered", 0),
            "reading_age_s": None if age_s is None else round(age_s),
        },
        "readings": {s: latest.get(s) for s in health.SENSORS},
        "raw_volts": {s: latest.get(v) for s, v in health.SENSORS.items() if v},
        "smoothed": smoothed,
        "health": h,
        "verdict": verdict,
        "crops": crops,
        "selected_crop": crop,
        "thresholds": {"ph": cfg["ph"], "turbidity_ntu": cfg["turbidity_ntu"],
                       "tank_depth_cm": cfg["level"]["tank_depth_cm"],
                       "forecast_stable": cfg["forecast"]["stable_slope_mgL_per_min"]},
        "forecast": forecast.compute(rows, limit, cfg["forecast"], trusted=trusted_tds is not None),
        "source_ml": None,    # Phase 7
        "blend": blend.compute(verdict["status"], trusted_tds, limit, blend_cfg or cfg["blend"]),
        "alerts_open": [],    # filled by alerts.process in loop()
        "narrative": None,    # filled in loop() after alerts
        "services": {"whatsapp": "dry_run" if notify_whatsapp.dry_run() else "live",
                     "llm": {k: llm.STATUS.get(k) for k in ("provider", "model", "served_by", "last_ok", "last_error", "calls")}},
    }


def _recent_rows(conn):
    n = max(CONFIG["health"]["stuck_window"], 60) + 1
    rows = conn.execute("SELECT * FROM readings ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    return [dict(r) for r in reversed(rows)]


LLM_ALERT_TYPES = ("tds_high", "ph_low", "ph_high", "turbidity_high", "level_drop")


def announce_analysis(a):
    """Alert analysis ready -> NAO speaks it (dashboard reads it from the snapshot)."""
    if a.get("trigger") == "alert":
        alerts.robot_event("analysis", {"alert_ids": a.get("alert_ids"), "speech": a.get("nao_speech"),
                                        "generated_by": a.get("generated_by")})


def stats_24h(conn, now=None):
    """Min/max per sensor and reading count over the last 24 h (from SQLite, not invented)."""
    since = db.utc_iso((now or datetime.now(timezone.utc)) - timedelta(hours=24))
    cols = ", ".join(f"MIN({s}), MAX({s})" for s in health.SENSORS)
    row = conn.execute(f"SELECT COUNT(*), {cols} FROM readings WHERE ts >= ?", (since,)).fetchone()
    out = {"count": row[0]}
    for i, s in enumerate(health.SENSORS):
        out[s] = {"min": row[1 + 2 * i], "max": row[2 + 2 * i]}
    return out


def apply_anomaly(snap, rows, detector, conn):
    """Fill health.anomaly* from the Isolation Forest (only while data is fresh) and remember flagged readings."""
    if detector.due():
        detector.train(anomaly.training_rows(conn, CONFIG["anomaly"]["train_hours"]))
    fresh = rows and all(snap["health"][s]["trust"] != "offline" for s in health.SENSORS)
    res = detector.update(rows[-1]) if fresh else {"score": None, "flagged": False, "drivers": [], "anomaly": False}
    snap["health"].update(anomaly_score=res["score"], anomaly=res["anomaly"], anomaly_drivers=res["drivers"],
                          anomaly_flagged=res["flagged"])
    snap["anomaly_model"] = detector.info()
    if fresh:
        anomaly.record(conn, rows[-1]["ts"], res)


def apply_predictions(snap, predictor, conn, tick):
    """Forecast / risk / early warning. Evaluated every `every_n_ticks`; in between the last result is reused.
    The snapshot gets the compact part; chart series are served by /api/v1/predictions only."""
    global PREDICTIONS
    if PREDICTIONS is None or tick % CONFIG["predict"]["every_n_ticks"] == 0:
        PREDICTIONS = predictor.compute(conn, snap, CONFIG)
    snap["predictions"] = {k: v for k, v in PREDICTIONS.items() if k != "forecasts"}


def loop():
    global STATE
    tick = 0
    detector = anomaly.Detector(CONFIG["anomaly"])
    predictor = predict.Predictor(CONFIG["predict"])
    while True:
        conn = db.connect()
        try:
            crop = db.get_setting("selected_crop", CONFIG["default_crop"])
            rows = _recent_rows(conn)
            snap = build_snapshot(rows, ingest.DEVICE, crop, CONFIG, blend_cfg=blend_config())
            apply_anomaly(snap, rows, detector, conn)
            apply_predictions(snap, predictor, conn, tick)
            snap["alerts_open"], opened = alerts.process(snap, rows, CONFIG, conn)
            snap["stats_24h"] = stats_24h(conn)
            snap["actions"] = llm.action_lines(snap)
            snap["narrative"] = llm.template_narrative(snap)  # offline summary, no LLM call
            # the ONLY automatic LLM call: once per batch of newly opened THRESHOLD alerts
            # (sensor faults / anomalies flap and would burn LLM credits)
            real = [a["id"] for a in snap["alerts_open"] if a["id"] in opened and a["type"] in LLM_ALERT_TYPES]
            if real:
                llm.request_analysis(snap, "alert", real, on_ready=announce_analysis)
            snap["analysis"] = dict(llm.ANALYSIS)
            STATE = snap  # publish only once complete
            tick += 1
            if tick % CONFIG["intervals"]["snapshot_save_every_n"] == 0:
                conn.execute("INSERT INTO snapshots (ts, json) VALUES (?, ?)",
                             (STATE["ts"], json.dumps(STATE, ensure_ascii=False)))
                conn.commit()
        except Exception as e:
            print(f"[worker] {e}")
        finally:
            conn.close()
        time.sleep(CONFIG["intervals"]["worker_s"])
