import importlib.util
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("ledger_sensor", Path(__file__).parents[1] / "sensor.py")
sensor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sensor)


class LedgerSensorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "ledger #1.db"
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("CREATE TABLE usage_ledger (ts_epoch REAL, usage_ratio REAL)")
        self.now = 10000.0

    def insert(self, rows):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.executemany("INSERT INTO usage_ledger VALUES (?, ?)", rows)

    def test_readonly_connection_query_only_and_close(self):
        self.insert([(self.now, 0.95)])
        original = self.db.read_bytes()
        real_connect = sqlite3.connect
        connections, statements = [], []

        def connect(db_uri, **kwargs):
            self.assertIn("?mode=ro", db_uri)
            self.assertTrue(kwargs["uri"])
            conn = real_connect(db_uri, **kwargs)
            conn.set_trace_callback(statements.append)
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM usage_ledger")
            connections.append(conn)
            return conn

        with patch.object(sensor.sqlite3, "connect", connect), patch.object(sensor.time, "time", return_value=self.now):
            events = sensor.LedgerSensor(self.db)()
        self.assertEqual(events[0]["kind"], "bubble")
        self.assertEqual(events[0]["payload"]["label"], "low_quota")
        self.assertIn("PRAGMA query_only=ON", statements)
        with self.assertRaises(sqlite3.ProgrammingError):
            connections[0].execute("SELECT 1")
        self.assertEqual(self.db.read_bytes(), original)

    def test_sustained_activity_requires_every_interval_and_cooldown(self):
        self.insert([(self.now - 3599 + i * 90, 0.2) for i in range(40)])
        instance = sensor.LedgerSensor(self.db)
        with patch.object(sensor.time, "time", return_value=self.now):
            self.assertEqual(instance()[0]["payload"]["label"], "sustained_work")
            self.assertEqual(instance(), [])
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("DELETE FROM usage_ledger WHERE ts_epoch < ?", (self.now - 3000,))
        with patch.object(sensor.time, "time", return_value=self.now):
            self.assertEqual(sensor.LedgerSensor(self.db)(), [])
        self.insert([(self.now + 900, 0.9)])
        with patch.object(sensor.time, "time", return_value=self.now + 900):
            self.assertEqual(instance()[0]["payload"]["label"], "low_quota")

    def test_stale_future_null_and_invalid_quota_do_not_alert(self):
        for rows in ([], [(self.now - 301, 0.99)], [(self.now + 1, 0.99)],
                     [(self.now, None)], [(self.now, "invalid")], [(self.now, 2.0)]):
            with self.subTest(rows=rows):
                with closing(sqlite3.connect(self.db)) as conn, conn:
                    conn.execute("DELETE FROM usage_ledger")
                self.insert(rows)
                with patch.object(sensor.time, "time", return_value=self.now):
                    self.assertEqual(sensor.LedgerSensor(self.db)(), [])

    def test_missing_database_is_not_created_and_bad_schema_is_visible(self):
        missing = self.db.parent / "missing.db"
        self.assertEqual(sensor.LedgerSensor(missing)(), [])
        self.assertFalse(missing.exists())
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("DROP TABLE usage_ledger")
        with self.assertRaises(sqlite3.OperationalError):
            sensor.LedgerSensor(self.db)()

    def test_public_plugin_registration_is_explicit(self):
        instance = sensor.LedgerSensor(self.db)
        self.assertEqual(instance.register_sensors(None), {"readonly_ledger": instance})


if __name__ == "__main__":
    unittest.main()
