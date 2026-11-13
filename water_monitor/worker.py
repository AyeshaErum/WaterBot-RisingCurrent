"""Analysis loop: readings -> health -> rules -> one state snapshot (CLAUDE.md 4, 5.3)."""
import json
import time
from datetime import datetime, timezone

import db
import ingest
from analysis import health, rules
from config import CONFIG

STATE = None  # latest snapshot, read by every consumer (dashboard, NAO, WhatsApp, LLM)
SMOOTH_N = 5


def _mean_last(rows, field, n=SMOOTH_N):
    vals = [r[field] for r in rows if r.get(field) is not None][-n:]
    return round(sum(vals) / len(vals), 3) if vals else None


def build_snapshot(rows, device, crop, cfg, now=None):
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

    last_seen = device.get("last_seen")
    last_seen_s = round(now.timestamp() - last_seen) if last_seen else None
    return {
        "ts": db.utc_iso(now),
        "source": latest.get("source"),
        "device": {
            "online": last_seen_s is not None and last_seen_s <= cfg["esp32"]["offline_after_s"],
            "last_seen_s": last_seen_s,
            "uptime_s": device.get("uptime_s"),
            "buffered_recovered": device.get("buffered_recovered", 0),
            "reading_age_s": None if age_s is None else round(age_s),
        },
        "readings": {s: latest.get(s) for s in health.SENSORS},
        "smoothed": smoothed,
        "health": h,
        "verdict": verdict,
        "crops": crops,
        "selected_crop": crop,
        "forecast": None,     # Phase 6
        "source_ml": None,    # Phase 7
        "blend": None,        # Phase 4
        "alerts_open": [],    # Phase 3
        "narrative": None,    # Phase 4
    }


def _recent_rows(conn):
    n = max(CONFIG["health"]["stuck_window"], 60) + 1
    rows = conn.execute("SELECT * FROM readings ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    return [dict(r) for r in reversed(rows)]


def loop():
    global STATE
    tick = 0
    while True:
        conn = db.connect()
        try:
            crop = db.get_setting("selected_crop", CONFIG["default_crop"])
            STATE = build_snapshot(_recent_rows(conn), ingest.DEVICE, crop, CONFIG)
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
