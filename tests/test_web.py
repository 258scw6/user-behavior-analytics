from __future__ import annotations

import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

import duckdb

from tests.support import workdir
from uba.generator import GenerationSpec, generate_events
from uba.pipeline import run_pipeline
from uba.server import create_server
from uba.service import WarehouseNotReady, get_dashboard_payload, get_health


class DashboardServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._context = workdir("web")
        cls.tmp = cls._context.__enter__()
        spec = GenerationSpec(days=5, events=400, users=60, seed=55)
        cls.raw = cls.tmp / "raw.csv"
        cls.database = cls.tmp / "uba.duckdb"
        generate_events(cls.raw, spec)
        cls.summary = run_pipeline(cls.raw, cls.database, cls.tmp / "out", start_date=spec.start_date, days=spec.days)
        cls.server = create_server("127.0.0.1", 0, cls.database)
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        host, port = cls.server.server_address[:2]
        cls.base = f"http://{host}:{port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls._context.__exit__(None, None, None)

    def get(self, path: str):
        with urlopen(self.base + path, timeout=8) as response:
            return response.status, response.headers, response.read()

    def test_static_assets_and_health_are_served_locally(self) -> None:
        status, headers, body = self.get("/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("用户行为分析驾驶舱", html)
        self.assertIn("/static/app.js", html)
        self.assertEqual(headers.get_content_type(), "text/html")
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        for removed in ("sidebar-foot", 'id="footerRun"', 'id="footerMeta"', 'id="navVersion"'):
            self.assertNotIn(removed, html)
        for path, expected_type in (
            ("/static/styles.css", "text/css"),
            ("/static/app.js", "text/javascript"),
            ("/static/favicon.svg", "image/svg+xml"),
        ):
            status, headers, body = self.get(path)
            self.assertEqual(status, 200)
            self.assertEqual(headers.get_content_type(), expected_type)
            self.assertGreater(len(body), 100)
        status, _, body = self.get("/api/health")
        health = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["run_id"], self.summary["run_id"])
        self.assertEqual(health["days"], 5)

    def test_dashboard_payload_matches_duckdb_marts_and_conservation(self) -> None:
        status, headers, body = self.get("/api/dashboard")
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(len(payload["daily"]), 5)
        self.assertEqual(payload["meta"]["run_id"], self.summary["run_id"])
        self.assertEqual(payload["meta"]["version"], "1.0.0")
        self.assertEqual(payload["meta"]["analysis_start"], "2026-09-01")
        self.assertEqual(payload["meta"]["analysis_end"], "2026-09-05")
        self.assertEqual(payload["meta"]["timezone"], "Asia/Shanghai")
        valid_events = payload["quality"]["valid_events"]
        self.assertEqual(sum(row["event_count"] for row in payload["daily"]), valid_events)
        self.assertEqual(sum(row["event_count"] for row in payload["daily_event_types"]), valid_events)
        self.assertEqual(sum(row["event_count"] for row in payload["daily_channels"]), valid_events)
        self.assertEqual(sum(row["event_count"] for row in payload["daily_hourly"]), valid_events)
        self.assertTrue(all(0 <= row["hour"] <= 23 for row in payload["daily_hourly"]))
        self.assertEqual(payload["quality"]["raw_rows"], self.summary["quality"]["raw_rows"])

        con = duckdb.connect(str(self.database), read_only=True)
        try:
            rows = con.execute(
                "SELECT date, dau, event_count, events_per_active_user FROM daily_active_users ORDER BY date"
            ).fetchall()
        finally:
            con.close()
        expected_daily = [
            {"date": row[0].isoformat(), "dau": int(row[1]), "event_count": int(row[2]), "events_per_active_user": float(row[3])}
            for row in rows
        ]
        self.assertEqual(payload["daily"], expected_daily)

    def test_unknown_path_is_404_and_missing_database_is_503(self) -> None:
        with self.assertRaises(HTTPError) as caught:
            self.get("/nope")
        self.assertEqual(caught.exception.code, 404)
        caught.exception.close()
        with self.assertRaises(HTTPError) as caught:
            self.get("/static/../service.py")
        self.assertEqual(caught.exception.code, 404)
        caught.exception.close()
        missing = self.tmp / "does-not-exist.duckdb"
        with self.assertRaises(WarehouseNotReady):
            get_dashboard_payload(missing)
        with self.assertRaises(WarehouseNotReady):
            get_health(missing)
        server = create_server("127.0.0.1", 0, missing)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            host, port = server.server_address[:2]
            with self.assertRaises(HTTPError) as caught:
                urlopen(f"http://{host}:{port}/api/dashboard", timeout=8)
            self.assertEqual(caught.exception.code, 503)
            self.assertIn("not_ready", caught.exception.read().decode("utf-8"))
            caught.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
