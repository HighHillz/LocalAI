"""Settings, read from ~/.config/lumen-agent/config.toml over built-in defaults."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .journal import journal_path


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "lumen-agent"


@dataclass
class Config:
    model: str = "qwen3:4b-instruct"
    context: int = 16384
    think: bool = False
    host: str = "http://localhost:11434"
    max_steps: int = 12
    max_tool_output: int = 8000
    allowed_dirs: list[Path] = field(
        default_factory=lambda: [Path.home() / d for d in ("Documents", "Downloads", "projects")]
    )
    max_read_bytes: int = 200_000
    finance_url: str = ""
    finance_key_file: Path = field(default_factory=lambda: config_dir() / "finance.key")
    finance_account: str = "Bank"
    usual_months: int = 6
    check_numbers: bool = True
    medicine_url: str = ""
    medicine_key_file: Path = field(default_factory=lambda: config_dir() / "medicine.key")
    medicine_alert_days: list[int] = field(default_factory=lambda: [30, 7, 0])
    journal_file: Path | None = None  # set by load(), so a bare Config() writes nothing


def load(path: Path | None = None) -> Config:
    """Loads the config file if present; a missing file or key keeps the default."""
    path = path or config_dir() / "config.toml"
    cfg = Config(journal_file=journal_path())
    if not path.exists():
        return cfg
    with path.open("rb") as f:
        raw = tomllib.load(f)

    model = raw.get("model", {})
    cfg.model = model.get("name", cfg.model)
    cfg.context = int(model.get("context", cfg.context))
    cfg.think = bool(model.get("think", cfg.think))
    cfg.host = model.get("host", cfg.host)

    agent = raw.get("agent", {})
    cfg.max_steps = int(agent.get("max_steps", cfg.max_steps))
    cfg.max_tool_output = int(agent.get("max_tool_output", cfg.max_tool_output))
    cfg.check_numbers = bool(agent.get("check_numbers", cfg.check_numbers))

    files = raw.get("files", {})
    if "allowed" in files:
        cfg.allowed_dirs = [Path(p).expanduser() for p in files["allowed"]]
    cfg.max_read_bytes = int(files.get("max_read_bytes", cfg.max_read_bytes))

    finance = raw.get("finance", {})
    cfg.finance_url = finance.get("url", cfg.finance_url)
    cfg.usual_months = int(finance.get("usual_months", cfg.usual_months))
    cfg.finance_account = finance.get("default_account", cfg.finance_account)
    if "key_file" in finance:
        cfg.finance_key_file = Path(finance["key_file"]).expanduser()

    medicine = raw.get("medicine", {})
    cfg.medicine_url = medicine.get("url", cfg.medicine_url)
    if "key_file" in medicine:
        cfg.medicine_key_file = Path(medicine["key_file"]).expanduser()
    if "alert_days" in medicine:
        cfg.medicine_alert_days = sorted({int(d) for d in medicine["alert_days"]}, reverse=True)
    return cfg
