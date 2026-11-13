"""Pulls readings from the ESP32 and writes them to SQLite (CLAUDE.md 6.2)."""
import time
from datetime import datetime, timezone

import requests

import db
from config import CONFIG

FIELDS = ["ph", "ph_volt", "tds_mgL", "tds_volt", "turbidity_ntu", "turbidity_volt",
          "water_level_cm", "level_volt", "temp_c", "uptime_s"]

# Read by worker.py for the snapshot's `device` block.
DEVICE = {"last_seen": None, "uptime_s": None, "buffered_recovered": 0, "has_since": None}

_last = {"seq": 0, "uptime_s": None}


def _base():
    return CONFIG["esp32"]["base_url"].rstrip("/")


def _fetch():
    """Return a list of readings. Uses /data/since if the firmware has it, else /data."""
    base, timeout = _base(), 3
    if DEVICE["has_since"] is not False:
        r = requests.get(f"{base}/data/since", params={"seq": _last["seq"]}, timeout=timeout)
        if r.status_code == 404:
            # ponytail: decided once per run; restart app after flashing new firmware
            DEVICE["has_since"] = False
        else:
            r.raise_for_status()
            DEVICE["has_since"] = True
            batch = r.json()
            if batch:
                return batch
            # Empty: maybe the device rebooted and seq restarted below our last_seq.
            latest = requests.get(f"{base}/data", timeout=timeout).json()
            if latest.get("seq") is not None and latest["seq"] < _last["seq"]:
                _last["seq"] = 0
                return requests.get(f"{base}/data/since", params={"seq": 0}, timeout=timeout).json()
            return []
    r = requests.get(f"{base}/data", timeout=timeout)
    r.raise_for_status()
    return [r.json()]


def _is_duplicate(d):
    seq, up = d.get("seq"), d.get("uptime_s")
    if seq is not None:
        rebooted = _last["uptime_s"] is not None and up is not None and up < _last["uptime_s"]
        return seq <= _last["seq"] and not rebooted
    return up is not None and up == _last["uptime_s"]


def save(readings, source="esp32", conn=None):
    """Insert readings; returns number inserted. Also used later by scenario/replay."""
    own = conn is None
    conn = conn or db.connect()
    n = 0
    for d in readings:
        if source == "esp32" and _is_duplicate(d):
            continue
        if d.get("epoch"):
            when, time_source = datetime.fromtimestamp(d["epoch"], timezone.utc), "esp32"
        else:
            when, time_source = datetime.now(timezone.utc), "laptop"
        cols = ["ts", "time_source", "device_seq", "source", "timestamp"] + FIELDS
        vals = [db.utc_iso(when), time_source, d.get("seq"), source,
                when.astimezone().strftime("%Y-%m-%d %H:%M:%S")] + [d.get(f) for f in FIELDS]
        conn.execute(f"INSERT INTO readings ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
        if d.get("seq") is not None:
            _last["seq"] = d["seq"]
        _last["uptime_s"] = d.get("uptime_s")
        n += 1
    conn.commit()
    if own:
        conn.close()
    return n


def loop():
    while True:
        try:
            batch = _fetch()
            if batch:
                n = save(batch)
                DEVICE["last_seen"] = time.time()
                DEVICE["uptime_s"] = batch[-1].get("uptime_s")
                if n > 1:
                    DEVICE["buffered_recovered"] += n - 1
        except Exception as e:  # never kill the thread; device just shows offline
            print(f"[ingest] {e}")
        time.sleep(CONFIG["intervals"]["ingest_s"])
