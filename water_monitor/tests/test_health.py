from analysis import health
from config import CONFIG

CFG = CONFIG["health"]


def reading(**kw):
    r = {"tds_mgL": 100.0, "tds_volt": 0.2, "ph": 7.0, "ph_volt": 1.5, "turbidity_ntu": 1.0,
         "turbidity_volt": 2.5, "water_level_cm": 4.0, "level_volt": 1.2, "temp_c": 25.0}
    r.update(kw)
    return r


def noisy(n, field="tds_mgL", base=100.0):
    # small natural noise; distinct voltages so nothing looks stuck
    return [reading(**{field: base + (i % 3) * 0.5, "tds_volt": 0.2 + i * 1e-4,
                       "ph_volt": 1.5 + i * 1e-4, "turbidity_volt": 2.5 + i * 1e-4,
                       "level_volt": 1.2 + i * 1e-4}) for i in range(n)]


def test_all_ok():
    h = health.evaluate(noisy(30), CFG)
    assert all(h[s]["trust"] == "ok" for s in health.SENSORS), h


def test_null_is_offline():
    h = health.evaluate(noisy(5) + [reading(water_level_cm=None)], CFG)
    assert h["water_level_cm"]["trust"] == "offline"


def test_saturated_voltage_is_suspect():
    h = health.evaluate(noisy(5) + [reading(turbidity_volt=3.30)], CFG)
    assert h["turbidity_ntu"]["trust"] == "suspect"
    assert "ADC limit" in h["turbidity_ntu"]["reasons"][0]


def test_impossible_values():
    h = health.evaluate(noisy(5) + [reading(ph=15.0, tds_mgL=-3, water_level_cm=-1)], CFG)
    assert all(h[s]["trust"] == "suspect" for s in ("ph", "tds_mgL", "water_level_cm"))


def test_stuck_raw_voltage():
    rows = [reading() for _ in range(CFG["stuck_window"])]  # identical voltages
    assert "stuck" in health.evaluate(rows, CFG)["tds_mgL"]["reasons"][0]


def test_stable_value_with_changing_voltage_is_not_stuck():
    rows = [reading(tds_volt=0.2 + i * 1e-4) for i in range(CFG["stuck_window"])]
    assert health.evaluate(rows, CFG)["tds_mgL"]["trust"] == "ok"


def test_single_spike_is_suspect_but_sustained_step_is_ok():
    rows = noisy(30) + [reading(tds_mgL=900.0, tds_volt=1.9)]
    assert health.evaluate(rows, CFG)["tds_mgL"]["trust"] == "suspect"
    rows.append(reading(tds_mgL=905.0, tds_volt=1.91))  # salt really added: stays high
    assert health.evaluate(rows, CFG)["tds_mgL"]["trust"] == "ok"


def test_stale_data_marks_everything_offline():
    h = health.evaluate(noisy(10), CFG, age_s=CFG["stale_after_s"] + 1)
    assert all(h[s]["trust"] == "offline" for s in health.SENSORS)
