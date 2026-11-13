from datetime import datetime, timedelta, timezone

from analysis import forecast
from config import CONFIG

CFG = CONFIG["forecast"]
T0 = datetime(2026, 11, 13, 9, 0, tzinfo=timezone.utc)


def rows(values, step_s=2, start=T0):
    return [{"ts": (start + timedelta(seconds=i * step_s)).strftime("%Y-%m-%dT%H:%M:%SZ"), "tds_mgL": v}
            for i, v in enumerate(values)]


def test_rising_salt_reaches_limit():
    # +10 mg/L per minute (one reading every 2 s): 1000 -> ~1019.7 over 60 points (~2 min)
    f = forecast.compute(rows([1000 + i * 10 / 30 for i in range(60)]), 1100, CFG)
    assert f["trend"] == "rising" and abs(f["slope_mgL_per_min"] - 10) < 0.01 and f["r2"] > 0.99
    assert abs(f["minutes_to_limit"] - (1100 - 1019.67) / 10) < 0.1
    assert len(f["projection"]) == 10 and f["projection"][-1]["tds_mgL"] > f["projection"][0]["tds_mgL"]


def test_stable_noise_and_falling():
    assert forecast.compute(rows([103, 104] * 30), 1100, CFG)["trend"] == "stable"
    f = forecast.compute(rows([1200 - i for i in range(60)]), 1100, CFG)
    assert f["trend"] == "falling" and f["minutes_to_limit"] is None


def test_not_enough_data_untrusted_or_after_gap():
    assert forecast.compute(rows([100] * 5), 1100, CFG) is None
    assert forecast.compute(rows([100 + i for i in range(60)]), 1100, CFG, trusted=False) is None
    old = rows([500 + i * 50 for i in range(40)], start=T0 - timedelta(days=1))
    assert forecast.compute(old + rows([100] * 10), 1100, CFG) is None  # only 10 points since the outage
