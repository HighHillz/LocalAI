"""Desktop alerts for medicines close to expiry.

    python -m lumen_agent.alerts

Run once a day by a systemd user timer. It asks the medicine API what is
expiring and sends one notification per medicine each time it crosses a stage in
`[medicine] alert_days`. It exits non-zero when the sheet can't be reached or a
notification couldn't be shown, so systemd tries again; an alert that wasn't
shown is not remembered as shown.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import config


def state_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "lumen-agent" / "medicine-alerts.json"


def key(m: dict[str, Any]) -> str:
    """Includes the expiry date, so correcting a date in the sheet starts the stages again."""
    return f"{m['id']}:{m['expiry']}"


def stage(days_left: int, stages: list[int]) -> int | None:
    """The tightest stage a medicine has reached: 5 days left with [30, 7, 0] is 7."""
    reached = [s for s in stages if days_left <= s]
    return min(reached) if reached else None


def due(
    medicines: list[dict[str, Any]], stages: list[int], seen: dict[str, int]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The medicines to alert about now, and the state to save once they are shown.

    Medicines that are no longer returned drop out of the state."""
    alerts, now = [], {}
    for m in medicines:
        reached = stage(m["daysLeft"], stages)
        if m.get("id") is None or reached is None:
            continue
        now[key(m)] = reached
        if key(m) not in seen or reached < seen[key(m)]:
            alerts.append(m)
    return alerts, now


def notify(m: dict[str, Any]) -> bool:
    """Shows one alert. False when no notification daemon took it, such as at login
    before the desktop shell is up."""
    from .servers.medicine import label, when

    detail = " · ".join(p for p in (m["expiry"], m.get("location")) if p)
    urgency = "critical" if m["daysLeft"] <= 7 else "normal"
    result = subprocess.run(
        ["notify-send", "-a", "Lumen Agent", "-u", urgency, "-i", "dialog-warning", f"{label(m)} {when(m['daysLeft'])}", detail],
        check=False,
    )
    return result.returncode == 0


def main() -> None:
    cfg = config.load()
    if not (cfg.medicine_url and cfg.medicine_key_file.exists()):
        return
    # The server module reads these when it is imported.
    os.environ["LUMEN_MEDICINE_URL"] = cfg.medicine_url
    os.environ["LUMEN_MEDICINE_KEY"] = cfg.medicine_key_file.read_text().strip()
    from .servers import medicine

    stages = cfg.medicine_alert_days
    data = medicine.post("expiring", days=max(stages))

    path = state_file()
    seen = json.loads(path.read_text()) if path.exists() else {}
    alerts, now = due(data["medicines"], stages, seen)
    failed = 0
    for m in alerts:
        if not notify(m):
            # Keep the stage last shown, so the next run tries this one again.
            failed += 1
            if key(m) in seen:
                now[key(m)] = seen[key(m)]
            else:
                del now[key(m)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(now))
    if failed:
        sys.exit(f"{failed} alert(s) couldn't be shown; they will be tried again")


if __name__ == "__main__":
    main()
