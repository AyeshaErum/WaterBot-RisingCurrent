"""Predictive AI: multi-sensor forecasts, hazard risk and early warnings.

Method (kept simple and explainable on purpose): for every sensor fit a straight line to recent
time-bucketed averages, then extrapolate with a *prediction interval* that widens with distance.
The probability that a hazard limit is crossed at a horizon is the share of that interval beyond
the limit:  P = 1 - Phi((limit - forecast) / se).

Honesty rules:
 - A horizon is only offered once there is enough history behind it: horizon <= ratio * (span of
   data used). With 10 minutes of data you get a 15-20 min outlook, not a 24 h one.
 - The fit window grows with the horizon (window = max(30 min, 1.1 * horizon / ratio)).
 - Sensors that are not trusted are not forecast. Only the latest unbroken run of data is used.
"""
import math
from datetime import datetime, timedelta, timezone

import numpy as np

import db
from analysis.health import SENSORS

# key, label, sensor, side (which way crossing the limit is bad)
HAZARDS = [
    ("tds_high", "Salinity above crop limit", "tds_mgL", "above"),
    ("ph_low", "pH too low", "ph", "below"),
    ("ph_high", "pH too high", "ph", "above"),
    ("turbidity_high", "Turbidity needs pre-filter", "turbidity_ntu", "above"),
    ("tank_low", "Tank running low", "water_level_cm", "below"),
]
UNITS = {"tds_mgL": "mg/L", "ph": "", "turbidity_ntu": "NTU", "water_level_cm": "cm", "temp_c": "°C"}
ACTIONS = {
    "tds_high": "Get RO water ready to blend before the limit is reached",
    "ph_low": "Prepare to correct the pH before irrigating",
    "ph_high": "Prepare to correct the pH before irrigating",
    "turbidity_high": "Get the pre-filter ready",
    "tank_low": "Check the pump and the well before the tank runs low",
}
MIN_SE_FRAC = 0.005   # noise floor: 0.5 % of the signal, so a flat sensor doesn't give 0 %/100 % cliffs
GAP_BUCKETS = 3       # a hole longer than this many buckets ends the "latest unbroken run"


def _phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def fit_line(points, min_n):
    """points: [(minutes_from_now, value)] oldest -> newest. None when it can't be judged."""
    if len(points) < min_n:
        return None
    x = np.array([p[0] for p in points], dtype=float)
    y = np.array([p[1] for p in points], dtype=float)
    sxx = float(((x - x.mean()) ** 2).sum())
    if sxx == 0:
        return None
    slope, icpt = np.polyfit(x, y, 1)
    resid = y - (slope * x + icpt)
    ssr, sst = float((resid ** 2).sum()), float(((y - y.mean()) ** 2).sum())
    s = max(math.sqrt(ssr / (len(x) - 2)), MIN_SE_FRAC * abs(float(y.mean())), 1e-3)
    return {"slope": float(slope), "icpt": float(icpt), "s": s, "n": len(x), "xbar": float(x.mean()),
            "sxx": sxx, "span": float(x[-1] - x[0]), "r2": 1 - ssr / sst if sst > 0 else 0.0, "points": points}


def at(f, x0):
    """Forecast mean and prediction standard error x0 minutes from now."""
    mean = f["icpt"] + f["slope"] * x0
    se = f["s"] * math.sqrt(1 + 1 / f["n"] + (x0 - f["xbar"]) ** 2 / f["sxx"])
    return mean, se


def buckets(conn, window_min, now):
    """Time-bucketed sensor averages over the last window_min: (bucket_minutes, [(x_min, {sensor: avg})])."""
    bucket_s = max(60, int(window_min))   # ~60 buckets whatever the window
    since = db.utc_iso(now - timedelta(minutes=window_min))
    cols = ", ".join(f"AVG({s})" for s in SENSORS)
    rows = conn.execute(
        f"SELECT AVG(CAST(strftime('%s', ts) AS INTEGER)), {cols} FROM readings WHERE ts >= ? "
        f"GROUP BY CAST(strftime('%s', ts) AS INTEGER) / ? ORDER BY 1", (since, bucket_s)).fetchall()
    now_s = now.timestamp()
    return bucket_s / 60, [((r[0] - now_s) / 60, dict(zip(SENSORS, r[1:]))) for r in rows]


def _latest_run(points, gap_min):
    for i in range(len(points) - 1, 0, -1):
        if points[i][0] - points[i - 1][0] > gap_min:
            return points[i:]
    return points


def _eta_text(m):
    return f"~{m:.0f} min" if m < 90 else f"~{m / 60:.1f} h"


class Predictor:
    def __init__(self, cfg):
        self.cfg = cfg
        self._hi, self._lo = {}, {}   # hazard -> consecutive evaluations above warn / below clear

    def _window(self, h):
        # enough history to justify h (h <= ratio * span) plus 10 % because bucket edges shave the span
        return max(30, 1.1 * h / self.cfg["max_extrapolation_ratio"])

    def compute(self, conn, snap, cfg, now=None):
        """One evaluation. Advances the early-warning confirmation streaks, so call it on a fixed cadence."""
        p, now = self.cfg, now or datetime.now(timezone.utc)
        horizons, ratio, lead = sorted(p["horizons_min"]), p["max_extrapolation_ratio"], p["lead_min"]
        trusted = {s: snap["health"][s]["trust"] == "ok" for s in SENSORS}

        fits = {}   # window -> sensor -> fit
        for w in sorted({self._window(h) for h in horizons}):
            bucket_min, data = buckets(conn, w, now)
            fits[w] = {}
            for s in SENSORS:
                if not trusted[s]:
                    continue
                pts = [(x, v[s]) for x, v in data if v[s] is not None]
                fits[w][s] = fit_line(_latest_run(pts, GAP_BUCKETS * bucket_min), p["min_buckets"])

        def prob_at(sensor, thr, side, h):
            f = fits[self._window(h)].get(sensor)
            if not f or h > ratio * f["span"]:
                return None
            mean, se = at(f, h)
            z = (thr - mean) / se
            return 1 - _phi(z) if side == "above" else _phi(z)

        limit = cfg["crops"][snap["selected_crop"]]["limit_mgL"]
        thr_of = {"tds_high": limit, "ph_low": cfg["ph"]["unsafe_min"], "ph_high": cfg["ph"]["unsafe_max"],
                  "turbidity_high": cfg["turbidity_ntu"]["prefilter_above"], "tank_low": p["level_low_cm"]}
        sensor_names = {"tds_mgL": "Salinity", "ph": "pH", "turbidity_ntu": "Turbidity",
                        "water_level_cm": "Water level", "temp_c": "Temperature"}
        crop = snap["selected_crop"].replace("_", " ")

        hazards, warnings = [], []
        for key, label, sensor, side in HAZARDS:
            thr = thr_of[key]
            cur = snap["smoothed"].get(sensor)
            breached = None if not trusted[sensor] or cur is None else (cur > thr if side == "above" else cur < thr)
            probs = {str(h): prob_at(sensor, thr, side, h) for h in horizons}
            avail = [v for v in probs.values() if v is not None]
            p_lead = max([v for h, v in probs.items() if v is not None and int(h) <= lead], default=None)

            # ETA from the line fitted for the lead horizon (only if it lies inside the trusted range)
            eta = None
            f = fits[self._window(lead)].get(sensor)
            if f and not breached and f["slope"] != 0:
                x = (thr - f["icpt"]) / f["slope"]
                if 0 < x <= ratio * f["span"] and (f["slope"] > 0) == (side == "above"):
                    eta = round(x, 1)

            if breached:
                risk, score, reason = "active", 100, "Already beyond the limit – see the active alert."
            elif not avail:
                risk, score = "unknown", None
                reason = "Sensor not trusted." if not trusted[sensor] else "Not enough history yet to forecast."
            else:
                score = round(100 * max(avail))
                risk = "high" if max(avail) >= 0.5 else "medium" if max(avail) >= 0.2 else "low"
                reason = (f"Forecast reaches the limit in {_eta_text(eta)}." if eta is not None else
                          "No crossing expected in the forecast range." if risk == "low" else
                          "Trend points toward the limit, but not within the forecast range.")
            hazards.append({"key": key, "label": label, "sensor": sensor, "side": side, "limit": thr,
                            "unit": UNITS[sensor], "breached": breached, "probs": probs, "eta_min": eta,
                            "risk": risk, "risk_score": score, "reason": reason})

            # ---- early warning: confirm over several evaluations, never while already breached ----
            state = None
            if breached:
                self._hi[key], self._lo[key] = 0, self._lo.get(key, 0) + 1
            elif p_lead is not None:
                if p_lead >= p["warn_probability"]:
                    self._hi[key], self._lo[key] = self._hi.get(key, 0) + 1, 0
                elif p_lead < p["clear_probability"]:
                    self._hi[key], self._lo[key] = 0, self._lo.get(key, 0) + 1
            n = p["confirm_evals"]
            if self._hi.get(key, 0) >= n:
                state = True
            elif self._lo.get(key, 0) >= n:
                state = False
            verb = "rise above" if side == "above" else "fall below"
            when = f"in {_eta_text(eta)}" if eta is not None else f"within {lead:.0f} min"
            what = (f"{sensor_names[sensor]} predicted to {verb} the {crop} limit ({thr:,.0f} {UNITS[sensor]}) {when}"
                    if key == "tds_high" else
                    f"{sensor_names[sensor]} predicted to {verb} {thr:g} {UNITS[sensor]}".rstrip() + f" {when}")
            warnings.append({"key": key, "sensor": key, "state": state, "message": f"Early warning: {what}",
                             "details": {"value": None if p_lead is None else round(p_lead, 3), "limit": thr,
                                         "unit": "probability", "sensor": sensor, "rule": "forecast",
                                         "action": ACTIONS[key]}})

        # sensor-failure risk: a state, not a forecast (uses health + anomaly detector)
        h = snap["health"]
        bad = [sensor_names[s] for s in SENSORS if not trusted[s]]
        if bad:
            risk, reason = "high", f"Not trusted right now: {', '.join(bad)}."
        elif h.get("anomaly"):
            risk, reason = "high", "Anomaly detector has confirmed unusual readings."
        elif h.get("anomaly_flagged"):
            risk, reason = "medium", "A reading was flagged as unusual."
        else:
            risk, reason = "low", "All sensors trusted, no anomalies."
        hazards.append({"key": "sensor_failure", "label": "Sensor failure risk", "sensor": None, "side": None,
                        "limit": None, "unit": "", "breached": None, "probs": {}, "eta_min": None,
                        "risk": risk, "risk_score": None, "reason": reason})

        available = [h_ for h_ in horizons if any(hz["probs"].get(str(h_)) is not None for hz in hazards)]
        return {"ts": db.utc_iso(now), "lead_min": lead, "warn_probability": p["warn_probability"],
                "horizons_min": horizons,
                "available_horizons_min": available, "max_horizon_min": max(available, default=None),
                "hazards": hazards, "warnings": warnings,
                "forecasts": self._forecasts(fits, horizons, lead, ratio)}

    def _forecasts(self, fits, horizons, lead, ratio):
        """Chart data per sensor: the fitted points, a projection and a 95 % prediction band."""
        usable = [h for h in horizons if h <= lead] or horizons[:1]
        out = {}
        for s in SENSORS:
            chosen = None
            for h in usable:   # largest horizon <= lead that has enough history
                f = fits[self._window(h)].get(s)
                if f and h <= ratio * f["span"]:
                    chosen = (h, f)
            if not chosen:
                out[s] = None
                continue
            H, f = chosen
            proj = []
            for k in range(0, 13):
                x = H * k / 12
                mean, se = at(f, x)
                proj.append({"x": round(x, 2), "y": round(mean, 3), "low": round(mean - 1.96 * se, 3),
                             "high": round(mean + 1.96 * se, 3)})
            out[s] = {"horizon_min": H, "window_min": self._window(H), "slope_per_min": round(f["slope"], 4),
                      "r2": round(f["r2"], 3), "n": f["n"],
                      "observed": [{"x": round(x, 2), "y": round(y, 3)} for x, y in f["points"]], "projection": proj}
        return out
