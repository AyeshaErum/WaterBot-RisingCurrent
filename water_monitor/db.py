"""SQLite connection + schema creation/migration (CLAUDE.md 5.2)."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "water_data.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  time_source TEXT DEFAULT 'esp32',
  device_seq INTEGER,
  source TEXT DEFAULT 'esp32',
  ph REAL, ph_volt REAL,
  tds_mgL REAL, tds_volt REAL,
  turbidity_ntu REAL, turbidity_volt REAL,
  water_level_cm REAL, level_volt REAL,
  temp_c REAL,
  uptime_s INTEGER,
  session_id TEXT,
  label TEXT,
  timestamp TEXT  -- legacy local-time string, still read by templates/index.html
);
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL, sensor TEXT, severity TEXT NOT NULL, message TEXT NOT NULL,
  details_json TEXT, opened_at TEXT NOT NULL, closed_at TEXT, acknowledged_at TEXT,
  whatsapp_sent INTEGER DEFAULT 0, robot_announced INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS messages_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, channel TEXT, kind TEXT, body TEXT, status TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS anomalies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL UNIQUE,   -- ts of the flagged reading
  score REAL, drivers_json TEXT
);
"""

# Columns the old readings table may be missing: name -> type/default
READING_COLUMNS = {
    "ts": "TEXT", "time_source": "TEXT DEFAULT 'esp32'", "device_seq": "INTEGER",
    "source": "TEXT DEFAULT 'esp32'", "ph_volt": "REAL", "tds_volt": "REAL",
    "turbidity_volt": "REAL", "level_volt": "REAL", "session_id": "TEXT",
    "label": "TEXT", "timestamp": "TEXT",
}


def utc_iso(dt=None):
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path=None):
    conn = sqlite3.connect(path or DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init(path=None):
    """Create tables; add missing columns to an old `readings` table without losing rows."""
    conn = connect(path)
    conn.execute("PRAGMA journal_mode=WAL")  # ingest, worker and Flask read/write concurrently
    conn.executescript(SCHEMA)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(readings)")}
    for col, typ in READING_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE readings ADD COLUMN {col} {typ}")
    # Old rows: `timestamp` is laptop local time -> fill `ts` as UTC ISO.
    for r in conn.execute("SELECT id, timestamp FROM readings WHERE ts IS NULL AND timestamp IS NOT NULL").fetchall():
        local = datetime.strptime(r["timestamp"], "%Y-%m-%d %H:%M:%S").astimezone()
        conn.execute("UPDATE readings SET ts=?, time_source='laptop' WHERE id=?",
                     (utc_iso(local.astimezone(timezone.utc)), r["id"]))
    conn.execute("CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts)")
    # per-sensor fault alerts were removed: close any left open so no stale banner stays
    conn.execute("UPDATE alerts SET closed_at=? WHERE type='sensor_fault' AND sensor!='device' "
                 "AND closed_at IS NULL", (utc_iso(),))
    conn.commit()
    conn.close()


def get_setting(key, default=None):
    conn = connect()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    finally:
        conn.close()
    return row["value"] if row else default


def set_setting(key, value):
    conn = connect()
    try:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        conn.commit()
    finally:
        conn.close()
