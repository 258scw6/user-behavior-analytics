"""Deterministic synthetic event-log generator.

All generated identifiers and behaviours are synthetic. The generator writes
base events first, then injects duplicates and one-defect-each dirty records so
that data-quality expectations are unambiguous and reproducible.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
from bisect import bisect_right
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from . import __version__

RAW_COLUMNS = ("event_id", "user_id", "event_type", "event_time", "channel")
EVENT_TYPES = ("view", "search", "click", "favorite", "share", "submit")
EVENT_TYPE_WEIGHTS = (0.42, 0.19, 0.17, 0.08, 0.07, 0.07)
CHANNELS = ("app", "web", "mini_program")
CHANNEL_WEIGHTS = (0.56, 0.29, 0.15)
HOUR_WEIGHTS = (
    0.40, 0.25, 0.18, 0.15, 0.15, 0.20,
    0.40, 0.80, 1.10, 1.20, 1.25, 1.30,
    1.80, 1.90, 1.25, 1.10, 1.20, 1.35,
    1.70, 2.30, 2.60, 2.40, 1.50, 0.80,
)

UTC_OFFSET = timedelta(hours=8)  # Asia/Shanghai has no DST.
INVALID_USER_IDS = ("SYS0001", "robot_01", "U-1001", "U12345")
INVALID_EVENT_TYPES = ("ghost_event", "unknown_action")
INVALID_TIMES = (
    "2026-02-30T10:00:00Z",
    "not-a-timestamp",
    "2026-09-01 10:00:00",
)


class GeneratorError(ValueError):
    """Raised when generation parameters are invalid."""


@dataclass(frozen=True)
class GenerationSpec:
    """Parameters controlling a synthetic raw-event CSV."""

    start_date: date = date(2026, 10, 12)
    days: int = 12
    events: int = 200_000
    users: int = 8_000
    seed: int = 20261012
    duplicate_rate: float = 0.04
    missing_event_rate: float = 0.002
    missing_user_rate: float = 0.008
    invalid_user_rate: float = 0.004
    invalid_event_type_rate: float = 0.007
    invalid_time_rate: float = 0.009
    out_of_window_rate: float = 0.004

    def validate(self) -> None:
        if self.days < 1:
            raise GeneratorError("days 必须为正整数")
        if self.events < 1:
            raise GeneratorError("events 必须为正整数")
        if not 1 <= self.users <= 999_999:
            raise GeneratorError("users 必须在 1..999999 之间")
        rates = {
            "duplicate_rate": self.duplicate_rate,
            "missing_event_rate": self.missing_event_rate,
            "missing_user_rate": self.missing_user_rate,
            "invalid_user_rate": self.invalid_user_rate,
            "invalid_event_type_rate": self.invalid_event_type_rate,
            "invalid_time_rate": self.invalid_time_rate,
            "out_of_window_rate": self.out_of_window_rate,
        }
        for name, value in rates.items():
            if not 0.0 <= value <= 1.0:
                raise GeneratorError(f"{name} 必须在 0..1 之间")
        if sum(rates.values()) > 1.0:
            raise GeneratorError("各类注入比例之和不能超过 1")


def _utc_text(local_dt: datetime) -> str:
    """Format a naive Asia/Shanghai wall-clock time as UTC with a trailing Z."""
    return (local_dt - UTC_OFFSET).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _cumulative(weights: tuple[float, ...] | list[float]) -> list[float]:
    """Precompute a CDF so weighted sampling stays O(log n) instead of rebuilding weights."""
    running = 0.0
    result: list[float] = []
    for weight in weights:
        running += weight
        result.append(running)
    return result


def _pick(cdf: list[float], rng: random.Random) -> int:
    return min(len(cdf) - 1, bisect_right(cdf, rng.random() * cdf[-1]))


def generate_events(
    output_path: str | Path,
    spec: GenerationSpec | None = None,
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    """Generate a synthetic raw-event CSV and return a manifest dictionary.

    Args:
        output_path: Destination CSV path. Parent directories are created.
        spec: Generation parameters; defaults produce a deterministic 200k-row
            demonstration before injected duplicates/anomalies.
        manifest_path: Optional JSON manifest destination. When omitted, no
            manifest is written (the returned dictionary is still available).
    """

    spec = spec or GenerationSpec()
    spec.validate()
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(spec.seed)

    user_ids = [f"U{i:06d}" for i in range(1, spec.users + 1)]
    # Heavy-tailed activity: a minority of users generates a large share of events.
    user_weights = [rng.lognormvariate(0.0, 0.75) for _ in user_ids]
    user_weights = [max(weight, 0.05) for weight in user_weights]
    user_cdf = _cumulative(user_weights)
    event_type_cdf = _cumulative(EVENT_TYPE_WEIGHTS)
    channel_cdf = _cumulative(CHANNEL_WEIGHTS)
    hour_cdf = _cumulative(HOUR_WEIGHTS)

    # Mild weekday/weekend effect; Saturday and Sunday are slightly more active.
    weekday_weights = (0.94, 0.97, 0.98, 1.00, 1.07, 1.18, 1.14)
    day_weights = [
        weekday_weights[(spec.start_date + timedelta(days=offset)).weekday()]
        for offset in range(spec.days)
    ]
    day_cdf = _cumulative(day_weights)
    start_local = datetime.combine(spec.start_date, time.min)

    def random_valid_row(event_id: str, user_id: str) -> tuple[str, str, str, str, str]:
        event_type = EVENT_TYPES[_pick(event_type_cdf, rng)]
        day_offset = _pick(day_cdf, rng)
        hour = _pick(hour_cdf, rng)
        local_dt = start_local + timedelta(
            days=day_offset,
            hours=hour,
            minutes=rng.randrange(60),
            seconds=rng.randrange(60),
        )
        channel = CHANNELS[_pick(channel_cdf, rng)]
        return event_id, user_id, event_type, _utc_text(local_dt), channel

    duplicate_count = int(round(spec.events * spec.duplicate_rate))
    anomaly_counts = {
        "missing_event_id": int(round(spec.events * spec.missing_event_rate)),
        "missing_user_id": int(round(spec.events * spec.missing_user_rate)),
        "invalid_user_id": int(round(spec.events * spec.invalid_user_rate)),
        "invalid_event_type": int(round(spec.events * spec.invalid_event_type_rate)),
        "invalid_timestamp": int(round(spec.events * spec.invalid_time_rate)),
        "out_of_window": int(round(spec.events * spec.out_of_window_rate)),
    }
    duplicate_positions = set(rng.sample(range(1, spec.events + 1), duplicate_count))
    duplicates: list[tuple[str, str, str, str, str]] = []

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(RAW_COLUMNS)

        # Base events are all valid and have unique sequential event IDs.
        for index in range(1, spec.events + 1):
            event_id = f"E{index:012d}"
            user_id = user_ids[_pick(user_cdf, rng)]
            row = random_valid_row(event_id, user_id)
            writer.writerow(row)
            if index in duplicate_positions:
                duplicates.append(row)

        # Exact repeats: same payload, including the same event_id.
        rng.shuffle(duplicates)
        writer.writerows(duplicates)

        next_id = spec.events + 1
        for _ in range(anomaly_counts["missing_event_id"]):
            event_id = f"E{next_id:012d}"
            next_id += 1
            row = list(random_valid_row(event_id, rng.choice(user_ids)))
            row[0] = ""
            writer.writerow(row)

        for _ in range(anomaly_counts["missing_user_id"]):
            event_id = f"E{next_id:012d}"
            next_id += 1
            row = list(random_valid_row(event_id, rng.choice(user_ids)))
            row[1] = ""
            writer.writerow(row)

        for _ in range(anomaly_counts["invalid_user_id"]):
            event_id = f"E{next_id:012d}"
            next_id += 1
            bad_user = rng.choice(INVALID_USER_IDS)
            writer.writerow(random_valid_row(event_id, bad_user))

        for _ in range(anomaly_counts["invalid_event_type"]):
            event_id = f"E{next_id:012d}"
            next_id += 1
            row = list(random_valid_row(event_id, rng.choice(user_ids)))
            row[2] = rng.choice(INVALID_EVENT_TYPES)
            writer.writerow(row)

        for _ in range(anomaly_counts["invalid_timestamp"]):
            event_id = f"E{next_id:012d}"
            next_id += 1
            row = list(random_valid_row(event_id, rng.choice(user_ids)))
            row[3] = rng.choice(INVALID_TIMES)
            writer.writerow(row)

        for index in range(anomaly_counts["out_of_window"]):
            event_id = f"E{next_id:012d}"
            next_id += 1
            user_id = rng.choice(user_ids)
            if index % 2 == 0:
                local_dt = start_local - timedelta(hours=rng.randrange(1, 24), minutes=rng.randrange(60))
            else:
                local_dt = start_local + timedelta(
                    days=spec.days, hours=rng.randrange(0, 24), minutes=rng.randrange(60)
                )
            event_type = EVENT_TYPES[_pick(event_type_cdf, rng)]
            channel = CHANNELS[_pick(channel_cdf, rng)]
            writer.writerow((event_id, user_id, event_type, _utc_text(local_dt), channel))

    anomaly_total = sum(anomaly_counts.values())
    raw_rows = spec.events + duplicate_count + anomaly_total
    report: dict[str, Any] = {
        "schema_version": 1,
        "project": "基于大数据的用户行为分析系统",
        "generator_version": __version__,
        "start_date": spec.start_date.isoformat(),
        "days": spec.days,
        "seed": spec.seed,
        "users_in_pool": spec.users,
        "base_valid_events": spec.events,
        "raw_rows": raw_rows,
        "expected": {
            "valid_events": spec.events,
            "duplicate_rows_removed": duplicate_count,
            "rejected_rows": anomaly_total,
            "rejection_reasons": {
                "missing_required": anomaly_counts["missing_event_id"] + anomaly_counts["missing_user_id"],
                "invalid_user_id": anomaly_counts["invalid_user_id"],
                "invalid_event_type": anomaly_counts["invalid_event_type"],
                "invalid_timestamp": anomaly_counts["invalid_timestamp"],
                "out_of_window": anomaly_counts["out_of_window"],
            },
        },
        "injected": {"duplicate_rows": duplicate_count, **anomaly_counts},
        "file_name": path.name,
        "file_size_bytes": path.stat().st_size,
        "sha256": _sha256(path),
        "spec": {**asdict(spec), "start_date": spec.start_date.isoformat()},
    }

    if manifest_path is not None:
        manifest = Path(manifest_path)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report
