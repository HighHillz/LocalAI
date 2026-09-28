"""MCP server for looking at the system's health. Every tool here only reads.

Anything that would change the system (cleaning caches, removing packages,
restarting services) is left out on purpose: the model reports and suggests,
and you run the command yourself. Changing tools can be added later; they would
not be marked read-only, so the agent would ask before running them.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

READ_ONLY = ToolAnnotations(read_only_hint=True)

server = MCPServer("system", log_level="WARNING")


def run(cmd: list[str], timeout: float = 20) -> str:
    """Output of a command, or a short note when it is missing, fails or times out."""
    if shutil.which(cmd[0]) is None:
        return f"({cmd[0]} is not installed)"
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"({' '.join(cmd)} timed out after {timeout:.0f}s)"
    out = (r.stdout or "").strip()
    if r.returncode != 0 and not out:
        return f"({' '.join(cmd)} failed: {(r.stderr or '').strip()[:300]})"
    return out


def meminfo() -> dict[str, int]:
    info = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        info[key] = int(rest.split()[0])  # kB
    return info


def gib(kb: int) -> str:
    return f"{kb / 1024 / 1024:.1f} GiB"


@server.tool(annotations=READ_ONLY)
def system_overview() -> str:
    """A snapshot of the machine: uptime, CPU load, memory, swap, disk space, battery and GPU."""
    lines = []
    uptime_s = float(Path("/proc/uptime").read_text().split()[0])
    hours, rem = divmod(int(uptime_s), 3600)
    lines.append(f"uptime: {hours}h {rem // 60}m")

    load = os.getloadavg()
    lines.append(f"cpu: {os.cpu_count()} threads, load (1/5/15 min) {load[0]:.2f} / {load[1]:.2f} / {load[2]:.2f}")

    m = meminfo()
    used = m["MemTotal"] - m["MemAvailable"]
    lines.append(f"memory: {gib(used)} used of {gib(m['MemTotal'])} ({gib(m['MemAvailable'])} available)")
    if m.get("SwapTotal"):
        lines.append(f"swap: {gib(m['SwapTotal'] - m['SwapFree'])} used of {gib(m['SwapTotal'])}")

    for mount in ("/", str(Path.home())):
        du = shutil.disk_usage(mount)
        lines.append(f"disk {mount}: {du.used / 1e9:.0f} GB used of {du.total / 1e9:.0f} GB ({du.free / 1e9:.0f} GB free)")

    for bat in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        cap = (bat / "capacity").read_text().strip()
        status = (bat / "status").read_text().strip()
        lines.append(f"battery: {cap}% ({status.lower()})")

    gpu = run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
               "--format=csv,noheader"], timeout=5)
    if not gpu.startswith("("):
        lines.append(f"nvidia gpu: {gpu}")
    return "\n".join(lines)


@server.tool(annotations=READ_ONLY)
def top_processes(sort_by: str = "cpu", count: int = 10) -> str:
    """The processes using the most CPU or memory. sort_by is 'cpu' or 'memory'."""
    key = "-%mem" if sort_by.lower().startswith("mem") else "-%cpu"
    count = max(1, min(count, 30))
    out = run(["ps", "-eo", "pid,user,%cpu,%mem,rss,comm", f"--sort={key}"])
    rows = out.splitlines()
    return "\n".join(rows[: count + 1])


@server.tool(annotations=READ_ONLY)
def disk_usage(path: str = "~") -> str:
    """Sizes of the folders directly inside a path, largest first. Limited to your home folder."""
    home = Path.home().resolve()
    p = Path(path).expanduser().resolve()
    if not (p == home or p.is_relative_to(home)):
        return f"Refused: {p} is outside your home folder."
    out = run(["du", "-xh", "--max-depth=1", str(p)], timeout=60)
    rows = [r for r in out.splitlines() if "\t" in r]
    rows.sort(key=lambda r: _bytes(r.split("\t")[0]), reverse=True)
    return "\n".join(rows[:25]) or out


def _bytes(human: str) -> float:
    units = {"K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}
    try:
        return float(human[:-1]) * units[human[-1]] if human[-1] in units else float(human)
    except ValueError:
        return 0


@server.tool(annotations=READ_ONLY)
def failed_services() -> str:
    """System and user services that have failed."""
    sys_failed = run(["systemctl", "--failed", "--no-legend", "--plain"])
    user_failed = run(["systemctl", "--user", "--failed", "--no-legend", "--plain"])
    return f"system:\n{sys_failed or '(none)'}\n\nuser:\n{user_failed or '(none)'}"


@server.tool(annotations=READ_ONLY)
def cleanup_report() -> str:
    """Space that could be reclaimed: pacman's package cache, orphaned packages, the
    systemd journal and your ~/.cache. Reports only; nothing is deleted."""
    lines = []
    lines.append("pacman package cache: " + run(["du", "-sh", "/var/cache/pacman/pkg"]).split("\t")[0])
    orphans = run(["pacman", "-Qdtq"])
    orphan_list = [o for o in orphans.splitlines() if o and not o.startswith("(")]
    lines.append(f"orphaned packages: {len(orphan_list)}" + (f" ({', '.join(orphan_list[:15])})" if orphan_list else ""))
    lines.append("systemd journal: " + run(["journalctl", "--disk-usage"]))
    lines.append("~/.cache: " + run(["du", "-sh", str(Path.home() / ".cache")], timeout=60).split("\t")[0])
    lines.append("")
    lines.append("Commands the user could run (the assistant never runs these itself):")
    lines.append("  sudo paccache -rk2            # keep only the 2 newest versions of each package")
    lines.append("  sudo pacman -Rns $(pacman -Qdtq)   # remove orphaned packages (review the list first)")
    lines.append("  sudo journalctl --vacuum-size=200M")
    return "\n".join(lines)


if __name__ == "__main__":
    server.run()
