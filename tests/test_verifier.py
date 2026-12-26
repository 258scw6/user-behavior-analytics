from __future__ import annotations

import shutil
import unittest

from tests.support import read_daily, workdir, write_raw
from uba.generator import GenerationSpec, generate_events
from uba.pipeline import run_pipeline
from uba.verifier import VerificationError, recompute_from_raw, verify_run


class IndependentVerifierTests(unittest.TestCase):
    def test_python_recalculation_agrees_with_pipeline_exports_and_database(self) -> None:
        spec = GenerationSpec(days=5, events=500, users=50, seed=17)
        with workdir("verify") as tmp:
            raw = tmp / "raw.csv"
            generated = generate_events(raw, spec)
            summary = run_pipeline(raw, tmp / "uba.duckdb", tmp / "out", start_date=spec.start_date, days=spec.days)
            report = verify_run(raw, tmp / "out", tmp / "uba.duckdb")
            self.assertEqual(report["status"], "passed", report["mismatches"])
            self.assertEqual(report["mismatches"], [])
            self.assertTrue(report["database_checked"])
            self.assertEqual(report["run_id"], summary["run_id"])
            self.assertEqual(report["input_sha256"], generated["sha256"])
            self.assertEqual(report["computed_quality"]["valid_events"], 500)
            self.assertEqual(report["computed_quality"]["raw_rows"], summary["quality"]["raw_rows"])
            self.assertTrue(all(value == "passed" for value in report["checks"].values()))
            self.assertEqual(report["expected_daily_rows"], 5)

    def test_python_rules_match_timezone_dedup_and_priority_on_handcrafted_rows(self) -> None:
        rows = [
            ("E1", "U000001", "view", "2026-08-31T16:00:00Z", "app"),
            ("E1", "U000001", "view", "2026-08-31T16:00:00Z", "app"),
            ("E2", "U000002", "view", "2026-09-01T15:59:59Z", "web"),
            ("E2", "U000003", "click", "2026-09-01T15:59:59Z", "app"),
            ("E3", "U000001", "view", "2026-09-01T16:00:00Z", "app"),
            ("E4", "robot_02", "ghost", "bad", "app"),
            ("E5", "U000004", "view", "2026-09-02T16:00:00Z", "app"),
            ("", "U000005", "view", "2026-09-01T01:00:00Z", "app"),
            ("E7", "U000006", "", "2026-09-01T01:00:00Z", "app"),
            ("E8", "U000007", "view", "", "app"),
            (" E6 ", " u000002 ", " VIEW ", "2026-09-01T01:00:00Z", " APP "),
        ]
        with workdir("verify-rules") as tmp:
            raw = write_raw(tmp / "raw.csv", rows)
            summary = run_pipeline(raw, tmp / "uba.duckdb", tmp / "out", start_date="2026-09-01", days=2)
            computed, daily = recompute_from_raw(raw, __import__("datetime").date(2026, 9, 1), 2)
            for key in ("raw_rows", "duplicate_rows_removed", "duplicate_event_ids", "conflicting_event_ids", "rejected_rows", "valid_events", "valid_users", "active_days", "reject_reason_counts"):
                self.assertEqual(computed[key], summary["quality"][key], key)
            self.assertEqual(computed["raw_rows"], 11)
            self.assertEqual(computed["valid_events"], 4)
            self.assertEqual(computed["reject_reason_counts"], {
                "missing_required": 3, "invalid_user_id": 1, "invalid_event_type": 0,
                "invalid_timestamp": 0, "out_of_window": 1,
            })
            self.assertEqual([(row["date"], row["dau"], row["event_count"]) for row in daily], [("2026-09-01", 2, 3), ("2026-09-02", 1, 1)])
            report = verify_run(raw, tmp / "out", tmp / "uba.duckdb")
            self.assertEqual(report["status"], "passed", report["mismatches"])

    def test_tampered_export_is_detected(self) -> None:
        spec = GenerationSpec(days=3, events=120, users=20, seed=4)
        with workdir("verify-tamper") as tmp:
            raw = tmp / "raw.csv"
            generate_events(raw, spec)
            run_pipeline(raw, tmp / "uba.duckdb", tmp / "out", start_date=spec.start_date, days=spec.days)
            bad = tmp / "tampered"
            shutil.copytree(tmp / "out", bad)
            daily = read_daily(bad)
            original = int(daily[0]["dau"])
            text = (bad / "dau_daily.csv").read_text(encoding="utf-8")
            lines = text.splitlines()
            fields = lines[1].split(",")
            fields[1] = str(original + 1)
            lines[1] = ",".join(fields)
            (bad / "dau_daily.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
            report = verify_run(raw, bad, tmp / "uba.duckdb")
            self.assertEqual(report["status"], "failed")
            self.assertTrue(any("dau_daily.csv" in mismatch and ".dau" in mismatch for mismatch in report["mismatches"]))
            self.assertFalse(any(mismatch.startswith("db.") for mismatch in report["mismatches"]))
            self.assertEqual(report["checks"]["duckdb_marts_match"], "passed")
            self.assertEqual(report["checks"]["row_conservation"], "passed")

    def test_missing_artifacts_raise_verification_error(self) -> None:
        with workdir("verify-missing") as tmp:
            with self.assertRaises(VerificationError):
                verify_run(tmp / "raw.csv", tmp / "no-out", None)
            raw = tmp / "raw.csv"
            raw.write_text("event_id,user_id,event_type,event_time,channel\n", encoding="utf-8")
            with self.assertRaises(VerificationError):
                recompute_from_raw(tmp / "absent.csv", __import__("datetime").date(2026, 9, 1), 2)


if __name__ == "__main__":
    unittest.main()
