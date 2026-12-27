"""Shared helpers for tests. Tests only write inside the project's .tmp tree."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence

CODE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = CODE_ROOT.parent
SRC = CODE_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

TMP_ROOT = PROJECT_ROOT / ".tmp" / "tests"
TMP_ROOT.mkdir(parents=True, exist_ok=True)

RAW_HEADER = ["event_id", "user_id", "event_type", "event_time", "channel"]


@contextmanager
def workdir(name: str = "case") -> Iterator[Path]:
    """Yield a fresh workspace-local temporary directory."""
    tmp = TMP_ROOT / f"{name}-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True, exist_ok=False)
    try:
        yield tmp
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_raw(path: Path, rows: Sequence[Sequence[str]], header: Sequence[str] = RAW_HEADER) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return path


def read_daily(output_dir: Path) -> list[dict[str, str]]:
    with (output_dir / "dau_daily.csv").open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()
