"""Salinity trend: linear fit over the last N trusted TDS readings (CLAUDE.md 6.6).
Demo runs over minutes; a real well changes over weeks. The UI says so."""
from datetime import datetime, timedelta, timezone

import numpy as np


def _t(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def compute(rows, limit, cfg, trusted=True, max_gap_s=120):
    """rows oldest -> newest. Returns the forecast dict, or None when it can't be judged honestly."""
    if not trusted:
        return None
    pts = [(_t(r["ts"]), r["tds_mgL"]) for r in rows if r.get("tds_mgL") is not None and r.get("ts")]
    pts = pts[-cfg["window_points"]:]
    # keep only the latest unbroken run: data from before a long outage is a different situation
    for i in range(len(pts) - 1, 0, -1):
        if (pts[i][0] - pts[i - 1][0]).total_seconds() > max_gap_s:
            pts = pts[i:]
            break
    if len(pts) < cfg["min_points"]:
        return None
    t0 = pts[0][0]
    x = np.array([(t - t0).total_seconds() / 60 for t, _ in pts])
    y = np.array([v for _, v in pts], dtype=float)
    sxx = ((x - x.mean()) ** 2).sum()
    if sxx == 0:  # all readings share one timestamp
        return None
    slope, intercept = np.polyfit(x, y, 1)
    resid = y - (slope * x + intercept)
    ssr, sst = (resid ** 2).sum(), ((y - y.mean()) ** 2).sum()
    r2 = 1 - ssr / sst if sst > 0 else 0.0
    se = float(np.sqrt(ssr / (len(x) - 2) / sxx)) if len(x) > 2 else 0.0

    trend = "stable" if abs(slope) < cfg["stable_slope_mgL_per_min"] else ("rising" if slope > 0 else "falling")
    current = float(slope * x[-1] + intercept)
    minutes = (limit - current) / slope if trend == "rising" and current < limit else None

    span = max(x[-1], 1.0)  # project as far ahead as the window looks back
    projection = []
    for k in range(1, 11):
        dt = span * k / 10
        v = current + slope * dt
        projection.append({"ts": (pts[-1][0] + timedelta(minutes=dt)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "tds_mgL": round(v, 1), "low": round(v - 2 * se * dt, 1), "high": round(v + 2 * se * dt, 1)})
    return {"slope_mgL_per_min": round(float(slope), 3), "slope_se": round(se, 3), "trend": trend,
            "minutes_to_limit": None if minutes is None else round(float(minutes), 1),
            "r2": round(float(r2), 3), "window_points": len(pts), "current_fit_mgL": round(current, 1),
            "limit_mgL": limit, "projection": projection}
