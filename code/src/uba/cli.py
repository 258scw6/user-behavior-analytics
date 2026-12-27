"""Command-line interface for generation, batch processing, and dashboard."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, Sequence

import duckdb

from . import PROJECT_NAME, __version__
from .generator import GenerationSpec, GeneratorError, generate_events
from .pipeline import PipelineError, run_pipeline
from .server import create_server
from .service import WarehouseNotReady, get_health
from .verifier import VerificationError, verify_run

CODE_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = CODE_ROOT.parent
DEFAULT_DATABASE = PROJECT_ROOT / "data" / "warehouse" / "uba.duckdb"
DEFAULT_SAMPLE = PROJECT_ROOT / "data" / "sample" / "sample_events.csv"


def _add_rate_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--duplicate-rate", type=float, default=0.04, help="完全重复记录注入比例（默认 0.04）")
    parser.add_argument("--missing-event-rate", type=float, default=0.002, help="event_id 缺失比例（默认 0.002）")
    parser.add_argument("--missing-user-rate", type=float, default=0.008, help="user_id 缺失比例（默认 0.008）")
    parser.add_argument("--invalid-user-rate", type=float, default=0.004, help="非法用户编号比例（默认 0.004）")
    parser.add_argument("--invalid-event-type-rate", type=float, default=0.007, help="未知事件类型比例（默认 0.007）")
    parser.add_argument("--invalid-time-rate", type=float, default=0.009, help="非法时间戳比例（默认 0.009）")
    parser.add_argument("--out-of-window-rate", type=float, default=0.004, help="窗口外记录比例（默认 0.004）")


def _spec_from_args(args: argparse.Namespace) -> GenerationSpec:
    try:
        start = date.fromisoformat(args.start_date)
    except ValueError as exc:
        raise GeneratorError("start_date 必须为 YYYY-MM-DD") from exc
    return GenerationSpec(
        start_date=start,
        days=args.days,
        events=args.events,
        users=args.users,
        seed=args.seed,
        duplicate_rate=args.duplicate_rate,
        missing_event_rate=args.missing_event_rate,
        missing_user_rate=args.missing_user_rate,
        invalid_user_rate=args.invalid_user_rate,
        invalid_event_type_rate=args.invalid_event_type_rate,
        invalid_time_rate=args.invalid_time_rate,
        out_of_window_rate=args.out_of_window_rate,
    )


def _print_generation(report: dict[str, Any]) -> None:
    print(f"  合成 CSV : {report['file_name']}")
    print(f"  原始行数 : {report['raw_rows']:,}（其中完全重复 {report['injected']['duplicate_rows']:,} 行）")
    print(f"  SHA-256  : {report['sha256']}")
    print(f"  Seed     : {report['seed']}    窗口: {report['start_date']} 起 {report['days']} 天")


def _print_summary(summary: dict[str, Any]) -> None:
    quality = summary["quality"]
    print("=" * 66)
    print(f"{summary['project']}  v{summary['tool_version']}")
    print("=" * 66)
    print(f"运行 ID       : {summary['run_id']}")
    print(f"原始记录      : {quality['raw_rows']:,}")
    print(f"去重删除      : {quality['duplicate_rows_removed']:,} 行（重复/冲突 ID {quality['duplicate_event_ids']:,} 个，其中冲突 {quality['conflicting_event_ids']:,} 个）")
    for reason in ("missing_required", "invalid_user_id", "invalid_event_type", "invalid_timestamp", "out_of_window"):
        print(f"  拒绝-{reason:<19}: {quality['reject_reason_counts'][reason]:,}")
    print(f"拒绝合计      : {quality['rejected_rows']:,}")
    print(f"有效事件      : {quality['valid_events']:,}")
    print(f"覆盖用户      : {quality['valid_users']:,}")
    print(f"活跃自然日    : {quality['active_days']}（{quality['analysis_start']} 至 {quality['analysis_end']}，{quality['timezone']}）")
    print(f"数据有效率    : {quality['valid_rate_percent']}%")
    print(f"处理耗时      : {summary['duration_ms'] / 1000:.3f} 秒")
    print(f"日活 CSV      : {summary['outputs']['dau_csv']}")
    print(f"质量报告      : {summary['outputs']['quality_json']}")
    print(f"运行摘要      : {summary['outputs']['summary_json']}")
    print("-" * 66)
    print("下一步：python code/app.py serve    然后打开 http://127.0.0.1:8000")


def _cmd_generate(args: argparse.Namespace) -> int:
    spec = _spec_from_args(args)
    output = Path(args.output)
    manifest = Path(args.manifest) if args.manifest else output.with_name(output.stem + ".manifest.json")
    report = generate_events(output, spec, manifest)
    print("[完成] 已生成可复现的合成行为日志")
    _print_generation(report)
    print(f"  清单     : {manifest}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    summary = run_pipeline(
        args.input,
        args.database,
        args.output_dir,
        start_date=args.start_date,
        days=args.days,
        export_rejected=not args.no_rejected_export,
    )
    _print_summary(summary)
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    spec = _spec_from_args(args)
    raw = Path(args.raw)
    manifest = raw.with_name(raw.stem + ".manifest.json")
    print("[1/2] 生成合成原始日志 ...")
    report = generate_events(raw, spec, manifest)
    _print_generation(report)
    print("[2/2] 执行清洗、去重、聚合并导出 ...")
    summary = run_pipeline(
        raw,
        args.database,
        args.output_dir,
        start_date=spec.start_date,
        days=spec.days,
    )
    _print_summary(summary)
    print(f"数据仓库      : {args.database}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    try:
        health = get_health(args.database)
    except WarehouseNotReady as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    server = create_server(args.host, args.port, args.database, verbose=args.verbose)
    host, port = server.server_address[:2]
    print(f"{PROJECT_NAME} v{__version__}")
    print(f"本地驾驶舱: http://{host}:{port}/")
    print(f"健康检查  : http://{host}:{port}/api/health")
    print(f"当前运行  : {health['run_id']}（{health['days']} 个自然日）")
    print("按 Ctrl+C 停止服务。")
    sys.stdout.flush()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        server.server_close()
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    database = None if args.no_database_check else args.database
    report = verify_run(args.input, args.output_dir, database)
    report_path = Path(args.output_dir) / "verification_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    computed = report["computed_quality"]
    print("=" * 66)
    print("独立复核：标准库 Python 重新扫描原始 CSV（不读取事实表来推指标）")
    print("=" * 66)
    print(f"结论          : {'通过' if report['status'] == 'passed' else '未通过'}")
    print(f"复核运行      : {report['run_id']}")
    print(f"原始记录      : {computed['raw_rows']:,}")
    print(f"重复删除      : {computed['duplicate_rows_removed']:,}")
    print(f"规则拒绝      : {computed['rejected_rows']:,}")
    print(f"有效事件      : {computed['valid_events']:,}")
    print(f"有效用户      : {computed['valid_users']:,}")
    print(f"活跃自然日    : {computed['active_days']}")
    print(f"DuckDB 对照   : {'已核对' if report['database_checked'] else '未执行'}")
    for name, value in report["checks"].items():
        print(f"  {name:<35}: {value}")
    if report["mismatches"]:
        print("差异：")
        for mismatch in report["mismatches"]:
            print("  -", mismatch)
    print(f"复核报告      : {report_path}")
    return 0 if report["status"] == "passed" else 1


def _cmd_test(_args: argparse.Namespace) -> int:
    env = os.environ.copy()
    src = str(CODE_ROOT / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    env["UBA_TEST_MODE"] = "1"
    print("执行: python -m unittest discover -s tests -t . -v")
    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"],
        cwd=CODE_ROOT,
        env=env,
        check=False,
    )
    return completed.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="code/app.py",
        description=f"{PROJECT_NAME} v{__version__} — 合成日志 → DuckDB 数仓 → 本地驾驶舱",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "常用流程:\n"
            "  python code/app.py demo      # 生成合成数据并完整跑通\n"
            "  python code/app.py serve     # 打开本地可视化驾驶舱\n"
            "  python code/app.py test      # 运行全部自动化测试"
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    gen = sub.add_parser("generate", help="生成可复现的合成原始 CSV")
    gen.add_argument("--output", default=str(PROJECT_ROOT / "data" / "generated" / "demo_events.csv"))
    gen.add_argument("--manifest", default=None, help="生成清单路径（默认与 CSV 同目录）")
    gen.add_argument("--start-date", default="2026-10-12")
    gen.add_argument("--days", type=int, default=12)
    gen.add_argument("--events", type=int, default=200_000, help="有效基础事件数（注入前）")
    gen.add_argument("--users", type=int, default=8_000)
    gen.add_argument("--seed", type=int, default=20261012)
    _add_rate_options(gen)
    gen.set_defaults(func=_cmd_generate)

    run = sub.add_parser("run", help="对现有 CSV 执行完整批处理")
    run.add_argument("--input", default=str(DEFAULT_SAMPLE))
    run.add_argument("--database", default=str(DEFAULT_DATABASE))
    run.add_argument("--output-dir", default=str(PROJECT_ROOT / "data" / "output"))
    run.add_argument("--start-date", default="2026-10-12")
    run.add_argument("--days", type=int, default=12)
    run.add_argument("--no-rejected-export", action="store_true", help="不导出拒绝明细 CSV（数据库仍保留）")
    run.set_defaults(func=_cmd_run)

    demo = sub.add_parser("demo", help="一键生成合成数据并执行全链路")
    demo.add_argument("--raw", default=str(PROJECT_ROOT / "data" / "demo" / "raw_events.csv"))
    demo.add_argument("--database", default=str(DEFAULT_DATABASE))
    demo.add_argument("--output-dir", default=str(PROJECT_ROOT / "data" / "output" / "demo"))
    demo.add_argument("--start-date", default="2026-10-12")
    demo.add_argument("--days", type=int, default=12)
    demo.add_argument("--events", type=int, default=1_000_000, help="有效基础事件数（注入前，默认 100 万）")
    demo.add_argument("--users", type=int, default=8_000)
    demo.add_argument("--seed", type=int, default=20261012)
    _add_rate_options(demo)
    demo.set_defaults(func=_cmd_demo)

    serve = sub.add_parser("serve", help="启动本地离线 Web 驾驶舱")
    serve.add_argument("--host", default="127.0.0.1", help="默认仅本机可访问")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--database", default=str(DEFAULT_DATABASE))
    serve.add_argument("--verbose", action="store_true", help="输出每条 HTTP 访问日志")
    serve.set_defaults(func=_cmd_serve)

    verify = sub.add_parser("verify", help="用独立 Python 逻辑重算并核对导出产物与数仓")
    verify.add_argument("--input", default=str(PROJECT_ROOT / "data" / "demo" / "raw_events.csv"))
    verify.add_argument("--output-dir", default=str(PROJECT_ROOT / "data" / "output" / "demo"))
    verify.add_argument("--database", default=str(DEFAULT_DATABASE))
    verify.add_argument("--no-database-check", action="store_true", help="只核对原始 CSV 与导出物，不读取 DuckDB")
    verify.set_defaults(func=_cmd_verify)

    test = sub.add_parser("test", help="运行 unittest 自动化测试")
    test.set_defaults(func=_cmd_test)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (GeneratorError, PipelineError, WarehouseNotReady, VerificationError, OSError, duckdb.Error) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
