"""Flask app: routes only. Data collection is ingest.py, analysis is worker.py."""
import json
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, render_template, request

import db
import ingest
import llm
import notify_whatsapp
import voice
import worker
from analysis import health
from config import CONFIG

app = Flask(__name__)
app.json.ensure_ascii = False  # Arabic headlines readable in the JSON

HISTORY_FIELDS = {"ph", "ph_volt", "tds_mgL", "tds_volt", "turbidity_ntu", "turbidity_volt",
                  "water_level_cm", "level_volt", "temp_c", "uptime_s", "source"}
LATEST_FIELDS = ["ts", "source", "ph", "turbidity_ntu", "tds_mgL", "water_level_cm", "temp_c", "uptime_s"]


@app.route("/")
def farm():
    return render_template("farm.html", page="farm")


@app.route("/tech")
def tech():
    return render_template("tech.html", page="tech")


@app.route("/legacy")
def legacy():
    return render_template("index.html")


@app.route("/api/history")
def legacy_history():
    """Old dashboard endpoint, unchanged: last 50 rows, newest first."""
    conn = db.connect()
    rows = conn.execute("SELECT * FROM readings ORDER BY id DESC LIMIT 50").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/v1/state")
def state():
    if worker.STATE is None:
        return jsonify({"error": "snapshot not ready yet"}), 503
    return jsonify(worker.STATE)


@app.route("/api/v1/history")
def history():
    try:
        hours = min(max(float(request.args.get("hours", 1)), 0), 168)
    except ValueError:
        return jsonify({"error": "hours must be a number"}), 400
    fields = [f for f in request.args.get("fields", "tds_mgL,ph").split(",") if f]
    bad = [f for f in fields if f not in HISTORY_FIELDS]
    if bad:
        return jsonify({"error": f"unknown fields: {bad}", "allowed": sorted(HISTORY_FIELDS)}), 400
    since = db.utc_iso(datetime.now(timezone.utc) - timedelta(hours=hours))
    conn = db.connect()
    rows = conn.execute(f"SELECT ts, {', '.join(fields)} FROM readings WHERE ts >= ? ORDER BY id",
                        (since,)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/v1/history/series")
def history_series():
    """Long-range history, thinned in SQL: one avg/min/max row per time bucket (~`points` rows total)."""
    try:
        hours = min(max(float(request.args.get("hours", 24)), 0.1), 168)
        points = min(max(int(request.args.get("points", 300)), 10), 1000)
    except ValueError:
        return jsonify({"error": "hours and points must be numbers"}), 400
    sensors = list(health.SENSORS)  # fixed whitelist, safe to put in SQL
    bucket_s = max(1, round(hours * 3600 / points))
    since = db.utc_iso(datetime.now(timezone.utc) - timedelta(hours=hours))
    cols = ", ".join(f"AVG({s}), MIN({s}), MAX({s})" for s in sensors)
    conn = db.connect()
    rows = conn.execute(
        f"SELECT MIN(ts), {cols} FROM readings WHERE ts >= ? "
        f"GROUP BY CAST(strftime('%s', ts) AS INTEGER) / ? ORDER BY 1", (since, bucket_s)).fetchall()
    tot = conn.execute(f"SELECT COUNT(*), {cols} FROM readings WHERE ts >= ?", (since,)).fetchone()
    conn.close()
    out = []
    for r in rows:
        p = {"ts": r[0]}
        for i, s in enumerate(sensors):
            p[s], p[f"{s}_min"], p[f"{s}_max"] = (None if v is None else round(v, 3) for v in r[1 + 3 * i: 4 + 3 * i])
        out.append(p)
    summary = {"count": tot[0]}
    for i, s in enumerate(sensors):
        a, lo, hi = tot[1 + 3 * i: 4 + 3 * i]
        summary[s] = {"avg": None if a is None else round(a, 3), "min": lo, "max": hi}
    return jsonify({"hours": hours, "bucket_s": bucket_s, "points": out, "summary": summary})


@app.route("/api/v1/anomalies")
def list_anomalies():
    """Readings the anomaly model flagged, newest first."""
    try:
        hours = min(max(float(request.args.get("hours", 24)), 0), 168)
    except ValueError:
        return jsonify({"error": "hours must be a number"}), 400
    since = db.utc_iso(datetime.now(timezone.utc) - timedelta(hours=hours))
    conn = db.connect()
    rows = conn.execute("SELECT ts, score, drivers_json FROM anomalies WHERE ts >= ? ORDER BY ts DESC LIMIT 500",
                        (since,)).fetchall()
    conn.close()
    return jsonify([{"ts": r["ts"], "score": r["score"], "drivers": json.loads(r["drivers_json"] or "[]")} for r in rows])


@app.route("/api/v1/predictions")
def predictions():
    """Forecasts (with chart series), hazard risks and early-warning state from the last evaluation."""
    if worker.PREDICTIONS is None:
        return jsonify({"error": "predictions not ready yet"}), 503
    return jsonify(worker.PREDICTIONS)


@app.route("/api/v1/telemetry/latest")
def telemetry_latest():
    conn = db.connect()
    row = conn.execute(f"SELECT {', '.join(LATEST_FIELDS)} FROM readings ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return jsonify(dict(row) if row else {})


@app.route("/api/v1/alerts")
def list_alerts():
    status = request.args.get("status", "all")
    where = {"open": "WHERE closed_at IS NULL", "closed": "WHERE closed_at IS NOT NULL"}.get(status, "")
    conn = db.connect()
    rows = conn.execute(f"SELECT * FROM alerts {where} ORDER BY id DESC LIMIT 200").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/v1/alerts/<int:alert_id>/ack", methods=["POST"])
def ack_alert(alert_id):
    conn = db.connect()
    n = conn.execute("UPDATE alerts SET acknowledged_at=? WHERE id=? AND acknowledged_at IS NULL",
                     (db.utc_iso(), alert_id)).rowcount
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "acknowledged": bool(n)})


@app.route("/api/v1/robot/events")
def robot_events():
    """Alert open/resolved events for the NAO orchestrator. Poll with ?after=<last id>."""
    after = request.args.get("after", 0, type=int)
    conn = db.connect()
    rows = conn.execute("SELECT id, ts, kind, body FROM messages_log WHERE channel='robot' AND id > ? "
                        "ORDER BY id LIMIT 50", (after,)).fetchall()
    conn.close()
    return jsonify([{"id": r["id"], "ts": r["ts"], "kind": r["kind"], **json.loads(r["body"])} for r in rows])


@app.route("/api/v1/messages")
def messages():
    conn = db.connect()
    rows = conn.execute("SELECT * FROM messages_log WHERE channel='whatsapp' ORDER BY id DESC LIMIT 100").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/v1/ask", methods=["POST"])
def ask():
    """Free question from the chat bubble or NAO. LLM sees live data; keyword fallback offline."""
    body = request.get_json(silent=True) or {}
    q = (body.get("question") or "").strip()
    if not q:
        return jsonify({"error": "question is required"}), 400
    if worker.STATE is None:
        return jsonify({"error": "snapshot not ready yet"}), 503
    # voice=true (NAO): don't keep a robot silent waiting for a slow LLM
    return jsonify(llm.ask(q[:500], worker.STATE,
                           timeout_s=CONFIG["voice"]["llm_timeout_s"] if body.get("voice") else None))


CONVERSATION = deque(maxlen=CONFIG["voice"]["history_turns"])  # ponytail: one robot, one conversation


@app.route("/api/v1/listen", methods=["POST"])
def listen():
    """One NAO conversation turn: WAV body -> text -> command or answer from live data.
    ?new=1 starts a new conversation (forgets earlier turns)."""
    if worker.STATE is None:
        return jsonify({"error": "snapshot not ready yet"}), 503
    if request.args.get("new") == "1":
        CONVERSATION.clear()
    t0 = time.time()
    try:
        heard = voice.transcribe(request.get_data())
    except Exception as e:
        return jsonify({"error": f"speech-to-text failed: {e}"[:200]}), 500
    stt_s = round(time.time() - t0, 1)
    print(f"[nao] farmer said: {heard!r} ({stt_s} s)")
    if not heard:
        return jsonify({"heard": ""})
    cmd = voice.command(heard)
    if cmd:
        return jsonify({"heard": heard, "command": cmd, "stt_s": stt_s})
    t1 = time.time()
    out = llm.ask(heard[:500], worker.STATE, history=list(CONVERSATION),
                  timeout_s=CONFIG["voice"]["llm_timeout_s"])
    answer_s = round(time.time() - t1, 1)
    CONVERSATION.append({"farmer": heard, "you": out["answer"]})
    print(f"[nao] answer ({out['generated_by']}, {answer_s} s): {out['answer']}")
    return jsonify({"heard": heard, "stt_s": stt_s, "answer_s": answer_s, **out})


@app.route("/api/v1/analysis", methods=["GET", "POST"])
def analysis():
    """POST = farmer pressed "Explain with AI": one background LLM analysis of the current state."""
    if request.method == "POST":
        if worker.STATE is None:
            return jsonify({"error": "snapshot not ready yet"}), 503
        started = llm.request_analysis(worker.STATE, "asked")
        return jsonify({"started": started, **llm.ANALYSIS}), 202
    return jsonify(llm.ANALYSIS)


@app.route("/api/v1/actions/send_text", methods=["POST"])
def send_text():
    """Send an LLM answer/analysis the farmer chose to share to the configured WhatsApp number."""
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()
    if not text:
        return jsonify({"error": "text is required"}), 400
    body = f"RisingCurrents – {CONFIG['site']['well_name']}\n{text[:1400]}"
    return jsonify(_send_and_report("llm_answer", body))


def _send_and_report(kind, body):
    notify_whatsapp.send(kind, body, wait=True)
    conn = db.connect()
    last = conn.execute("SELECT status, error FROM messages_log WHERE channel='whatsapp' AND kind=? "
                        "ORDER BY id DESC LIMIT 1", (kind,)).fetchone()
    conn.close()
    return {"body": body, "status": last["status"] if last else None, "error": last["error"] if last else None}


@app.route("/api/v1/actions/send_plan", methods=["POST"])
def send_plan():
    if worker.STATE is None:
        return jsonify({"error": "snapshot not ready yet"}), 503
    return jsonify(_send_and_report("action_plan", llm.action_plan_text(worker.STATE)))


# value checks for editable blend assumptions: key -> (min, max)
BLEND_LIMITS = {"safety_margin": (0.5, 1.0), "ro_permeate_mgL": (0, 1000), "daily_volume_m3": (0.1, 10000),
                "ro_recovery": (0.05, 0.95), "ro_kwh_per_m3": (0.1, 20), "ro_capacity_m3_per_h": (0.01, 1000)}


@app.route("/api/v1/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        if "selected_crop" in data:
            if data["selected_crop"] not in CONFIG["crops"]:
                return jsonify({"error": "unknown crop"}), 400
            db.set_setting("selected_crop", data["selected_crop"])
        if data.get("blend_reset"):
            db.set_setting("blend_overrides", "{}")
        if "blend" in data:
            over = json.loads(db.get_setting("blend_overrides", "{}"))
            for k, v in (data["blend"] or {}).items():
                if k not in BLEND_LIMITS:
                    return jsonify({"error": f"unknown assumption {k}"}), 400
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    return jsonify({"error": f"{k} must be a number"}), 400
                lo, hi = BLEND_LIMITS[k]
                if not lo <= v <= hi:
                    return jsonify({"error": f"{k} must be between {lo} and {hi}"}), 400
                over[k] = v
            db.set_setting("blend_overrides", json.dumps(over))
    return jsonify({"selected_crop": db.get_setting("selected_crop", CONFIG["default_crop"]),
                    "blend": worker.blend_config(), "blend_defaults": CONFIG["blend"],
                    "blend_limits": BLEND_LIMITS})


if __name__ == "__main__":
    db.init()
    threading.Thread(target=ingest.loop, daemon=True).start()
    threading.Thread(target=worker.loop, daemon=True).start()
    threading.Thread(target=voice.load, daemon=True).start()
    app.run(host="0.0.0.0", port=5000, debug=False)
