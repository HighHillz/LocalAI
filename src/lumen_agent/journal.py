"""A private record of every change the agent proposed: what you typed, what the
model made of it, and whether you approved, declined or corrected it.

It is the audit log, and the corrections are the raw material for new test
sentences in evals/. One JSON object per line, only on this machine."""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Any


def journal_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(base) / "lumen-agent" / "journal.jsonl"


def record(path: Path, **entry: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"time": datetime.datetime.now().isoformat(timespec="seconds"), **entry}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def read(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
