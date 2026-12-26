from __future__ import annotations

import contextlib
import io
import unittest

from tests.support import read_json, workdir
from uba import __version__
from uba.cli import main


class CliTests(unittest.TestCase):
    def invoke(self, args: list[str]):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    def test_demo_generate_and_run_work_from_cli(self) -> None:
        with workdir("cli") as tmp:
            raw = tmp / "raw.csv"
            database = tmp / "uba.duckdb"
            out = tmp / "out"
            code, stdout, stderr = self.invoke([
                "demo", "--raw", str(raw), "--database", str(database), "--output-dir", str(out),
                "--events", "300", "--users", "30", "--days", "3", "--seed", "11",
            ])
            self.assertEqual(code, 0, stderr)
            self.assertIn("原始行数", stdout)
            self.assertIn("有效事件", stdout)
            self.assertTrue(raw.is_file())
            self.assertTrue((tmp / "raw.manifest.json").is_file())
            for name in ("dau_daily.csv", "data_quality.json", "run_summary.json", "rejected_events.csv"):
                self.assertTrue((out / name).is_file(), name)
            summary = read_json(out / "run_summary.json")
            self.assertEqual(summary["status"], "success")
            self.assertEqual(summary["quality"]["valid_events"], 300)
            again = self.invoke([
                "run", "--input", str(raw), "--database", str(database), "--output-dir", str(out),
                "--days", "3",
            ])
            self.assertEqual(again[0], 0, again[2])
            self.assertIn("运行 ID", again[1])

    def test_generate_is_deterministic_and_manifest_is_written(self) -> None:
        with workdir("cli-gen") as tmp:
            first, second = tmp / "first.csv", tmp / "second.csv"
            for path in (first, second):
                code, stdout, stderr = self.invoke([
                    "generate", "--output", str(path), "--events", "120", "--users", "20", "--days", "2", "--seed", "5",
                ])
                self.assertEqual(code, 0, stderr)
                self.assertIn("SHA-256", stdout)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(read_json(tmp / "first.manifest.json")["raw_rows"], read_json(tmp / "second.manifest.json")["raw_rows"])

    def test_errors_return_nonzero_with_actionable_messages(self) -> None:
        with workdir("cli-errors") as tmp:
            code, _, err = self.invoke(["generate", "--output", str(tmp / "x.csv"), "--events", "0"])
            self.assertEqual(code, 1)
            self.assertIn("events", err)
            code, _, err = self.invoke(["run", "--input", str(tmp / "missing.csv"), "--database", str(tmp / "x.duckdb"), "--output-dir", str(tmp / "out")])
            self.assertEqual(code, 1)
            self.assertIn("不存在", err)
            code, _, err = self.invoke(["serve", "--database", str(tmp / "missing.duckdb"), "--port", "0"])
            self.assertEqual(code, 1)
            self.assertIn("demo", err)

    def test_version_string(self) -> None:
        self.assertEqual(__version__, "1.0.0")


if __name__ == "__main__":
    unittest.main()
