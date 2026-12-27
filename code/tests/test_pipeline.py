from __future__ import annotations

import csv
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import duckdb

from tests.support import RAW_HEADER, read_daily, read_json, sha256, workdir, write_raw
from uba.generator import GenerationSpec, generate_events
from uba.pipeline import InputFormatError, PipelineError, run_pipeline


def run_rows(tmp: Path, rows: list[tuple[str, ...]], *, days: int = 2, start: str = "2026-09-01"):
    raw = write_raw(tmp / "raw.csv", rows)
    summary = run_pipeline(raw, tmp / "uba.duckdb", tmp / "out", start_date=start, days=days)
    return summary, tmp / "out", tmp / "uba.duckdb"


def query(database: Path, sql: str, params: list | None = None):
    con = duckdb.connect(str(database), read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


class PipelineMetricTests(unittest.TestCase):
    def test_dau_is_distinct_user_per_day_cross_day_counts_again_and_empty_day_is_zero(self) -> None:
        rows = [
            ("E1", "U000001", "view", "2026-09-01T01:00:00Z", "app"),
            ("E2", "U000001", "search", "2026-09-01T02:00:00Z", "web"),
            ("E3", "U000001", "click", "2026-09-01T03:00:00Z", "app"),
            ("E4", "U000002", "view", "2026-09-01T04:00:00Z", "app"),
            ("E5", "U000001", "view", "2026-09-02T01:00:00Z", "app"),
            ("E6", "U000002", "view", "2026-09-02T02:00:00Z", "app"),
        ]
        with workdir("dau") as tmp:
            summary, out, db = run_rows(tmp, rows, days=3)
            daily = read_daily(out)
            self.assertEqual(
                [(row["date"], int(row["dau"]), int(row["event_count"]), float(row["events_per_active_user"])) for row in daily],
                [
                    ("2026-09-01", 2, 4, 2.0),
                    ("2026-09-02", 2, 2, 1.0),
                    ("2026-09-03", 0, 0, 0.0),
                ],
            )
            # Three events by U000001 on day one count once; the same user returns next day.
            self.assertEqual(daily[0]["dau"], "2")
            self.assertEqual(daily[0]["event_count"], "4")
            self.assertEqual(daily[1]["dau"], "2")
            self.assertEqual(sum(int(row["dau"]) for row in daily), 4)
            self.assertEqual(summary["quality"]["valid_events"], 6)
            self.assertEqual(query(db, "SELECT SUM(event_count) FROM daily_active_users")[0][0], 6)

    def test_timezone_boundaries_are_shanghai_local_days_and_facts_store_utc(self) -> None:
        rows = [
            ("E1", "U000001", "view", "2026-08-31T16:00:00Z", "app"),       # 09-01 00:00:00 local
            ("E2", "U000002", "view", "2026-09-01T15:59:59Z", "web"),       # 09-01 23:59:59 local
            ("E3", "U000003", "view", "2026-09-01T16:00:00Z", "app"),       # 09-02 00:00:00 local
            ("E4", "U000004", "view", "2026-09-02T15:59:59Z", "app"),       # 09-02 23:59:59 local
            ("E5", "U000005", "view", "2026-09-02T16:00:00Z", "app"),       # 09-03 00:00:00 -> outside
            ("E6", "U000006", "view", "2026-09-01T08:00:00", "app"),        # explicit zone missing
        ]
        with workdir("tz") as tmp:
            summary, out, db = run_rows(tmp, rows, days=2)
            daily = read_daily(out)
            self.assertEqual([(row["date"], int(row["dau"])) for row in daily], [("2026-09-01", 2), ("2026-09-02", 2)])
            self.assertEqual(summary["quality"]["reject_reason_counts"]["invalid_timestamp"], 1)
            self.assertEqual(summary["quality"]["reject_reason_counts"]["out_of_window"], 1)
            self.assertEqual(summary["quality"]["valid_events"], 4)
            facts = query(db, "SELECT event_id, event_time_utc, event_date, event_hour FROM fact_events ORDER BY event_id")
            self.assertEqual(facts[0], ("E1", datetime(2026, 8, 31, 16, 0), date(2026, 9, 1), 0))
            self.assertEqual(facts[1], ("E2", datetime(2026, 9, 1, 15, 59, 59), date(2026, 9, 1), 23))
            self.assertEqual(facts[2], ("E3", datetime(2026, 9, 1, 16, 0), date(2026, 9, 2), 0))
            self.assertEqual(facts[3], ("E4", datetime(2026, 9, 2, 15, 59, 59), date(2026, 9, 2), 23))

    def test_duplicate_event_id_keeps_first_row_and_reports_conflicts(self) -> None:
        rows = [
            ("E1", "U000001", "view", "2026-09-01T01:00:00Z", "app"),
            ("E1", "U000001", "view", "2026-09-01T01:00:00Z", "app"),
            ("E2", "U000002", "search", "2026-09-01T02:00:00Z", "web"),
            ("E2", "U000003", "click", "2026-09-01T03:00:00Z", "app"),
            ("E3", "U000004", "view", "2026-09-01T04:00:00Z", "mini_program"),
            ("E4", "U000001", "ghost_event", "2026-09-01T05:00:00Z", "app"),
            ("E4", "U000001", "view", "2026-09-01T05:00:00Z", "app"),
        ]
        with workdir("dedup") as tmp:
            summary, out, db = run_rows(tmp, rows, days=2)
            quality = summary["quality"]
            self.assertEqual(quality["raw_rows"], 7)
            self.assertEqual(quality["duplicate_rows_removed"], 3)
            self.assertEqual(quality["duplicate_event_ids"], 3)
            self.assertEqual(quality["conflicting_event_ids"], 2)
            self.assertEqual(quality["rejected_rows"], 1)
            self.assertEqual(quality["valid_events"], 3)
            self.assertEqual(quality["reject_reason_counts"]["invalid_event_type"], 1)
            self.assertEqual(quality["raw_rows"], quality["duplicate_rows_removed"] + quality["rejected_rows"] + quality["valid_events"])
            facts = query(db, "SELECT source_row_no, event_id, user_id, event_type, channel FROM fact_events ORDER BY event_id")
            self.assertEqual(facts, [
                (1, "E1", "U000001", "view", "app"),
                (3, "E2", "U000002", "search", "web"),
                (5, "E3", "U000004", "view", "mini_program"),
            ])
            # The first E4 row is invalid, but it still owns the event_id; the later valid copy is only a duplicate.
            self.assertEqual(query(db, "SELECT COUNT(*) FROM fact_events WHERE event_id='E4'")[0][0], 0)
            self.assertEqual([(row["date"], int(row["dau"]), int(row["event_count"])) for row in read_daily(out)], [("2026-09-01", 3, 3), ("2026-09-02", 0, 0)])

    def test_cleaning_normalisation_rejection_priority_and_audit_table(self) -> None:
        rows = [
            ("", "U000001", "view", "2026-09-01T01:00:00Z", "app"),
            ("E2", "", "view", "2026-09-01T01:00:00Z", "app"),
            ("E3", "robot_01", "view", "2026-09-01T01:00:00Z", "app"),
            ("E4", "U000004", "ghost_event", "2026-09-01T01:00:00Z", "app"),
            ("E5", "U000005", "view", "2026-02-30T10:00:00Z", "app"),
            ("E6", "U000006", "view", "2026-09-01T10:00:00", "app"),
            ("E7", "U000007", "view", "2026-09-03T00:00:00Z", "app"),
            ("E8", "robot_02", "ghost_event", "bad-time", "app"),
            ("  E9  ", " u000002 ", " VIEW ", "2026-09-01T02:00:00Z", " APP "),
            ("E10", "U000003", "view", "2026-09-01T03:00:00Z", "kiosk"),
            ("E11", "U000004", "submit", "2026-09-01T04:00:00Z", ""),
            ("E12", "U000005", "", "2026-09-01T05:00:00Z", "app"),
            ("E13", "U000006", "view", "", "app"),
            ("", "SYS0001", "ghost_event", "bad-time", "app"),
        ]
        expected_reasons = {
            1: "missing_required", 2: "missing_required", 12: "missing_required",
            13: "missing_required", 14: "missing_required",
            3: "invalid_user_id", 8: "invalid_user_id",
            4: "invalid_event_type", 5: "invalid_timestamp", 6: "invalid_timestamp",
            7: "out_of_window",
        }
        with workdir("rules") as tmp:
            summary, out, db = run_rows(tmp, rows, days=2)
            quality = summary["quality"]
            self.assertEqual(quality["raw_rows"], 14)
            self.assertEqual(quality["valid_events"], 3)
            self.assertEqual(quality["rejected_rows"], 11)
            self.assertEqual(quality["duplicate_rows_removed"], 0)
            self.assertEqual(quality["reject_reason_counts"], {
                "missing_required": 5, "invalid_user_id": 2, "invalid_event_type": 1,
                "invalid_timestamp": 2, "out_of_window": 1,
            })
            rejected = query(db, "SELECT source_row_no, reject_reason FROM rejected_events ORDER BY source_row_no")
            self.assertEqual(dict(rejected), expected_reasons)
            self.assertEqual(query(db, "SELECT COUNT(*) FROM fact_events")[0][0], 3)
            facts = query(db, "SELECT event_id, user_id, event_type, event_hour, channel FROM fact_events ORDER BY event_id")
            self.assertEqual(facts, [
                ("E10", "U000003", "view", 11, "unknown"),
                ("E11", "U000004", "submit", 12, "unknown"),
                ("E9", "U000002", "view", 10, "app"),
            ])
            self.assertEqual([(row["date"], int(row["dau"]), int(row["event_count"])) for row in read_daily(out)], [("2026-09-01", 3, 3), ("2026-09-02", 0, 0)])


class PipelineIntegrationTests(unittest.TestCase):
    def test_full_run_matches_generator_expectations_and_conserves_rows(self) -> None:
        spec = GenerationSpec(days=10, events=600, users=80, seed=99)
        with workdir("integration") as tmp:
            raw = tmp / "raw.csv"
            generated = generate_events(raw, spec, tmp / "raw.manifest.json")
            summary = run_pipeline(raw, tmp / "uba.duckdb", tmp / "out", start_date=spec.start_date, days=spec.days)
            quality = summary["quality"]
            self.assertEqual(quality["valid_events"], generated["expected"]["valid_events"])
            self.assertEqual(quality["duplicate_rows_removed"], generated["expected"]["duplicate_rows_removed"])
            self.assertEqual(quality["rejected_rows"], generated["expected"]["rejected_rows"])
            self.assertEqual(quality["reject_reason_counts"], generated["expected"]["rejection_reasons"])
            self.assertEqual(quality["conflicting_event_ids"], 0)
            self.assertEqual(quality["raw_rows"], generated["raw_rows"])
            self.assertEqual(quality["raw_rows"], quality["duplicate_rows_removed"] + quality["rejected_rows"] + quality["valid_events"])
            self.assertEqual(summary["input"]["sha256"], generated["sha256"])
            self.assertEqual(summary["input"]["sha256"], sha256(raw))
            self.assertEqual(summary["tables"]["raw_events"], generated["raw_rows"])
            self.assertEqual(summary["tables"]["fact_events"], quality["valid_events"])
            self.assertEqual(summary["tables"]["rejected_events"], quality["rejected_rows"])
            daily = read_daily(tmp / "out")
            self.assertEqual(len(daily), 10)
            self.assertEqual(daily[0]["date"], "2026-10-12")
            self.assertEqual(daily[-1]["date"], "2026-10-21")
            self.assertEqual(sum(int(row["event_count"]) for row in daily), quality["valid_events"])
            for row in daily:
                self.assertGreater(int(row["dau"]), 0)
                self.assertLessEqual(int(row["dau"]), int(row["event_count"]))
            for name in ("dau_daily.csv", "rejected_events.csv", "data_quality.json", "run_summary.json"):
                self.assertTrue((tmp / "out" / name).is_file(), name)
            with (tmp / "out" / "rejected_events.csv").open("r", encoding="utf-8", newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), quality["rejected_rows"])
            exported_quality = read_json(tmp / "out" / "data_quality.json")
            for key, value in quality.items():
                self.assertEqual(exported_quality[key], value)
            db = tmp / "uba.duckdb"
            self.assertEqual(query(db, "SELECT SUM(event_count) FROM daily_event_types")[0][0], quality["valid_events"])
            self.assertEqual(query(db, "SELECT SUM(event_count) FROM daily_channels")[0][0], quality["valid_events"])
            self.assertEqual(query(db, "SELECT SUM(event_count) FROM daily_hourly")[0][0], quality["valid_events"])
            self.assertEqual(query(db, "SELECT COUNT(*) FROM fact_events")[0][0], quality["valid_events"])
            self.assertEqual(query(db, "SELECT COUNT(DISTINCT event_id) FROM fact_events")[0][0], quality["valid_events"])

    def test_rerun_keeps_history_but_business_result_is_idempotent(self) -> None:
        with workdir("rerun") as tmp:
            raw = write_raw(tmp / "raw.csv", [
                ("E1", "U000001", "view", "2026-09-01T01:00:00Z", "app"),
                ("E2", "U000002", "search", "2026-09-01T02:00:00Z", "web"),
                ("E2", "U000002", "search", "2026-09-01T02:00:00Z", "web"),
            ])
            first = run_pipeline(raw, tmp / "uba.duckdb", tmp / "out", start_date="2026-09-01", days=1)
            first_csv = (tmp / "out" / "dau_daily.csv").read_bytes()
            first_quality = dict(first["quality"])
            second = run_pipeline(raw, tmp / "uba.duckdb", tmp / "out", start_date="2026-09-01", days=1)
            second_quality = dict(second["quality"])
            self.assertNotEqual(first["run_id"], second["run_id"])
            first_quality.pop("run_id")
            second_quality.pop("run_id")
            self.assertEqual(first_quality, second_quality)
            self.assertEqual(first_csv, (tmp / "out" / "dau_daily.csv").read_bytes())
            self.assertEqual(query(tmp / "uba.duckdb", "SELECT COUNT(*) FROM pipeline_runs")[0][0], 2)
            self.assertEqual(query(tmp / "uba.duckdb", "SELECT COUNT(*) FROM fact_events")[0][0], 2)
            self.assertEqual(query(tmp / "uba.duckdb", "SELECT COUNT(*) FROM daily_active_users")[0][0], 1)
            self.assertIsNotNone(second["finished_at_utc"])
            self.assertGreaterEqual(second["duration_ms"], 0)

    def test_invalid_inputs_fail_cleanly(self) -> None:
        with workdir("bad-input") as tmp:
            missing = tmp / "missing.csv"
            with self.assertRaises(PipelineError):
                run_pipeline(missing, tmp / "a.duckdb", tmp / "a")
            bad_header = write_raw(tmp / "bad.csv", [("E1", "U000001", "view", "2026-09-01T01:00:00Z")], header=["event_id", "user_id", "event_type", "event_time"])
            with self.assertRaises(InputFormatError):
                run_pipeline(bad_header, tmp / "b.duckdb", tmp / "b")
            header_only = tmp / "header.csv"
            header_only.write_text(",".join(RAW_HEADER) + "\n", encoding="utf-8")
            with self.assertRaises(PipelineError):
                run_pipeline(header_only, tmp / "c.duckdb", tmp / "c")
            valid = write_raw(tmp / "valid.csv", [("E1", "U000001", "view", "2026-09-01T01:00:00Z", "app")])
            with self.assertRaises(PipelineError):
                run_pipeline(valid, tmp / "d.duckdb", tmp / "d", days=0)
            with self.assertRaises(PipelineError):
                run_pipeline(valid, tmp / "e.duckdb", tmp / "e", start_date="not-a-date")
            all_invalid = write_raw(tmp / "invalid.csv", [("E1", "bad", "view", "2026-09-01T01:00:00Z", "app")])
            with self.assertRaises(PipelineError):
                run_pipeline(all_invalid, tmp / "f.duckdb", tmp / "f")

    def test_failed_export_rolls_back_marts_and_leaves_previous_run_visible(self) -> None:
        with workdir("atomic") as tmp:
            raw = write_raw(tmp / "raw.csv", [
                ("E1", "U000001", "view", "2026-09-01T01:00:00Z", "app"),
                ("E2", "U000002", "view", "2026-09-01T02:00:00Z", "app"),
            ])
            database, out = tmp / "uba.duckdb", tmp / "out"
            first = run_pipeline(raw, database, out, start_date="2026-09-01", days=1)
            first_csv = (out / "dau_daily.csv").read_bytes()
            with patch("uba.pipeline._write_csv", side_effect=OSError("simulated disk failure")):
                with self.assertRaises(OSError):
                    run_pipeline(raw, database, out, start_date="2026-09-01", days=1)
            self.assertEqual(query(database, "SELECT COUNT(*) FROM pipeline_runs")[0][0], 1)
            self.assertEqual(query(database, "SELECT run_id FROM pipeline_runs")[0][0], first["run_id"])
            self.assertEqual(query(database, "SELECT summary_json IS NOT NULL FROM pipeline_runs")[0][0], True)
            self.assertEqual(query(database, "SELECT COUNT(*) FROM fact_events")[0][0], 2)
            self.assertEqual((out / "dau_daily.csv").read_bytes(), first_csv)
            self.assertEqual([path.name for path in out.iterdir() if path.name.startswith(".staging-")], [])


if __name__ == "__main__":
    unittest.main()
