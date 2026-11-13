from pytest import approx

from analysis import blend

B = {"safety_margin": 0.9, "ro_permeate_mgL": 100, "daily_volume_m3": 20,
     "ro_recovery": 0.6, "ro_kwh_per_m3": 1.5, "ro_capacity_m3_per_h": 1}


def test_spec_case():  # CLAUDE.md 6.5
    r = blend.compute("BLEND", 1285, 1111.1, B)
    assert r["mode"] == "blend"
    assert r["f"] == approx(0.2405, abs=1e-3)
    assert r["blended_tds"] == approx(1000, abs=0.5)
    assert r["ro_water_m3"] == approx(4.81, abs=0.01)
    assert r["bypass_m3"] == approx(15.19, abs=0.01)
    assert r["ro_hours"] == approx(4.81, abs=0.01)
    assert r["ro_feed_m3"] == approx(8.02, abs=0.01)
    assert r["brine_m3"] == approx(3.21, abs=0.01)
    assert r["energy_kwh"] == approx(7.22, abs=0.01)
    assert r["baseline"] == approx({"energy_kwh": 30, "brine_m3": 13.333, "pumped_m3": 33.333}, abs=0.01)
    s = r["savings"]
    assert s["energy_kwh"]["abs"] == approx(22.78, abs=0.01) and s["energy_kwh"]["pct"] == approx(76, abs=0.5)
    assert s["brine_m3"]["abs"] == approx(10.12, abs=0.01) and s["brine_m3"]["pct"] == approx(76, abs=0.5)
    assert s["pumped_m3"]["abs"] == approx(10.12, abs=0.01) and s["pumped_m3"]["pct"] == approx(30, abs=0.5)
    assert len(r["steps"]) == 11 and len(r["assumptions"]) == 6


def test_no_ro_when_below_target():
    r = blend.compute("SAFE", 400, 1100, B)
    assert r["mode"] == "no_ro" and r["f"] == 0 and r["ro_hours"] == 0 and r["blended_tds"] == 400


def test_treat_first_and_unknown_give_no_numbers():
    assert blend.compute("TREAT", 1285, 1100, B)["mode"] == "treat_first"
    assert "f" not in blend.compute("TREAT", 1285, 1100, B)
    assert blend.compute("UNKNOWN", None, 1100, B)["mode"] == "unknown"


def test_fraction_clamped():
    assert blend.compute("BLEND", 1e9, 1100, B)["f"] <= 1
