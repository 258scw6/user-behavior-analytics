"""Independent pure-Python recalculator for the DAU result.

This module deliberately does not read fact tables to derive metrics. It
re-implements the business rules with the standard library and streams the raw
CSV, then compares its own counts with exported JSON/CSV and (optionally) the
DuckDB marts. Agreement is stronger evidence than querying the same SQL again.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from typing import Any

from .generator import EVENT_TYPES, RAW_COLUMNS

SHANGHAI_FIXED = dt_timezone(timedelta(hours=8))
ISO_INSTANT = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$"
)
USER_ID = re.compile(r"U[0-9]{6}")
CHANNELS = {"app", "web", "mini_program"}
REASON_KEYS = ("missing_required", "invalid_user_id", "invalid_event_type", "invalid_timestamp", "out_of_window")


class VerificationError(RuntimeError):
    """Raised when required artifacts are missing or cannot be checked."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VerificationError(f"无法读取 {path}：{exc}") from exc


def _empty_quality() -> dict[str, Any]:
    return {
        "raw_rows": 0,
        "duplicate_rows_removed": 0,
        "duplicate_event_ids": 0,
        "conflicting_event_ids": 0,
        "rejected_rows": 0,
        "valid_events": 0,
        "valid_users": 0,
        "active_days": 0,
        "reject_reason_counts": {key: 0 for key in REASON_KEYS},
    }


def recompute_from_raw(input_path: str | Path, start: date, days: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Stream raw CSV and independently derive quality metrics and daily DAU."""
    path = Path(input_path)
    if not path.is_file():
        raise VerificationError(f"原始 CSV 不存在：{path}")
    end = start + timedelta(days=days - 1)
    quality = _empty_quality()
    counts: dict[date, int] = {}
    users_by_day: dict[date, set[str]] = {}
    for offset in range(days):
        current = start + timedelta(days=offset)
        counts[current] = 0
        users_by_day[current] = set()
    valid_users: set[str] = set()
    seen: dict[str, int] = {}
    duplicate_ids: set[str] = set()
    conflicting_ids: set[str] = set()
    allowed_types = set(EVENT_TYPES)

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None or any(column not in reader.fieldnames for column in RAW_COLUMNS):
                raise VerificationError("原始 CSV 缺少必需列")
            for row in reader:
                quality["raw_rows"] += 1
                event_id = (row.get("event_id") or "").strip() or None
                user_raw = (row.get("user_id") or "").strip()
                user_id = user_raw.upper() or None
                event_type = (row.get("event_type") or "").strip().lower() or None
                event_time_text = (row.get("event_time") or "").strip() or None
                channel_raw = (row.get("channel") or "").strip().lower()
                channel = channel_raw if channel_raw in CHANNELS else "unknown"

                if event_id is not None:
                    fingerprint = hash((user_id, event_type, event_time_text, channel))
                    if event_id in seen:
                        quality["duplicate_rows_removed"] += 1
                        duplicate_ids.add(event_id)
                        if seen[event_id] != fingerprint:
                            conflicting_ids.add(event_id)
                        continue
                    seen[event_id] = fingerprint

                reason: str | None = None
                local_date: date | None = None
                if event_id is None or user_id is None or event_type is None or event_time_text is None:
                    reason = "missing_required"
                elif USER_ID.fullmatch(user_id) is None:
                    reason = "invalid_user_id"
                elif event_type not in allowed_types:
                    reason = "invalid_event_type"
                else:
                    parsed: datetime | None = None
                    if event_time_text is not None and ISO_INSTANT.fullmatch(event_time_text):
                        try:
                            parsed = datetime.fromisoformat(event_time_text)
                        except ValueError:
                            parsed = None
                    if parsed is None or parsed.tzinfo is None:
                        reason = "invalid_timestamp"
                    else:
                        local_date = parsed.astimezone(SHANGHAI_FIXED).date()
                        if local_date < start or local_date > end:
                            reason = "out_of_window"

                if reason is not None:
                    quality["rejected_rows"] += 1
                    quality["reject_reason_counts"][reason] += 1
                    continue

                assert user_id is not None and local_date is not None
                quality["valid_events"] += 1
                valid_users.add(user_id)
                counts[local_date] += 1
                users_by_day[local_date].add(user_id)
    except UnicodeDecodeError as exc:
        raise VerificationError("原始 CSV 不是有效 UTF-8") from exc
    except csv.Error as exc:
        raise VerificationError(f"原始 CSV 解析失败：{exc}") from exc

    quality["duplicate_event_ids"] = len(duplicate_ids)
    quality["conflicting_event_ids"] = len(conflicting_ids)
    quality["valid_users"] = len(valid_users)
    quality["active_days"] = sum(1 for value in counts.values() if value > 0)
    quality["valid_rate_percent"] = round(quality["valid_events"] / quality["raw_rows"] * 100, 2) if quality["raw_rows"] else 0.0
    quality["duplicate_rate_percent"] = round(quality["duplicate_rows_removed"] / quality["raw_rows"] * 100, 2) if quality["raw_rows"] else 0.0
    daily: list[dict[str, Any]] = []
    for current in sorted(counts):
        dau = len(users_by_day[current])
        daily.append({
            "date": current.isoformat(),
            "dau": dau,
            "event_count": counts[current],
            "events_per_active_user": round(counts[current] / dau, 2) if dau else 0.0,
        })
    return quality, daily


def _compare(label: str, expected: Any, actual: Any, mismatches: list[str]) -> None:
    if expected != actual:
        mismatches.append(f"{label}: 期望 {expected!r}，实际 {actual!r}")


def verify_run(
    input_path: str | Path,
    output_dir: str | Path,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    """Recompute from raw CSV and compare with all exported artifacts."""
    out = Path(output_dir)
    summary_path, quality_path, daily_path = out / "run_summary.json", out / "data_quality.json", out / "dau_daily.csv"
    for required in (summary_path, quality_path, daily_path):
        if not required.is_file():
            raise VerificationError(f"缺少运行产物：{required}")
    summary = _read_json(summary_path)
    exported_quality = _read_json(quality_path)
    params = summary.get("parameters", {})
    try:
        start = date.fromisoformat(params["start_date"])
        days = int(params["days"])
    except (KeyError, ValueError) as exc:
        raise VerificationError("run_summary.json 缺少有效的分析窗口参数") from exc
    computed_quality, computed_daily = recompute_from_raw(input_path, start, days)
    mismatches: list[str] = []

    actual_sha = _sha256(Path(input_path))
    _compare("input.sha256", summary.get("input", {}).get("sha256"), actual_sha, mismatches)
    _compare("quality.run_id", summary.get("quality", {}).get("run_id"), exported_quality.get("run_id"), mismatches)
    for key, computed_value in computed_quality.items():
        _compare(f"quality.{key}", exported_quality.get(key), computed_value, mismatches)
        _compare(f"summary.quality.{key}", summary.get("quality", {}).get(key), computed_value, mismatches)

    with daily_path.open("r", encoding="utf-8", newline="") as handle:
        exported_daily = list(csv.DictReader(handle))
    _compare("dau_daily.csv 天数", len(computed_daily), len(exported_daily), mismatches)
    for computed, exported in zip(computed_daily, exported_daily):
        label = "dau_daily.csv " + computed["date"]
        _compare(label + ".date", computed["date"], exported.get("date"), mismatches)
        _compare(label + ".dau", computed["dau"], int(exported.get("dau", "-1")), mismatches)
        _compare(label + ".event_count", computed["event_count"], int(exported.get("event_count", "-1")), mismatches)
        try:
            exported_ratio = float(exported.get("events_per_active_user", "nan"))
        except ValueError:
            exported_ratio = float("nan")
        if abs(exported_ratio - computed["events_per_active_user"]) > 0.011:
            mismatches.append(f"{label}.events_per_active_user: 期望 {computed['events_per_active_user']}，实际 {exported_ratio}")

    database_checked = False
    if database_path is not None:
        db = Path(database_path)
        if not db.is_file():
            raise VerificationError(f"数据库不存在：{db}")
        import duckdb

        con = duckdb.connect(str(db), read_only=True)
        try:
            database_checked = True
            db_fact = int(con.execute("SELECT COUNT(*) FROM fact_events").fetchone()[0])
            db_rejected = int(con.execute("SELECT COUNT(*) FROM rejected_events").fetchone()[0])
            db_raw = int(con.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0])
            _compare("db.fact_events", computed_quality["valid_events"], db_fact, mismatches)
            _compare("db.rejected_events", computed_quality["rejected_rows"], db_rejected, mismatches)
            _compare("db.raw_events", computed_quality["raw_rows"], db_raw, mismatches)
            db_daily = con.execute(
                "SELECT date, dau, event_count, events_per_active_user FROM daily_active_users ORDER BY date"
            ).fetchall()
            _compare("db.daily rows", len(computed_daily), len(db_daily), mismatches)
            for computed, row in zip(computed_daily, db_daily):
                _compare("db." + computed["date"] + ".date", computed["date"], row[0].isoformat(), mismatches)
                _compare("db." + computed["date"] + ".dau", computed["dau"], int(row[1]), mismatches)
                _compare("db." + computed["date"] + ".event_count", computed["event_count"], int(row[2]), mismatches)
        finally:
            con.close()

    conservation = computed_quality["raw_rows"] == (
        computed_quality["duplicate_rows_removed"] + computed_quality["rejected_rows"] + computed_quality["valid_events"]
    )
    if not conservation:
        mismatches.append("行数守恒不成立")
    report: dict[str, Any] = {
        "schema_version": 1,
        "status": "passed" if not mismatches else "failed",
        "verified_at_utc": datetime.now(dt_timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "run_id": summary.get("run_id"),
        "input_file": str(input_path),
        "input_sha256": actual_sha,
        "output_dir": str(output_dir),
        "database_checked": database_checked,
        "checks": {
            "independent_python_recalculation": "passed" if not mismatches else "failed",
            "row_conservation": "passed" if conservation else "failed",
            "exported_json_matches": "passed" if not any(m.startswith(("quality.", "summary.quality")) for m in mismatches) else "failed",
            "dau_csv_matches": "passed" if not any(m.startswith("dau_daily.csv") for m in mismatches) else "failed",
            "duckdb_marts_match": "passed" if database_checked and not any(m.startswith("db.") for m in mismatches) else ("not_checked" if not database_checked else "failed"),
        },
        "computed_quality": computed_quality,
        "expected_daily_rows": len(computed_daily),
        "mismatches": mismatches,
    }
    return report
