"""Anomaly detection: Isolation Forest over all sensors together, trained on recent readings.

A reading is flagged if at least one sensor sits z_min standard deviations from its own recent
normal (stops flagging pure noise on very steady sensors) AND either the forest calls the
combination an outlier or that sensor is extreme (z_extreme). The `anomaly` alert needs
`confirm_ticks` flagged readings in a row.
"""
import json
import time
from datetime import datetime, timedelta, timezone

import numpy as np
from sklearn.ensemble import IsolationForest

import db
from analysis.health import SENSORS

FEATURES = list(SENSORS)  # tds_mgL, ph, turbidity_ntu, water_level_cm, temp_c
RETRY_S = 30              # while there is not enough data yet, look again this often


def _vector(row):
    vals = [row.get(f) for f in FEATURES]
    return None if None in vals else vals


class Detector:
    def __init__(self, cfg):
        self.cfg = cfg
        self.model = None
        self.mean = self.std = None
        self.trained_at = None
        self.n_train = 0
        self._last_try = 0.0
        self._last_ts = None
        self._streak = 0
        self._last = {"score": None, "flagged": False, "drivers": [], "anomaly": False}

    # ---- training ----
    def due(self, now=None):
        now = now or time.time()
        if self.model is None:
            return now - self._last_try >= RETRY_S
        return now - self.trained_at >= self.cfg["retrain_s"]

    def train(self, rows, now=None):
        """rows: readings (dicts). Returns True if a model was fitted."""
        now = now or time.time()
        self._last_try = now
        data = [v for v in map(_vector, rows) if v is not None]
        if len(data) < self.cfg["min_train_rows"]:
            return False
        step = max(1, len(data) // self.cfg["max_train_rows"])
        X = np.array(data[::step], dtype=float)
        self.model = IsolationForest(n_estimators=100, contamination=self.cfg["contamination"],
                                     random_state=0).fit(X)
        self.mean = X.mean(axis=0)
        # floor: a sensor that barely moves must not turn tiny noise into huge z-scores
        self.std = np.maximum(X.std(axis=0), np.maximum(0.02 * np.abs(self.mean), 1e-3))
        self.n_train = len(X)
        self.trained_at = now
        return True

    # ---- scoring ----
    def update(self, row):
        """Score the newest reading. Streak only advances when the reading itself is new."""
        if self.model is None or row is None:
            return self._last
        vec = _vector(row)
        if vec is None:
            return self._last
        if row.get("ts") == self._last_ts:
            return self._last
        self._last_ts = row.get("ts")
        x = np.array([vec], dtype=float)
        score = float(-self.model.score_samples(x)[0])   # higher = more unusual (~0.5 = borderline)
        z = (x[0] - self.mean) / self.std
        drivers = [FEATURES[i] for i in np.argsort(-np.abs(z)) if abs(z[i]) >= self.cfg["z_min"]]
        # forest = odd combination of sensors; extreme z = one sensor far outside its recent range
        # (the forest alone under-rates a jump on a single sensor out of five)
        flagged = bool(drivers and (self.model.predict(x)[0] == -1 or np.abs(z).max() >= self.cfg["z_extreme"]))
        self._streak = self._streak + 1 if flagged else 0
        self._last = {"score": round(score, 3), "flagged": flagged, "drivers": drivers if flagged else [],
                      "anomaly": self._streak >= self.cfg["confirm_ticks"]}
        return self._last

    def info(self):
        return {"trained": self.model is not None, "n_train": self.n_train,
                "trained_at": self.trained_at and round(self.trained_at)}


def training_rows(conn, hours, now=None):
    """Readings of the last `hours` with every sensor present (oldest -> newest)."""
    since = db.utc_iso((now or datetime.now(timezone.utc)) - timedelta(hours=hours))
    cols = ", ".join(FEATURES)
    where = " AND ".join(f"{f} IS NOT NULL" for f in FEATURES)
    return [dict(r) for r in conn.execute(
        f"SELECT ts, {cols} FROM readings WHERE ts >= ? AND {where} ORDER BY id", (since,))]


def record(conn, ts, result):
    """Remember a flagged reading so the Historical tab can mark it."""
    if result["flagged"]:
        conn.execute("INSERT OR IGNORE INTO anomalies (ts, score, drivers_json) VALUES (?, ?, ?)",
                     (ts, result["score"], json.dumps(result["drivers"])))
        conn.commit()
