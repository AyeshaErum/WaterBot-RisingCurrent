"""Safety verdict from thresholds in config.yaml (CLAUDE.md 6.3). Rules decide."""
from analysis.health import SENSORS

HEADLINES = {
    "SAFE": ("Safe to irrigate", "آمن للري"),
    "BLEND": ("Mix with RO water before irrigating", "اخلط مع مياه التحلية قبل الري"),
    "TREAT": ("Do not irrigate – treat the water first", "لا تروِ – عالج المياه أولاً"),
    "UNKNOWN": ("Cannot judge: salinity sensor not trusted", "لا يمكن الحكم: حساس الملوحة غير موثوق"),
}


def _crop_name(crop):
    return crop.replace("_", " ")


def crop_lights(tds, crops_cfg):
    out = []
    for crop, c in crops_cfg.items():
        limit = c["limit_mgL"]
        if tds is None:
            status = "unknown"
        elif tds <= 0.9 * limit:
            status = "green"
        elif tds <= limit:
            status = "yellow"
        else:
            status = "red"
        out.append({"crop": crop, "name_ar": c.get("name_ar"), "limit_mgL": limit, "status": status})
    return out


def evaluate(smoothed, health, crop, cfg):
    """Returns (verdict, crops). Only sensors with trust == 'ok' are used."""
    ok = {s for s in SENSORS if health[s]["trust"] == "ok"}
    excluded = [s for s in SENSORS if s not in ok]
    tds = smoothed.get("tds_mgL") if "tds_mgL" in ok else None
    ph = smoothed.get("ph") if "ph" in ok else None
    turb = smoothed.get("turbidity_ntu") if "turbidity_ntu" in ok else None
    limit = cfg["crops"][crop]["limit_mgL"]
    p, t = cfg["ph"], cfg["turbidity_ntu"]

    reasons, warnings = [], []
    if tds is None:
        status = "UNKNOWN"
        reasons.append("Salinity (TDS) sensor is " + health["tds_mgL"]["trust"] + ": "
                       + "; ".join(health["tds_mgL"]["reasons"]))
    else:
        treat = []
        if ph is not None and ph < p["unsafe_min"]:
            treat.append(f"pH {ph:.2f} is below the safe minimum ({p['unsafe_min']})")
        if ph is not None and ph > p["unsafe_max"]:
            treat.append(f"pH {ph:.2f} is above the safe maximum ({p['unsafe_max']})")
        if turb is not None and turb > t["unsafe_above"]:
            treat.append(f"Turbidity {turb:.1f} NTU is above the safe maximum ({t['unsafe_above']} NTU)")
        if treat:
            status, reasons = "TREAT", treat
        elif tds > limit:
            status = "BLEND"
            reasons.append(f"TDS {tds:,.0f} mg/L is above the {_crop_name(crop)} limit ({limit:,} mg/L)")
        else:
            status = "SAFE"
            reasons.append(f"TDS {tds:,.0f} mg/L is below the {_crop_name(crop)} limit ({limit:,} mg/L)")

        if ph is not None and p["unsafe_min"] <= ph < p["ok_min"]:
            warnings.append(f"pH {ph:.2f} is slightly low (ideal {p['ok_min']}–{p['ok_max']})")
        if ph is not None and p["ok_max"] < ph <= p["unsafe_max"]:
            warnings.append(f"pH {ph:.2f} is slightly high (ideal {p['ok_min']}–{p['ok_max']})")
        if turb is not None and t["prefilter_above"] < turb <= t["unsafe_above"]:
            warnings.append(f"Turbidity {turb:.1f} NTU – use a pre-filter (above {t['prefilter_above']} NTU)")

    en, ar = HEADLINES[status]
    verdict = {
        "status": status, "headline_en": en, "headline_ar": ar,
        "reasons": reasons, "warnings": warnings,
        "excluded_sensors": excluded, "provisional": bool(excluded),
    }
    return verdict, crop_lights(tds, cfg["crops"])
