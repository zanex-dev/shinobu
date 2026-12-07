"""Opt-in, local-only sensor for an existing generic SQLite statistics ledger."""

import sqlite3
import time
from contextlib import closing
from pathlib import Path


class LedgerSensor:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self._last_notice = float("-inf")

    def register_sensors(self, kernel):
        """Optional public plugin hook; importing this file registers nothing."""
        return {"readonly_ledger": self}

    def __call__(self):
        now = time.time()
        if not self.db_path.is_file() or now - self._last_notice < 900:
            return []
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as conn:
            conn.execute("PRAGMA query_only=ON")
            rows = conn.execute(
                "SELECT ts_epoch, usage_ratio FROM usage_ledger "
                "WHERE ts_epoch BETWEEN ? AND ? ORDER BY ts_epoch",
                (now - 3600, now),
            ).fetchall()
        if not rows:
            return []
        buckets = [0] * 12
        for ts, _ in rows:
            buckets[min(int((ts - (now - 3600)) // 300), 11)] += 1
        latest_ts, ratio = rows[-1]
        if (now - latest_ts <= 300 and isinstance(ratio, (int, float))
                and 0.9 <= ratio <= 1.0):
            label = "low_quota"
            text = "Available quota is running low. Consider saving progress and taking a break."
        elif all(count >= 3 for count in buckets):
            label = "sustained_work"
            text = "Activity has stayed high for an hour. A short break may help."
        else:
            return []
        self._last_notice = now
        return [{"kind": "bubble", "payload": {
            "source": "readonly_ledger", "label": label, "text": text,
            "respect_quiet": True,
        }}]
