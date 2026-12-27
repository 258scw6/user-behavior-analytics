#!/usr/bin/env python3
"""Reproducible local scaling benchmark for the batch pipeline.

Usage (from project root):
    .venv\\Scripts\\python.exe code\\scripts\\benchmark.py

It generates synthetic raw CSV files at several scales, runs the complete ETL
several times, and times the independent pure-Python verifier for comparison.
All timing numbers are measured locally at runtime; nothing is hard-coded.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CODE_ROOT = Path(__file__).resolve().parents[1]
ROOT = CODE_ROOT.parent
sys.path.insert(0, str(CODE_ROOT / "src"))

import duckdb  # noqa: E402

from uba.generator import GenerationSpec, generate_events  # noqa: E402
from uba.pipeline import run_pipeline  # noqa: E402
from uba.verifier import verify_run  # noqa: E402


def _mb(path: Path) -> float:
    return round(path.stat().st_size / (1024 * 1024), 2)


def _markdown(results: dict[str, Any]) -> str:
    lines = [
        "# 本地规模实测结果",
        "",
        f"- 运行时间：{results['measured_at_local']}",
        f"- 环境：{results['environment']['description']}",
        f"- 软件：Python {results['environment']['python']}，DuckDB {results['environment']['duckdb']}，{results['environment']['platform']}",
        f"- 数据参数：{results['dataset']['days']} 个自然日，{results['dataset']['users_in_pool']:,} 个合成用户，seed={results['dataset']['seed']}；默认注入比例（重复 4%，五类异常合计约 3.4%）",
        f"- 每档规模完整 ETL 重复 {results['repeat']} 次；吞吐量按原始行数 ÷ 实测耗时计算。",
        "",
        "| 基础有效事件 | 原始 CSV 行数 | 原始 CSV MB | DuckDB MB | ETL 中位耗时 (s) | 三次实测 (s) | 原始行/秒（中位） | 有效事件/秒（中位） | 纯 Python 独立复核 (s) | 复核结论 |",
        "|---:|---:|---:|---:|---:|---|---:|---:|---:|---|",
    ]
    for row in results["sizes"]:
        timings = " / ".join(f"{value:.3f}" for value in row["etl_seconds"])
        lines.append(
            f"| {row['base_events']:,} | {row['raw_rows']:,} | {row['raw_mb']:.2f} | {row['database_mb']:.2f} | "
            f"{row['etl_median_seconds']:.3f} | {timings} | {row['raw_rows_per_second_median']:,.0f} | "
            f"{row['valid_events_per_second_median']:,.0f} | {row['python_verify_seconds']:.3f} | {row['verification_status']} |"
        )
    lines += [
        "",
        "说明：耗时包含读取原始 CSV、建表、规范化、去重、分类拒绝、聚合、写出 CSV/JSON 以及提交运行记录；不含合成 CSV 的生成时间。",
        "同一档位的重复运行复用本地数据库与操作系统文件缓存，因此是热缓存重复测量；不同档位使用相同参数与种子。",
        "纯 Python 独立复核是标准库逐行重算路径，用于交叉核对而非在线生产路径。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local synthetic scaling benchmark")
    parser.add_argument("--sizes", nargs="+", type=int, default=[100_000, 500_000, 1_000_000])
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--start-date", default="2026-10-12")
    parser.add_argument("--days", type=int, default=12)
    parser.add_argument("--users", type=int, default=8000)
    parser.add_argument("--seed", type=int, default=20261012)
    parser.add_argument("--work-dir", default=str(ROOT / "data" / "benchmarks"))
    parser.add_argument("--result-dir", default=str(ROOT / "docs" / "evidence"))
    args = parser.parse_args()
    if args.repeat < 1 or any(size < 1 for size in args.sizes):
        parser.error("sizes 与 repeat 必须为正整数")

    work = Path(args.work_dir)
    result_dir = Path(args.result_dir)
    work.mkdir(parents=True, exist_ok=True)
    result_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = work / "raw"
    raw_dir.mkdir(exist_ok=True)
    db_dir = work / "warehouse"
    db_dir.mkdir(exist_ok=True)
    out_dir = work / "output"
    out_dir.mkdir(exist_ok=True)

    results: dict[str, Any] = {
        "schema_version": 1,
        "measured_at_local": datetime.now().astimezone().isoformat(timespec="seconds"),
        "measurement": "wall_clock_seconds_from_python_perf_counter",
        "repeat": args.repeat,
        "dataset": {"days": args.days, "users_in_pool": args.users, "seed": args.seed, "start_date": args.start_date, "rates": "GenerationSpec defaults"},
        "environment": {
            "python": platform.python_version(),
            "duckdb": duckdb.__version__,
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "description": os.environ.get("UBA_BENCH_ENV", "见 docs/evidence/environment.txt"),
        },
        "sizes": [],
    }

    for size in args.sizes:
        spec = GenerationSpec(start_date=__import__("datetime").date.fromisoformat(args.start_date), days=args.days, events=size, users=args.users, seed=args.seed)
        raw = raw_dir / f"raw_{size}.csv"
        manifest_path = raw_dir / f"raw_{size}.manifest.json"
        print(f"[generate] {size:,} base events ...", flush=True)
        started = time.perf_counter()
        manifest = generate_events(raw, spec, manifest_path)
        generate_seconds = round(time.perf_counter() - started, 3)
        print(f"  raw_rows={manifest['raw_rows']:,} raw_mb={_mb(raw):.2f} generation={generate_seconds:.3f}s", flush=True)

        database = db_dir / f"uba_{size}.duckdb"
        target_out = out_dir / f"out_{size}"
        etl_seconds: list[float] = []
        last_summary: dict[str, Any] | None = None
        print(f"[etl] {size:,} x {args.repeat} ...", flush=True)
        for repeat_index in range(1, args.repeat + 1):
            started = time.perf_counter()
            summary = run_pipeline(raw, database, target_out, start_date=spec.start_date, days=spec.days)
            wall_seconds = time.perf_counter() - started
            last_summary = summary
            etl_seconds.append(round(wall_seconds, 3))
            print(f"  run {repeat_index}/{args.repeat}: {wall_seconds:.3f}s (pipeline-reported {summary['duration_ms'] / 1000:.3f}s)", flush=True)
        assert last_summary is not None

        print(f"[verify] independent pure-Python recalculation ...", flush=True)
        started = time.perf_counter()
        verification = verify_run(raw, target_out, database)
        verify_seconds = round(time.perf_counter() - started, 3)
        print(f"  verification={verification['status']} in {verify_seconds:.3f}s", flush=True)

        ordered = sorted(etl_seconds)
        middle = ordered[len(ordered) // 2] if len(ordered) % 2 == 1 else (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2
        raw_rows = manifest["raw_rows"]
        valid = last_summary["quality"]["valid_events"]
        row = {
            "base_events": size,
            "raw_rows": raw_rows,
            "raw_mb": _mb(raw),
            "database_mb": _mb(database),
            "generate_seconds": generate_seconds,
            "etl_seconds": etl_seconds,
            "etl_median_seconds": round(middle, 3),
            "raw_rows_per_second_median": round(raw_rows / middle),
            "valid_events_per_second_median": round(valid / middle),
            "raw_rows_per_second_each": [round(raw_rows / value) for value in etl_seconds],
            "pipeline_reported_last_ms": last_summary["duration_ms"],
            "python_verify_seconds": verify_seconds,
            "verification_status": verification["status"],
            "verification_mismatches": len(verification["mismatches"]),
            "quality": last_summary["quality"],
            "raw_sha256": manifest["sha256"],
        }
        results["sizes"].append(row)
        (result_dir / "benchmark_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (result_dir / "benchmark_table.md").write_text(_markdown(results), encoding="utf-8")
        print(f"  median={middle:.3f}s raw_rows/s={raw_rows / middle:,.0f}", flush=True)

    print("DONE")
    print(f"JSON: {result_dir / 'benchmark_results.json'}")
    print(f"MD  : {result_dir / 'benchmark_table.md'}")
    return 0 if all(row["verification_status"] == "passed" for row in results["sizes"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())
