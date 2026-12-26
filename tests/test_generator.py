from __future__ import annotations

import csv
import unittest
from collections import Counter
from datetime import date

from tests.support import read_json, sha256, workdir
from uba.generator import GenerationSpec, GeneratorError, INVALID_TIMES, RAW_COLUMNS, generate_events


class GeneratorTests(unittest.TestCase):
    def test_same_seed_is_byte_for_byte_reproducible(self) -> None:
        spec = GenerationSpec(
            start_date=date(2026, 9, 1), days=7, events=2000, users=300, seed=20261012
        )
        with workdir("repeat") as tmp:
            first, second = tmp / "a.csv", tmp / "b.csv"
            manifest_a = generate_events(first, spec, tmp / "a.manifest.json")
            manifest_b = generate_events(second, spec, tmp / "b.manifest.json")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(manifest_a["sha256"], manifest_b["sha256"])
            self.assertEqual(manifest_a["sha256"], sha256(first))
            self.assertEqual(manifest_a["raw_rows"], manifest_b["raw_rows"])
            self.assertEqual(read_json(tmp / "a.manifest.json")["raw_rows"], manifest_a["raw_rows"])

    def test_injected_counts_are_exact_and_observable_in_csv(self) -> None:
        spec = GenerationSpec(
            start_date=date(2026, 9, 1),
            days=5,
            events=4000,
            users=250,
            seed=7,
        )
        with workdir("counts") as tmp:
            path = tmp / "events.csv"
            report = generate_events(path, spec)
            with path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(reader.fieldnames, list(RAW_COLUMNS))
                rows = list(reader)
            self.assertEqual(len(rows), report["raw_rows"])
            self.assertEqual(len(rows), spec.events + report["injected"]["duplicate_rows"] + sum(
                count for key, count in report["injected"].items() if key != "duplicate_rows"
            ))
            ids = Counter(row["event_id"] for row in rows if row["event_id"])
            self.assertEqual(sum(count - 1 for count in ids.values()), report["injected"]["duplicate_rows"])
            self.assertEqual(sum(1 for row in rows if not row["event_id"]), report["injected"]["missing_event_id"])
            self.assertEqual(sum(1 for row in rows if not row["user_id"]), report["injected"]["missing_user_id"])
            self.assertEqual(sum(1 for row in rows if row["event_type"] == "ghost_event" or row["event_type"] == "unknown_action"), report["injected"]["invalid_event_type"])
            self.assertEqual(sum(1 for row in rows if row["event_time"] in INVALID_TIMES), report["injected"]["invalid_timestamp"])

    def test_different_seed_changes_payload(self) -> None:
        with workdir("seed") as tmp:
            a = generate_events(tmp / "a.csv", GenerationSpec(events=150, users=30, seed=1))
            b = generate_events(tmp / "b.csv", GenerationSpec(events=150, users=30, seed=2))
            self.assertNotEqual(a["sha256"], b["sha256"])

    def test_zero_injection_rates_gives_only_clean_unique_base_events(self) -> None:
        spec = GenerationSpec(
            days=2, events=25, users=10, seed=3, duplicate_rate=0,
            missing_event_rate=0, missing_user_rate=0, invalid_user_rate=0,
            invalid_event_type_rate=0, invalid_time_rate=0, out_of_window_rate=0,
        )
        with workdir("clean") as tmp:
            path = tmp / "clean.csv"
            report = generate_events(path, spec)
            self.assertEqual(report["raw_rows"], 25)
            self.assertEqual(report["injected"]["duplicate_rows"], 0)
            self.assertEqual(len(set(report["expected"]["rejection_reasons"].values())), 1)
            with path.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len({row["event_id"] for row in rows}), 25)
            self.assertTrue(all(row["user_id"].startswith("U") for row in rows))

    def test_invalid_parameters_raise_generator_error(self) -> None:
        for spec in (
            GenerationSpec(events=0),
            GenerationSpec(days=0),
            GenerationSpec(users=0),
            GenerationSpec(duplicate_rate=-0.1),
            GenerationSpec(duplicate_rate=0.8, missing_user_rate=0.3),
        ):
            with self.subTest(spec=spec):
                with self.assertRaises(GeneratorError):
                    spec.validate()


if __name__ == "__main__":
    unittest.main()
