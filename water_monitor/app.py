"""Flask app: routes only. Data collection is ingest.py, analysis is worker.py."""
import threading
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, render_template, request

import db
import ingest
import worker

app = Flask(__name__)
app.json.ensure_ascii = False  # Arabic headlines readable in the JSON

HISTORY_FIELDS = {"ph", "ph_volt", "tds_mgL", "tds_volt", "turbidity_ntu", "turbidity_volt",
                  "water_level_cm", "level_volt", "temp_c", "uptime_s", "source"}
LATEST_FIELDS = ["ts", "source", "ph", "turbidity_ntu", "tds_mgL", "water_level_cm", "temp_c", "uptime_s"]


@app.route("/")
def dashboard():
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


@app.route("/api/v1/telemetry/latest")
def telemetry_latest():
    conn = db.connect()
    row = conn.execute(f"SELECT {', '.join(LATEST_FIELDS)} FROM readings ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return jsonify(dict(row) if row else {})


if __name__ == "__main__":
    db.init()
    threading.Thread(target=ingest.loop, daemon=True).start()
    threading.Thread(target=worker.loop, daemon=True).start()
    app.run(host="0.0.0.0", port=5000, debug=False)
