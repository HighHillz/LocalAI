"""MCP server for file access, limited to an allow-list of folders.

The allowed folders arrive in LUMEN_AGENT_ROOTS (os.pathsep-separated) from the
agent, which reads them from its config. Every path is resolved (symlinks
included) before the check, so `..` or a link pointing outside can't escape.
Reading is marked read-only; writing is not, so the agent asks before it runs.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

READ_ONLY = ToolAnnotations(read_only_hint=True)
WRITES = ToolAnnotations(read_only_hint=False, destructive_hint=True)

MAX_LIST = 200
MAX_MATCHES = 100


class OutsideRoots(ValueError):
    pass


def roots_from_env() -> list[Path]:
    raw = os.environ.get("LUMEN_AGENT_ROOTS", "")
    return [Path(p).expanduser().resolve() for p in raw.split(os.pathsep) if p]


def resolve_inside(path: str, roots: list[Path]) -> Path:
    """The fully resolved path, or OutsideRoots if it lands outside every allowed folder."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        if not roots:
            raise OutsideRoots("no folders are allowed")
        p = roots[0] / p
    resolved = p.resolve()
    for root in roots:
        if resolved == root or resolved.is_relative_to(root):
            return resolved
    allowed = ", ".join(str(r) for r in roots) or "none"
    raise OutsideRoots(f"{resolved} is outside the allowed folders ({allowed})")


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


server = MCPServer("files", log_level="WARNING")
ROOTS = roots_from_env()
MAX_READ = int(os.environ.get("LUMEN_AGENT_MAX_READ", "200000"))


@server.tool(annotations=READ_ONLY)
def allowed_folders() -> list[str]:
    """The folders this assistant is allowed to access."""
    return [str(r) for r in ROOTS]


@server.tool(annotations=READ_ONLY)
def list_dir(path: str) -> str:
    """List a folder's contents: one entry per line with type and size."""
    p = resolve_inside(path, ROOTS)
    if not p.is_dir():
        return f"Not a folder: {p}"
    entries = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
    lines = []
    for e in entries[:MAX_LIST]:
        if e.is_dir():
            lines.append(f"[dir]  {e.name}/")
        else:
            lines.append(f"[file] {e.name}  ({human_size(e.stat().st_size)})")
    if len(entries) > MAX_LIST:
        lines.append(f"... and {len(entries) - MAX_LIST} more")
    return "\n".join(lines) or "(empty folder)"


@server.tool(annotations=READ_ONLY)
def read_file(path: str) -> str:
    """Read a text file. Large or binary files are refused."""
    p = resolve_inside(path, ROOTS)
    if not p.is_file():
        return f"Not a file: {p}"
    size = p.stat().st_size
    if size > MAX_READ:
        return f"Refused: {p} is {human_size(size)}, over the {human_size(MAX_READ)} read limit."
    data = p.read_bytes()
    if b"\0" in data[:4096]:
        return f"Refused: {p} looks like a binary file."
    return data.decode("utf-8", errors="replace")


@server.tool(annotations=READ_ONLY)
def search_files(pattern: str, folder: str = "") -> str:
    """Find files by name pattern (glob, e.g. '*.pdf' or 'report*') under a folder, recursively.
    An empty folder searches every allowed folder."""
    bases = [resolve_inside(folder, ROOTS)] if folder else ROOTS
    matches: list[str] = []
    for base in bases:
        for m in base.rglob(pattern):
            try:
                resolve_inside(str(m), ROOTS)
            except OutsideRoots:
                continue
            matches.append(str(m))
            if len(matches) >= MAX_MATCHES:
                return "\n".join(matches) + f"\n... stopped at {MAX_MATCHES} matches"
    return "\n".join(matches) or "No matches."


@server.tool(annotations=READ_ONLY)
def file_info(path: str) -> str:
    """Size, type and last-modified time of a file or folder."""
    import datetime

    p = resolve_inside(path, ROOTS)
    if not p.exists():
        return f"Does not exist: {p}"
    st = p.stat()
    kind = "folder" if p.is_dir() else "file"
    modified = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
    return f"{p}\ntype: {kind}\nsize: {human_size(st.st_size)}\nmodified: {modified}"


@server.tool(annotations=WRITES)
def write_file(path: str, content: str, overwrite: bool = False) -> str:
    """Write a text file. Refuses to replace an existing file unless overwrite is true."""
    p = resolve_inside(path, ROOTS)
    if p.exists() and not overwrite:
        return f"Refused: {p} already exists. Ask the user before overwriting."
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Wrote {human_size(len(content.encode()))} to {p}"


if __name__ == "__main__":
    server.run()
