"""Sensor trust: ok | suspect | offline (CLAUDE.md 6.4). Isolation Forest comes in Phase 7."""
import statistics

# sensor -> raw voltage field (None = no voltage to check)
SENSORS = {
    "tds_mgL": "tds_volt",
    "ph": "ph_volt",
    "turbidity_ntu": "turbidity_volt",
    "water_level_cm": "level_volt",
    "temp_c": None,
}
IMPOSSIBLE = {
    "ph": lambda v: v < 0 or v > 14,
    "tds_mgL": lambda v: v < 0,
    "water_level_cm": lambda v: v < 0,
}
SPIKE_MIN_POINTS = 10


def _z(value, window):
    if len(window) < SPIKE_MIN_POINTS:
        return 0.0
    sd = statistics.pstdev(window)
    return 0.0 if sd == 0 else (value - statistics.fmean(window)) / sd


def check_sensor(sensor, history, cfg):
    """history: readings oldest -> newest (dicts). Returns {"trust", "reasons"} for the newest."""
    cur = history[-1]
    value = cur.get(sensor)
    if value is None:
        return {"trust": "offline", "reasons": ["no value"]}

    reasons = []
    vfield = SENSORS[sensor]
    volt = cur.get(vfield) if vfield else None
    if volt is not None:
        if volt <= cfg["rail_low_v"] or volt >= cfg["rail_high_v"]:
            reasons.append(f"voltage at ADC limit ({volt:.2f} V)")
        n = cfg["stuck_window"]
        volts = [r.get(vfield) for r in history[-n:]]
        if len(volts) == n and None not in volts and len(set(volts)) == 1:
            reasons.append(f"raw voltage unchanged for {n} readings (possibly stuck)")

    if sensor in IMPOSSIBLE and IMPOSSIBLE[sensor](value):
        reasons.append(f"impossible value ({value})")

    # Spike = this reading jumps away from the window. If the previous reading made
    # the same jump, it's a real level change (e.g. salt added), not a spike.
    past = [r[sensor] for r in history[:-1] if r.get(sensor) is not None]
    z_now = _z(value, past[-60:])
    if abs(z_now) > cfg["spike_z"] and len(past) > 1:
        z_prev = _z(past[-1], past[:-1][-60:])
        if not (abs(z_prev) > cfg["spike_z"] and (z_prev > 0) == (z_now > 0)):
            reasons.append(f"sudden spike (z = {z_now:.1f})")

    return {"trust": "suspect" if reasons else "ok", "reasons": reasons}


def evaluate(history, cfg, age_s=0.0):
    """Trust for every sensor. age_s = seconds since the newest reading."""
    if not history or age_s > cfg["stale_after_s"]:
        why = "no readings yet" if not history else f"no new data for {age_s:.0f} s"
        out = {s: {"trust": "offline", "reasons": [why]} for s in SENSORS}
    else:
        out = {s: check_sensor(s, history, cfg) for s in SENSORS}
    out["anomaly_score"] = None  # Phase 7: Isolation Forest
    out["anomaly"] = False
    return out
