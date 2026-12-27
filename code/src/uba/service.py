"""Read-only application service used by the local HTTP dashboard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb

from . import PROJECT_NAME, __version__


class WarehouseNotReady(RuntimeError):
    """Raised when the dashboard database or a completed run is unavailable."""


def _require_latest_run(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    row = con.execute(
        """
        SELECT summary_json FROM pipeline_runs
        WHERE summary_json IS NOT NULL
        ORDER BY started_at_utc DESC, run_id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None or not row[0]:
        raise WarehouseNotReady("仓库中还没有已完成的运行，请先执行 demo 或 run")
    return json.loads(row[0])


def get_dashboard_payload(database_path: str | Path) -> dict[str, Any]:
    """Return all data needed by the dashboard, read from DuckDB marts."""
    path = Path(database_path)
    if not path.is_file():
        raise WarehouseNotReady(f"数据库不存在：{path}；请先运行 python code/app.py demo")
    try:
        con = duckdb.connect(str(path), read_only=True)
    except duckdb.Error as exc:
        raise WarehouseNotReady(f"无法打开数据库：{exc}") from exc
    transaction_open = False
    try:
        # A single read transaction pins the summary and every mart query to
        # the same committed snapshot, even if a writer publishes a new run
        # between two of these SELECT statements.
        con.execute("BEGIN TRANSACTION")
        transaction_open = True
        summary = _require_latest_run(con)
        daily = [
            {
                "date": row[0].isoformat(),
                "dau": int(row[1]),
                "event_count": int(row[2]),
                "events_per_active_user": float(row[3]),
            }
            for row in con.execute(
                """
                SELECT date, dau, event_count, events_per_active_user
                FROM daily_active_users ORDER BY date
                """
            ).fetchall()
        ]
        daily_event_types = [
            {
                "date": row[0].isoformat(),
                "event_type": row[1],
                "event_count": int(row[2]),
                "active_users": int(row[3]),
            }
            for row in con.execute(
                """
                SELECT date, event_type, event_count, active_users
                FROM daily_event_types ORDER BY date, event_type
                """
            ).fetchall()
        ]
        daily_channels = [
            {
                "date": row[0].isoformat(),
                "channel": row[1],
                "event_count": int(row[2]),
                "active_users": int(row[3]),
            }
            for row in con.execute(
                """
                SELECT date, channel, event_count, active_users
                FROM daily_channels ORDER BY date, channel
                """
            ).fetchall()
        ]
        daily_hourly = [
            {
                "date": row[0].isoformat(),
                "hour": int(row[1]),
                "event_count": int(row[2]),
            }
            for row in con.execute(
                "SELECT date, hour, event_count FROM daily_hourly ORDER BY date, hour"
            ).fetchall()
        ]
        quality = summary.get("quality", {})
        meta = {
            "project": PROJECT_NAME,
            "version": summary.get("tool_version", __version__),
            "run_id": summary.get("run_id"),
            "status": summary.get("status"),
            "finished_at_utc": summary.get("finished_at_utc"),
            "duration_ms": summary.get("duration_ms"),
            "analysis_start": quality.get("analysis_start"),
            "analysis_end": quality.get("analysis_end"),
            "timezone": quality.get("timezone", "Asia/Shanghai"),
            "raw_rows": quality.get("raw_rows"),
            "valid_events": quality.get("valid_events"),
            "valid_users": quality.get("valid_users"),
            "active_days": quality.get("active_days"),
            "source_sha256": summary.get("input", {}).get("sha256"),
            "python": summary.get("environment", {}).get("python"),
            "duckdb": summary.get("environment", {}).get("duckdb"),
        }
        if not daily:
            raise WarehouseNotReady("仓库的日活结果为空")
        return {
            "meta": meta,
            "quality": quality,
            "daily": daily,
            "daily_event_types": daily_event_types,
            "daily_channels": daily_channels,
            "daily_hourly": daily_hourly,
        }
    finally:
        if transaction_open:
            try:
                con.execute("ROLLBACK")
            except duckdb.Error:
                pass
        con.close()


def get_health(database_path: str | Path) -> dict[str, Any]:
    """Cheap health check that also proves the latest run is queryable."""
    payload = get_dashboard_payload(database_path)
    return {
        "status": "ok",
        "service": "uba-dashboard",
        "version": __version__,
        "run_id": payload["meta"]["run_id"],
        "days": len(payload["daily"]),
    }
