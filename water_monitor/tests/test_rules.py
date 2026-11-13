from analysis import rules
from analysis.health import SENSORS
from config import CONFIG

OK = {"trust": "ok", "reasons": []}


def health(**overrides):
    h = {s: OK for s in SENSORS}
    h.update(overrides)
    return h


def smoothed(tds=500, ph=7.0, turb=1.0):
    return {"tds_mgL": tds, "ph": ph, "turbidity_ntu": turb, "water_level_cm": 4.0, "temp_c": 25.0}


def test_safe():
    v, crops = rules.evaluate(smoothed(tds=103), health(), "tomato", CONFIG)
    assert v["status"] == "SAFE" and not v["provisional"]
    assert v["reasons"] == ["TDS 103 mg/L is below the tomato limit (1,100 mg/L)"]
    assert {c["crop"]: c["status"] for c in crops}["tomato"] == "green"


def test_blend_above_crop_limit():
    v, crops = rules.evaluate(smoothed(tds=1285), health(), "tomato", CONFIG)
    assert v["status"] == "BLEND"
    lights = {c["crop"]: c["status"] for c in crops}
    assert lights["tomato"] == "red" and lights["date_palm"] == "green" and lights["cucumber"] == "red" and lights["barley"] == "green"


def test_crop_choice_changes_verdict():
    v, crops = rules.evaluate(smoothed(tds=1050), health(), "tomato", CONFIG)
    assert v["status"] == "SAFE" and {c["crop"]: c["status"] for c in crops}["tomato"] == "yellow"
    assert rules.evaluate(smoothed(tds=1285), health(), "date_palm", CONFIG)[0]["status"] == "SAFE"


def test_treat_beats_blend():
    for kw in ({"ph": 5.0}, {"ph": 9.5}, {"turb": 200}):
        v, _ = rules.evaluate(smoothed(tds=1285, **kw), health(), "tomato", CONFIG)
        assert v["status"] == "TREAT", kw


def test_unknown_when_tds_not_trusted():
    bad = {"trust": "suspect", "reasons": ["voltage at ADC limit (3.30 V)"]}
    v, crops = rules.evaluate(smoothed(tds=103), health(tds_mgL=bad), "tomato", CONFIG)
    assert v["status"] == "UNKNOWN" and v["provisional"] and "tds_mgL" in v["excluded_sensors"]
    assert all(c["status"] == "unknown" for c in crops)


def test_untrusted_ph_is_ignored_and_marked_provisional():
    off = {"trust": "offline", "reasons": ["no value"]}
    v, _ = rules.evaluate(smoothed(tds=103, ph=2.0), health(ph=off), "tomato", CONFIG)
    assert v["status"] == "SAFE" and v["provisional"] and v["excluded_sensors"] == ["ph"]


def test_warnings():
    v, _ = rules.evaluate(smoothed(tds=103, ph=6.0, turb=10), health(), "tomato", CONFIG)
    assert v["status"] == "SAFE" and len(v["warnings"]) == 2
