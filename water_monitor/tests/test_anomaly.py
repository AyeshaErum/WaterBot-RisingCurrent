import random
from datetime import datetime, timedelta, timezone

import pytest

import app as webapp
import db
import llm
import worker
from analysis import anomaly
from config import CONFIG
from tests.test_narrative import snapshot

CFG = CONFIG["anomaly"]


def normal(i):
    rnd = random.Random(i)
    return {"ts": f"t{i}", "tds_mgL": 800 + rnd.gauss(0, 8), "ph": 7.4 + rnd.gauss(0, 0.05),
            "turbidity_ntu": 1.0 + rnd.gauss(0, 0.05), "water_level_cm": 6 + rnd.gauss(0, 0.1),
            "temp_c": 26 + rnd.gauss(0, 0.2)}


def trained():
    d = anomaly.Detector(CFG)
    assert d.train([normal(i) for i in range(600)])
    return d


def test_not_trained_without_enough_rows():
    d = anomaly.Detector(CFG)
    assert d.train([normal(i) for i in range(CFG["min_train_rows"] - 1)]) is False
    r = d.update(normal(0))
    assert r["score"] is None and not r["flagged"]


def test_normal_reading_is_not_flagged():
    d = trained()
    r = d.update(normal(10_000))
    assert not r["flagged"] and r["drivers"] == []


def test_outlier_is_flagged_with_driver_and_confirmed_after_streak():
    d = trained()
    results = []
    for i in range(CFG["confirm_ticks"]):
        row = {**normal(20_000 + i), "ts": f"x{i}", "tds_mgL": 2500}
        results.append(d.update(row))
    assert all(r["flagged"] and r["drivers"][0] == "tds_mgL" for r in results)
    assert [r["anomaly"] for r in results] == [False] * (CFG["confirm_ticks"] - 1) + [True]
    assert not d.update(normal(30_000))["anomaly"]  # back to normal resets the streak


def test_same_reading_scored_twice_does_not_advance_streak():
    d = trained()
    row = {**normal(1), "ts": "same", "tds_mgL": 2500}
    for _ in range(5):
        r = d.update(row)
    assert r["flagged"] and not r["anomaly"]


def test_missing_sensor_value_is_skipped():
    d = trained()
    assert d.update({**normal(1), "ph": None})["score"] is None


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init()
    monkeypatch.setitem(llm.STATUS, "provider", None)
    monkeypatch.setattr(worker, "STATE", snapshot(1285))
    return webapp.app.test_client()


def seed(n, minutes_ago_start=120):
    conn = db.connect()
    start = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago_start)
    for i in range(n):
        ts = db.utc_iso(start + timedelta(seconds=i * 20))
        conn.execute("INSERT INTO readings (ts, tds_mgL, ph, turbidity_ntu, water_level_cm, temp_c) "
                     "VALUES (?, ?, 7, 1, 5, 25)", (ts, 100 + i))
    conn.commit()
    conn.close()


def test_history_series_buckets_and_summary(client):
    seed(300)
    r = client.get("/api/v1/history/series?hours=3&points=30").get_json()
    assert 10 <= len(r["points"]) <= 40  # 100 min of data in 6-min buckets
    assert r["summary"]["count"] == 300
    assert r["summary"]["tds_mgL"]["min"] == 100 and r["summary"]["tds_mgL"]["max"] == 399
    p = r["points"][0]
    assert p["tds_mgL_min"] <= p["tds_mgL"] <= p["tds_mgL_max"]
    assert client.get("/api/v1/history/series?hours=abc").status_code == 400


def test_anomalies_endpoint_lists_recorded(client):
    conn = db.connect()
    ts = db.utc_iso()
    anomaly.record(conn, ts, {"flagged": True, "score": 0.7, "drivers": ["ph"]})
    anomaly.record(conn, ts, {"flagged": True, "score": 0.7, "drivers": ["ph"]})  # duplicate ts ignored
    anomaly.record(conn, "never", {"flagged": False, "score": 0.4, "drivers": []})
    conn.close()
    r = client.get("/api/v1/anomalies?hours=1").get_json()
    assert r == [{"ts": ts, "score": 0.7, "drivers": ["ph"]}]
