"""Local batch ETL: raw CSV → quality gates → DuckDB marts → auditable files."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import shutil
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import duckdb

from . import PROJECT_NAME, __version__
from .generator import EVENT_TYPES, RAW_COLUMNS

TIMEZONE_NAME = "Asia/Shanghai"
DEFAULT_START_DATE = date(2026, 10, 12)
DEFAULT_DAYS = 12

REJECTION_REASONS = (
    ("missing_required", "必填字段缺失"),
    ("invalid_user_id", "用户编号不合法"),
    ("invalid_event_type", "事件类型不合法"),
    ("invalid_timestamp", "时间戳不合法"),
    ("out_of_window", "超出观察窗口"),
)
REJECTION_LABELS = dict(REJECTION_REASONS)

ISO_INSTANT_REGEX = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$"
)


class PipelineError(RuntimeError):
    """Raised for invalid input or a failed pipeline invariant."""


class InputFormatError(PipelineError):
    """Raised when the input CSV cannot satisfy the raw schema."""


def _utc_now() -> datetime:
    """Naive UTC timestamp for storage in a TIMESTAMP column."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_input(input_path: str | Path) -> Path:
    """Check file presence, UTF-8 header, and required raw columns."""
    path = Path(input_path)
    if not path.is_file():
        raise PipelineError(f"输入 CSV 不存在：{path}")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, None)
    except UnicodeDecodeError as exc:
        raise InputFormatError("输入文件不是有效的 UTF-8 文本") from exc
    except csv.Error as exc:
        raise InputFormatError(f"CSV 表头解析失败：{exc}") from exc
    if header is None:
        raise InputFormatError("输入文件为空，缺少表头")
    normalized = [name.strip() for name in header]
    missing = [name for name in RAW_COLUMNS if name not in normalized]
    if missing:
        raise InputFormatError(
            "输入 CSV 缺少必需列：" + ", ".join(missing) + "；要求列为 " + ", ".join(RAW_COLUMNS)
        )
    return path


def _write_csv(path: Path, header: list[str], rows: list[tuple[Any, ...]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def _create_marts(con: duckdb.DuckDBPyConnection, start: date, days: int) -> None:
    """Build all audited tables inside the caller's open transaction."""
    end = start + timedelta(days=days - 1)

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS pipeline_runs (
            run_id VARCHAR PRIMARY KEY,
            started_at_utc TIMESTAMP,
            finished_at_utc TIMESTAMP,
            duration_ms DOUBLE,
            tool_version VARCHAR,
            python_version VARCHAR,
            source_file VARCHAR,
            source_sha256 VARCHAR,
            analysis_start DATE,
            analysis_end DATE,
            timezone_name VARCHAR,
            raw_rows BIGINT,
            duplicate_rows_removed BIGINT,
            rejected_rows BIGINT,
            valid_events BIGINT,
            valid_users BIGINT,
            active_days BIGINT,
            summary_json VARCHAR
        )
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE stg_normalized AS
        SELECT
            CAST(_row_no AS BIGINT) AS _row_no,
            NULLIF(trim(event_id), '') AS event_id,
            NULLIF(upper(trim(user_id)), '') AS user_id,
            NULLIF(lower(trim(event_type)), '') AS event_type,
            NULLIF(trim(event_time), '') AS event_time_text,
            CASE
                WHEN lower(trim(COALESCE(channel, ''))) IN ('app', 'web', 'mini_program')
                    THEN lower(trim(channel))
                ELSE 'unknown'
            END AS channel,
            TRY_CAST(NULLIF(trim(event_time), '') AS TIMESTAMPTZ) AS event_ts_utc
        FROM raw_events
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE stg_ranked AS
        SELECT
            *,
            CASE
                WHEN event_id IS NULL THEN 1
                ELSE ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY _row_no)
            END AS _id_rank
        FROM stg_normalized
        """
    )

    event_types_sql = ", ".join(f"'{event_type}'" for event_type in EVENT_TYPES)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE stg_classified AS
        WITH with_local AS (
            SELECT
                *,
                timezone('{TIMEZONE_NAME}', event_ts_utc) AS local_ts
            FROM stg_ranked
        )
        SELECT
            *,
            CASE WHEN local_ts IS NULL THEN NULL ELSE CAST(local_ts AS DATE) END AS event_date,
            CASE WHEN local_ts IS NULL THEN NULL ELSE CAST(EXTRACT(hour FROM local_ts) AS INTEGER) END AS event_hour,
            CASE
                WHEN event_id IS NULL OR user_id IS NULL OR event_type IS NULL OR event_time_text IS NULL
                    THEN 'missing_required'
                WHEN NOT regexp_matches(user_id, '^U[0-9]{{6}}$') THEN 'invalid_user_id'
                WHEN event_type IS NULL OR event_type NOT IN ({event_types_sql}) THEN 'invalid_event_type'
                WHEN event_time_text IS NULL
                     OR event_ts_utc IS NULL
                     OR NOT regexp_matches(event_time_text, '{ISO_INSTANT_REGEX}')
                    THEN 'invalid_timestamp'
                WHEN event_date < DATE '{start.isoformat()}' OR event_date > DATE '{end.isoformat()}'
                    THEN 'out_of_window'
                ELSE NULL
            END AS reject_reason
        FROM with_local
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE fact_events AS
        SELECT
            _row_no AS source_row_no,
            event_id,
            user_id,
            event_type,
            CAST(timezone('UTC', event_ts_utc) AS TIMESTAMP) AS event_time_utc,
            event_date,
            event_hour,
            channel
        FROM stg_classified
        WHERE _id_rank = 1 AND reject_reason IS NULL
        ORDER BY _row_no
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE rejected_events AS
        SELECT
            _row_no AS source_row_no,
            event_id,
            user_id,
            event_type,
            event_time_text AS event_time,
            event_ts_utc,
            channel,
            reject_reason
        FROM stg_classified
        WHERE _id_rank = 1 AND reject_reason IS NOT NULL
        ORDER BY _row_no
        """
    )

    con.execute(
        f"""
        CREATE OR REPLACE TABLE daily_active_users AS
        WITH dates AS (
            SELECT CAST(DATE '{start.isoformat()}' + CAST(i AS INTEGER) AS DATE) AS date
            FROM range({days}) AS t(i)
        ),
        agg AS (
            SELECT event_date AS date, COUNT(DISTINCT user_id) AS dau, COUNT(*) AS event_count
            FROM fact_events
            GROUP BY event_date
        )
        SELECT
            dates.date AS date,
            CAST(COALESCE(agg.dau, 0) AS BIGINT) AS dau,
            CAST(COALESCE(agg.event_count, 0) AS BIGINT) AS event_count,
            CASE
                WHEN COALESCE(agg.dau, 0) = 0 THEN 0.0
                ELSE ROUND(CAST(agg.event_count AS DOUBLE) / agg.dau, 2)
            END AS events_per_active_user
        FROM dates
        LEFT JOIN agg ON dates.date = agg.date
        ORDER BY dates.date
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE daily_event_types AS
        SELECT
            event_date AS date,
            event_type,
            CAST(COUNT(*) AS BIGINT) AS event_count,
            CAST(COUNT(DISTINCT user_id) AS BIGINT) AS active_users
        FROM fact_events
        GROUP BY event_date, event_type
        ORDER BY event_date, event_type
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE daily_channels AS
        SELECT
            event_date AS date,
            channel,
            CAST(COUNT(*) AS BIGINT) AS event_count,
            CAST(COUNT(DISTINCT user_id) AS BIGINT) AS active_users
        FROM fact_events
        GROUP BY event_date, channel
        ORDER BY event_date, channel
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE daily_hourly AS
        SELECT
            event_date AS date,
            event_hour AS hour,
            CAST(COUNT(*) AS BIGINT) AS event_count
        FROM fact_events
        GROUP BY event_date, event_hour
        ORDER BY event_date, event_hour
        """
    )


def run_pipeline(
    input_path: str | Path,
    database_path: str | Path,
    output_dir: str | Path,
    *,
    start_date: date | str = DEFAULT_START_DATE,
    days: int = DEFAULT_DAYS,
    export_rejected: bool = True,
) -> dict[str, Any]:
    """Run the complete local pipeline and return the JSON-safe run summary."""
    source = validate_input(input_path)
    if isinstance(start_date, str):
        try:
            start = date.fromisoformat(start_date)
        except ValueError as exc:
            raise PipelineError("start_date 必须为 YYYY-MM-DD") from exc
    else:
        start = start_date
    if not isinstance(days, int) or days < 1 or days > 3660:
        raise PipelineError("days 必须为 1..3660 的整数")
    end = start + timedelta(days=days - 1)

    db_path = Path(database_path)
    out = Path(output_dir)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    staging = out / f".staging-{uuid.uuid4().hex[:8]}"
    staging.mkdir(parents=True, exist_ok=False)

    started_at = _utc_now()
    started_perf = time.perf_counter()
    run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    source_sha = _sha256_file(source)
    con = duckdb.connect(str(db_path))
    transaction_open = False
    try:
        con.execute("SET TimeZone = 'UTC'")
        con.execute("BEGIN TRANSACTION")
        transaction_open = True

        # WITH ORDINALITY gives a native 1-based position in the CSV scan. Keeping
        # all columns as text avoids lossy inference before validation.
        con.execute(
            """
            CREATE OR REPLACE TABLE raw_events AS
            SELECT
                CAST(ordinality AS BIGINT) AS _row_no,
                CAST(event_id AS VARCHAR) AS event_id,
                CAST(user_id AS VARCHAR) AS user_id,
                CAST(event_type AS VARCHAR) AS event_type,
                CAST(event_time AS VARCHAR) AS event_time,
                CAST(channel AS VARCHAR) AS channel
            FROM read_csv(
                ?,
                header = true,
                all_varchar = true,
                parallel = false,
                nullstr = ''
            )
            WITH ORDINALITY
            """,
            [str(source)],
        )
        raw_rows = int(con.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0])
        if raw_rows == 0:
            raise PipelineError("输入 CSV 只有表头，没有数据行")

        _create_marts(con, start, days)

        duplicate_rows_removed = int(
            con.execute(
                "SELECT COUNT(*) FROM stg_ranked WHERE _id_rank > 1"
            ).fetchone()[0]
        )
        duplicate_event_ids = int(
            con.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT event_id FROM stg_ranked
                    WHERE event_id IS NOT NULL AND _id_rank > 1
                    GROUP BY event_id
                )
                """
            ).fetchone()[0]
        )
        conflicting_event_ids = int(
            con.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT event_id
                    FROM stg_normalized
                    WHERE event_id IS NOT NULL
                    GROUP BY event_id
                    HAVING COUNT(*) > 1
                       AND COUNT(DISTINCT hash(
                           COALESCE(user_id, '') || chr(31) ||
                           COALESCE(event_type, '') || chr(31) ||
                           COALESCE(event_time_text, '') || chr(31) ||
                           COALESCE(channel, '')
                       )) > 1
                )
                """
            ).fetchone()[0]
        )
        reason_counts = {
            reason: int(count)
            for reason, count in con.execute(
                """
                SELECT reject_reason, COUNT(*)
                FROM stg_classified
                WHERE _id_rank = 1 AND reject_reason IS NOT NULL
                GROUP BY reject_reason
                """
            ).fetchall()
        }
        reject_reason_counts = {reason: reason_counts.get(reason, 0) for reason, _ in REJECTION_REASONS}
        rejected_rows = int(sum(reject_reason_counts.values()))
        valid_events = int(
            con.execute(
                "SELECT COUNT(*) FROM stg_classified WHERE _id_rank = 1 AND reject_reason IS NULL"
            ).fetchone()[0]
        )
        valid_users = int(
            con.execute("SELECT COUNT(DISTINCT user_id) FROM fact_events").fetchone()[0]
        )
        active_days = int(
            con.execute("SELECT COUNT(DISTINCT event_date) FROM fact_events").fetchone()[0]
        )

        evaluated_rows = raw_rows - duplicate_rows_removed
        if evaluated_rows != rejected_rows + valid_events:
            raise PipelineError(
                "行数守恒校验失败：raw-duplicates 应等于 rejected+valid，"
                f"实际为 {evaluated_rows} vs {rejected_rows}+{valid_events}"
            )
        if valid_events == 0:
            raise PipelineError("清洗后没有有效事件，请检查输入字段、时间窗口与格式")

        quality: dict[str, Any] = {
            "run_id": run_id,
            "analysis_start": start.isoformat(),
            "analysis_end": end.isoformat(),
            "timezone": TIMEZONE_NAME,
            "raw_rows": raw_rows,
            "duplicate_rows_removed": duplicate_rows_removed,
            "duplicate_event_ids": duplicate_event_ids,
            "conflicting_event_ids": conflicting_event_ids,
            "rejected_rows": rejected_rows,
            "valid_events": valid_events,
            "valid_users": valid_users,
            "active_days": active_days,
            "valid_rate_percent": round(valid_events / raw_rows * 100, 2),
            "duplicate_rate_percent": round(duplicate_rows_removed / raw_rows * 100, 2),
            "reject_reason_counts": reject_reason_counts,
        }

        con.execute(
            """
            INSERT INTO pipeline_runs (
                run_id, started_at_utc, finished_at_utc, duration_ms, tool_version, python_version,
                source_file, source_sha256, analysis_start, analysis_end, timezone_name,
                raw_rows, duplicate_rows_removed, rejected_rows, valid_events, valid_users,
                active_days, summary_json
            ) VALUES (?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            [
                run_id,
                started_at,
                __version__,
                platform.python_version(),
                str(input_path),
                source_sha,
                start,
                end,
                TIMEZONE_NAME,
                raw_rows,
                duplicate_rows_removed,
                rejected_rows,
                valid_events,
                valid_users,
                active_days,
            ],
        )
        daily_rows = con.execute(
            """
            SELECT date, dau, event_count, events_per_active_user
            FROM daily_active_users ORDER BY date
            """
        ).fetchall()
        _write_csv(
            staging / "dau_daily.csv",
            ["date", "dau", "event_count", "events_per_active_user"],
            [
                [row[0].isoformat(), int(row[1]), int(row[2]), float(row[3])]
                for row in daily_rows
            ],
        )

        if export_rejected:
            rejected_rows_export = con.execute(
                """
                SELECT source_row_no, event_id, user_id, event_type, event_time, channel, reject_reason
                FROM rejected_events ORDER BY source_row_no
                """
            ).fetchall()
            _write_csv(
                staging / "rejected_events.csv",
                ["source_row_no", "event_id", "user_id", "event_type", "event_time", "channel", "reject_reason"],
                [
                    [int(row[0]), row[1] or "", row[2] or "", row[3] or "", row[4] or "", row[5], row[6]]
                    for row in rejected_rows_export
                ],
            )

        summary: dict[str, Any] = {
            "schema_version": 1,
            "status": "success",
            "project": PROJECT_NAME,
            "tool_version": __version__,
            "run_id": run_id,
            "started_at_utc": started_at.isoformat(timespec="seconds") + "Z",
            "finished_at_utc": None,
            "duration_ms": None,
            "input": {
                "source_file": str(input_path),
                "sha256": source_sha,
                "size_bytes": source.stat().st_size,
            },
            "parameters": {
                "start_date": start.isoformat(),
                "days": days,
                "timezone": TIMEZONE_NAME,
            },
            "environment": {
                "python": platform.python_version(),
                "duckdb": duckdb.__version__,
                "platform": platform.platform(),
            },
            "quality": quality,
            "outputs": {
                "database": str(database_path),
                "dau_csv": str(out / "dau_daily.csv"),
                "quality_json": str(out / "data_quality.json"),
                "rejected_csv": str(out / "rejected_events.csv") if export_rejected else None,
                "summary_json": str(out / "run_summary.json"),
            },
            "tables": {},
        }
        for table in (
            "raw_events",
            "fact_events",
            "rejected_events",
            "daily_active_users",
            "daily_event_types",
            "daily_channels",
            "daily_hourly",
        ):
            summary["tables"][table] = int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        quality_document = {
            "schema_version": 1,
            "project": PROJECT_NAME,
            "tool_version": __version__,
            **quality,
        }
        (staging / "data_quality.json").write_text(
            json.dumps(quality_document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        finished_at = _utc_now()
        duration_ms = round((time.perf_counter() - started_perf) * 1000, 2)
        summary["finished_at_utc"] = finished_at.isoformat(timespec="seconds") + "Z"
        summary["duration_ms"] = duration_ms
        summary_json = json.dumps(summary, ensure_ascii=False)
        (staging / "run_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        # Marts, run history and its summary become visible to readers in one commit.
        con.execute(
            """
            UPDATE pipeline_runs
            SET finished_at_utc = ?, duration_ms = ?, summary_json = ?
            WHERE run_id = ?
            """,
            [finished_at, duration_ms, summary_json, run_id],
        )
        con.execute(
            "DROP TABLE IF EXISTS stg_classified; DROP TABLE IF EXISTS stg_ranked; DROP TABLE IF EXISTS stg_normalized"
        )
        con.execute("COMMIT")
        transaction_open = False

        publish_names = ["dau_daily.csv", "data_quality.json", "run_summary.json"]
        if export_rejected:
            publish_names.append("rejected_events.csv")
        for name in publish_names:
            os.replace(staging / name, out / name)
        if not export_rejected:
            stale_rejected = out / "rejected_events.csv"
            if stale_rejected.exists():
                stale_rejected.unlink()
        return summary
    except Exception:
        if transaction_open:
            try:
                con.execute("ROLLBACK")
            except duckdb.Error:
                pass
        raise
    finally:
        con.close()
        shutil.rmtree(staging, ignore_errors=True)
