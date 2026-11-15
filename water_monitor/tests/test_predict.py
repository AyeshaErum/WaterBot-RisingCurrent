import random
from datetime import datetime, timedelta, timezone

import pytest

import alerts
import app as webapp
import db
import llm
import worker
from analysis import predict
from analysis.health import SENSORS
from config import CONFIG
from tests.test_alerts import OK
from tests.test_narrative import snapshot

PCFG = CONFIG["predict"]
NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init()
    c = db.connect()
    yield c
    c.close()


def seed(conn, minutes, tds_at, ph=7.4, level=6.0):
    """One reading every 10 s for `minutes`, ending at NOW. tds_at(min_ago) -> value."""
    rnd = random.Random(3)
    for i in range(int(minutes * 6) + 1):
        ago = minutes - i / 6
        ts = db.utc_iso(NOW - timedelta(minutes=ago))
        conn.execute("INSERT INTO readings (ts, tds_mgL, ph, turbidity_ntu, water_level_cm, temp_c) VALUES (?,?,?,?,?,?)",
                     (ts, tds_at(ago) + rnd.gauss(0, 2), ph + rnd.gauss(0, 0.02), 1.0, level, 25.0))
    conn.commit()


def snap_for(tds, crop="tomato", **health_over):
    h = {s: OK for s in SENSORS}
    h.update(health_over)
    h.update(anomaly=False, anomaly_flagged=False)
    return {"health": h, "selected_crop": crop,
            "smoothed": {"tds_mgL": tds, "ph": 7.4, "turbidity_ntu": 1.0, "water_level_cm": 6.0, "temp_c": 25.0}}


def hazard(res, key):
    return next(h for h in res["hazards"] if h["key"] == key)


def run(pred, conn, snap, times=1):
    for _ in range(times):
        res = pred.compute(conn, snap, CONFIG, now=NOW)
    return res


def test_rising_salinity_is_predicted_with_eta(conn):
    seed(conn, 40, lambda ago: 900 - 5 * ago)           # 900 mg/L now, +5/min -> 1100 limit in ~40 min
    res = run(predict.Predictor(PCFG), conn, snap_for(900))
    h = hazard(res, "tds_high")
    assert h["probs"]["15"] < 0.05 and h["probs"]["60"] > 0.9
    assert h["eta_min"] == pytest.approx(40, abs=3)
    assert h["risk"] == "high" and "Forecast reaches the limit" in h["reason"]
    assert res["forecasts"]["tds_mgL"]["projection"][-1]["y"] > 1100


def test_flat_signal_is_low_risk(conn):
    seed(conn, 40, lambda ago: 800)
    res = run(predict.Predictor(PCFG), conn, snap_for(800))
    assert hazard(res, "tds_high")["risk"] == "low" and hazard(res, "tds_high")["eta_min"] is None
    assert all(w["state"] is not True for w in res["warnings"])


def test_horizons_only_offered_when_history_supports_them(conn):
    seed(conn, 10, lambda ago: 800 - ago)
    res = run(predict.Predictor(PCFG), conn, snap_for(800))
    assert res["available_horizons_min"] == [15]          # 10 min of data -> at most ~20 min ahead
    assert hazard(res, "tds_high")["probs"]["60"] is None
    assert hazard(res, "tds_high")["probs"]["1440"] is None


def test_no_history_is_unknown(conn):
    res = run(predict.Predictor(PCFG), conn, snap_for(800))
    assert hazard(res, "tds_high")["risk"] == "unknown" and res["max_horizon_min"] is None
    assert res["forecasts"]["tds_mgL"] is None


def test_already_breached_is_active_and_no_early_warning(conn):
    seed(conn, 40, lambda ago: 1300 - ago)
    res = run(predict.Predictor(PCFG), conn, snap_for(1300), times=PCFG["confirm_evals"])
    assert hazard(res, "tds_high")["risk"] == "active"
    assert next(w for w in res["warnings"] if w["key"] == "tds_high")["state"] is not True


def test_untrusted_sensor_is_not_forecast_and_flags_failure_risk(conn):
    seed(conn, 40, lambda ago: 900 - 5 * ago)
    off = {"trust": "offline", "reasons": ["no value"]}
    res = run(predict.Predictor(PCFG), conn, snap_for(900, tds_mgL=off))
    assert hazard(res, "tds_high")["risk"] == "unknown"
    assert hazard(res, "sensor_failure")["risk"] == "high"


def test_early_warning_needs_confirmation_then_closes(conn):
    seed(conn, 40, lambda ago: 900 - 5 * ago)
    pred = predict.Predictor(PCFG)
    n = PCFG["confirm_evals"]
    for i in range(n - 1):
        assert next(w for w in run(pred, conn, snap_for(900))["warnings"] if w["key"] == "tds_high")["state"] is None
    w = next(w for w in run(pred, conn, snap_for(900))["warnings"] if w["key"] == "tds_high")
    assert w["state"] is True and w["message"].startswith("Early warning: Salinity predicted to rise above the tomato limit")
    # a different crop with a much higher limit: forecast no longer crosses it -> closes after n evaluations
    for _ in range(n):
        res = run(pred, conn, snap_for(900, crop="barley"))
    assert next(w for w in res["warnings"] if w["key"] == "tds_high")["state"] is False


# ---------- alert lifecycle ----------

def test_predicted_breach_alert_opens_and_closes_quietly(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "a.db")
    db.init()
    sent = []
    monkeypatch.setattr(alerts.notify_whatsapp, "send", lambda kind, body, wait=False: sent.append((kind, body)))
    monkeypatch.setattr(alerts, "STARTED", 0)
    alerts._fault_ticks.clear(); alerts._ok_ticks.clear(); alerts._last_whatsapp.clear()
    c = db.connect()

    def tick(state):
        s = {"health": {**{k: OK for k in SENSORS}, "anomaly": False}, "selected_crop": "tomato",
             "verdict": {"headline_en": "x"},
             "smoothed": {"tds_mgL": 900, "ph": 7.0, "turbidity_ntu": 1.0, "water_level_cm": 4.0, "temp_c": 25.0},
             "predictions": {"warnings": [{"key": "tds_high", "sensor": "tds_high", "state": state,
                                           "message": "Early warning: Salinity predicted to rise", "details": {}}]}}
        return alerts.process(s, [], CONFIG, c)[0]

    assert [a["type"] for a in tick(True)] == ["predicted_breach"]
    assert sent and sent[0][0] == "alert_open" and "EARLY WARNING" in sent[0][1]
    assert tick(None)                       # undecided: stays open
    assert tick(False) == []                # closed...
    assert [k for k, _ in sent] == ["alert_open"]   # ...with no "resolved" message
    assert [r["kind"] for r in c.execute("SELECT kind FROM messages_log WHERE channel='robot'")] == ["alert_open"]
    c.close()


def test_predictions_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "e.db")
    db.init()
    monkeypatch.setitem(llm.STATUS, "provider", None)
    monkeypatch.setattr(worker, "STATE", snapshot(1285))
    client = webapp.app.test_client()
    monkeypatch.setattr(worker, "PREDICTIONS", None)
    assert client.get("/api/v1/predictions").status_code == 503
    monkeypatch.setattr(worker, "PREDICTIONS", {"hazards": [], "forecasts": {}})
    assert client.get("/api/v1/predictions").get_json() == {"hazards": [], "forecasts": {}}
