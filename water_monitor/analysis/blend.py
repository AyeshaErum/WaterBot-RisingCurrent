"""RO blending calculator (CLAUDE.md 6.5). Pure functions only."""

ASSUMPTION_INFO = {
    "safety_margin": ("Safety margin", "", "target = crop limit × margin"),
    "ro_permeate_mgL": ("RO water TDS", "mg/L", "measure your RO water to replace this"),
    "daily_volume_m3": ("Daily irrigation volume", "m³", ""),
    "ro_recovery": ("RO recovery", "", "share of feed water that becomes clean water"),
    "ro_kwh_per_m3": ("RO energy use", "kWh/m³", "per m³ of clean water"),
    "ro_capacity_m3_per_h": ("RO capacity", "m³/h", ""),
}


def _n(x, d=2):
    return f"{x:,.{d}f}"


def compute(status, cw, crop_limit, b):
    """status: verdict status. cw: well TDS (smoothed, trusted) or None. b: blend config dict."""
    assumptions = [{"key": k, "label": lab, "value": b[k], "unit": unit, "note": note}
                   for k, (lab, unit, note) in ASSUMPTION_INFO.items()]
    base = {"assumptions": assumptions, "steps": []}
    if status == "TREAT":
        return {**base, "mode": "treat_first",
                "message": "Correct pH / filter first; blending cannot fix this"}
    if cw is None or status == "UNKNOWN":
        return {**base, "mode": "unknown", "message": "Cannot plan: salinity sensor not trusted"}

    ct = crop_limit * b["safety_margin"]
    cp, v, r = b["ro_permeate_mgL"], b["daily_volume_m3"], b["ro_recovery"]
    e, cap = b["ro_kwh_per_m3"], b["ro_capacity_m3_per_h"]

    if cw <= ct:
        mode, f = "no_ro", 0.0
    else:
        mode, f = "blend", min(max((cw - ct) / (cw - cp), 0.0), 1.0)

    blended = f * cp + (1 - f) * cw
    ro_water = f * v
    bypass = (1 - f) * v
    ro_hours = ro_water / cap
    ro_feed = ro_water / r
    brine = ro_feed - ro_water
    pumped = ro_feed + bypass
    energy = ro_water * e
    energy0, brine0, pumped0 = v * e, v / r - v, v / r

    def saving(base_, new):
        return {"abs": base_ - new, "pct": 100 * (base_ - new) / base_ if base_ else 0.0}

    steps = [
        ("Target TDS", "Ct = crop limit × safety margin", f"{_n(crop_limit, 0)} × {b['safety_margin']}", f"{_n(ct, 0)} mg/L"),
        ("RO share", "f = (Cw − Ct) / (Cw − Cp)",
         f"({_n(cw, 0)} − {_n(ct, 0)}) / ({_n(cw, 0)} − {_n(cp, 0)})" if mode == "blend" else f"Cw {_n(cw, 0)} ≤ Ct {_n(ct, 0)}",
         f"{f:.4f} ({f * 100:.1f}%)"),
        ("Blended TDS", "f × Cp + (1 − f) × Cw", f"{f:.4f} × {_n(cp, 0)} + {1 - f:.4f} × {_n(cw, 0)}", f"{_n(blended, 0)} mg/L"),
        ("RO water", "f × V", f"{f:.4f} × {_n(v, 1)}", f"{_n(ro_water)} m³"),
        ("Well water used directly", "(1 − f) × V", f"{1 - f:.4f} × {_n(v, 1)}", f"{_n(bypass)} m³"),
        ("RO run time", "RO water / capacity", f"{_n(ro_water)} / {_n(cap, 1)}", f"{_n(ro_hours)} h"),
        ("RO feed water", "RO water / recovery", f"{_n(ro_water)} / {r}", f"{_n(ro_feed)} m³"),
        ("Brine", "feed − RO water", f"{_n(ro_feed)} − {_n(ro_water)}", f"{_n(brine)} m³"),
        ("Water pumped from well", "feed + well water used directly", f"{_n(ro_feed)} + {_n(bypass)}", f"{_n(pumped)} m³"),
        ("RO energy", "RO water × E", f"{_n(ro_water)} × {e}", f"{_n(energy)} kWh"),
        ("If all water went through RO", "energy V×E · brine V/r − V · pumped V/r",
         f"{_n(v, 1)}×{e} · {_n(v, 1)}/{r} − {_n(v, 1)} · {_n(v, 1)}/{r}",
         f"{_n(energy0)} kWh · {_n(brine0)} m³ · {_n(pumped0)} m³"),
    ]
    return {
        **base,
        "mode": mode,
        "message": "Mix RO water with well water" if mode == "blend" else "No RO needed – well water is within the target",
        "inputs": {"Cw": cw, "Ct": ct, "Cp": cp, "V": v, "r": r, "E": e, "cap": cap, "crop_limit": crop_limit},
        "f": f, "ro_pct": f * 100, "well_pct": (1 - f) * 100,
        "blended_tds": blended, "ro_water_m3": ro_water, "bypass_m3": bypass, "ro_hours": ro_hours,
        "ro_feed_m3": ro_feed, "brine_m3": brine, "pumped_m3": pumped, "energy_kwh": energy,
        "baseline": {"energy_kwh": energy0, "brine_m3": brine0, "pumped_m3": pumped0},
        "savings": {"energy_kwh": saving(energy0, energy), "brine_m3": saving(brine0, brine),
                    "pumped_m3": saving(pumped0, pumped)},
        "steps": [{"label": a, "formula": fo, "values": va, "result": re} for a, fo, va, re in steps],
    }
