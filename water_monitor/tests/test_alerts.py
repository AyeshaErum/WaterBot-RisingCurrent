import pytest

import alerts
import db
from analysis.health import SENSORS
from config import CONFIG

OK = {"trust": "ok", "reasons": []}


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init()
    sent = []
    monkeypatch.setattr(alerts.notify_whatsapp, "send", lambda kind, body, wait=False: sent.append(kind))
    alerts._fault_ticks.clear()
    alerts._ok_ticks.clear()
    alerts._last_whatsapp.clear()
    monkeypatch.setattr(alerts, "STARTED", 0)  # past the start-up grace period
    conn = db.connect()
    yield conn, sent
    conn.close()


def snap(tds=500.0, **health_over):
    h = {s: OK for s in SENSORS}
    h.update(health_over)
    h.update(anomaly=False, anomaly_score=None)
    return {"health": h, "selected_crop": "tomato", "verdict": {"headline_en": "x"},
            "smoothed": {"tds_mgL": tds, "ph": 7.0, "turbidity_ntu": 1.0, "water_level_cm": 4.0, "temp_c": 25.0}}


def tick(conn, s):
    return alerts.process(s, [], CONFIG, conn)[0]


def robot_events(conn):
    return [r["kind"] for r in conn.execute("SELECT kind FROM messages_log WHERE channel='robot'")]


def test_opens_once_no_spam(env):
    conn, sent = env
    for _ in range(5):
        open_ = tick(conn, snap(tds=1285))
    assert [a["type"] for a in open_] == ["tds_high"]
    assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 1
    assert sent == ["alert_open"] and robot_events(conn) == ["alert_open"]


def test_hysteresis_close(env):
    conn, sent = env
    tick(conn, snap(tds=1285))
    assert tick(conn, snap(tds=1090))          # below limit 1100 but not 5% below -> still open
    assert tick(conn, snap(tds=1050))          # limit*0.95 = 1045 -> still open
    assert tick(conn, snap(tds=1000)) == []    # clearly back -> closed
    assert sent == ["alert_open", "alert_resolved"]
    assert robot_events(conn) == ["alert_open", "alert_resolved"]


def test_untrusted_sensor_keeps_alert_open(env):
    conn, _ = env
    tick(conn, snap(tds=1285))
    offline = {"trust": "offline", "reasons": ["no value"]}
    assert any(a["type"] == "tds_high" for a in tick(conn, snap(tds=None, tds_mgL=offline)))


def test_whatsapp_cooldown_on_reopen(env):
    conn, sent = env
    tick(conn, snap(tds=1285))
    tick(conn, snap(tds=900))
    tick(conn, snap(tds=1285))                 # reopens within cooldown_s
    assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 2
    assert sent == ["alert_open", "alert_resolved"]   # no second alert_open, no resolved for the silent one
    tick(conn, snap(tds=900))
    assert sent == ["alert_open", "alert_resolved"]


def test_single_suspect_sensor_is_not_an_alert(env):
    conn, _ = env
    bad = {"trust": "suspect", "reasons": ["voltage at ADC limit (3.30 V)"]}
    for _ in range(CONFIG["alerts"]["fault_confirm_ticks"] + 2):
        tick(conn, snap(turbidity_ntu=bad))
    assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0


def test_device_offline_is_one_alert(env):
    conn, sent = env
    off = {"trust": "offline", "reasons": ["no new data for 40 s"]}
    for _ in range(3):
        open_ = tick(conn, snap(tds=None, **{s: off for s in SENSORS}))
    assert [(a["type"], a["sensor"]) for a in open_] == [("sensor_fault", "device")]


def test_fault_closes_only_after_good_ticks_and_not_during_startup(env, monkeypatch):
    conn, _ = env
    off = {"trust": "offline", "reasons": ["no new data for 40 s"]}
    n = CONFIG["alerts"]["fault_confirm_ticks"]
    for _ in range(n):
        tick(conn, snap(tds=None, **{s: off for s in SENSORS}))
    assert tick(conn, snap())                  # one good tick: still open
    for _ in range(n):
        open_ = tick(conn, snap())
    assert open_ == []                         # n good ticks: closed
    import time as _t
    monkeypatch.setattr(alerts, "STARTED", _t.time())   # just started
    alerts._fault_ticks.clear(); alerts._ok_ticks.clear()
    off = {"trust": "offline", "reasons": ["no new data for 999 s"]}
    for _ in range(n + 2):
        open_ = tick(conn, snap(tds=None, **{s: off for s in SENSORS}))
    assert open_ == []                         # no device alert from stale start-up data


def test_open_alert_text_follows_live_value_and_crop(env):
    conn, sent = env
    tick(conn, snap(tds=1200))
    s = snap(tds=1300)
    s["selected_crop"] = "lettuce"
    msg = tick(conn, s)[0]["message"]
    assert "1,300" in msg and "lettuce" in msg and sent.count("alert_open") == 1


def test_open_alert_speech_uses_live_value(env):
    conn, _ = env
    tick(conn, snap(tds=1150))                 # threshold just crossed
    a = tick(conn, snap(tds=1300))[0]          # reading settled higher
    assert "1,300 milligrams per litre" in a["speech"]
