"""Terminal front end.

    lumen-agent                 interactive chat (/reset clears it, /tools lists tools)
    lumen-agent ask "question"  one question, one answer
    lumen-agent journal         the changes it proposed, and what you said to them
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import anyio

from . import config, journal
from .agent import Agent

DIM, BOLD, RESET = "\033[2m", "\033[1m", "\033[0m"


def show_args(args: dict[str, Any]) -> str:
    text = json.dumps(args, ensure_ascii=False)
    return text if len(text) <= 300 else text[:300] + "…"


async def confirm(name: str, args: dict[str, Any], summary: str | None) -> bool | str:
    """True for yes, False for no, and anything else typed is passed on as a correction."""
    print(f"\n{summary}" if summary else f"\n{BOLD}Approve {name}?{RESET} {show_args(args)}")
    answer = (await anyio.to_thread.run_sync(lambda: input("  [y/N, or say what to change] "))).strip()
    if answer.lower() in ("y", "yes"):
        return True
    return False if answer.lower() in ("", "n", "no") else answer


def notify(name: str, args: dict[str, Any]) -> None:
    print(f"{DIM}  → {name} {show_args(args)}{RESET}", file=sys.stderr)


async def chat(agent: Agent) -> None:
    print(f"{DIM}lumen-agent on {agent.cfg.model}. /tools, /reset, or Ctrl+D to quit.{RESET}")
    while True:
        try:
            text = await anyio.to_thread.run_sync(lambda: input(f"\n{BOLD}you ›{RESET} "))
        except EOFError:
            print()
            return
        text = text.strip()
        if not text:
            continue
        if text == "/reset":
            agent.reset()
            print(f"{DIM}Conversation cleared.{RESET}")
            continue
        if text == "/tools":
            for name, ref in agent.tools.items():
                if name in agent.committers():
                    continue
                tag = "read-only" if ref.read_only else "asks first"
                print(f"  {name:<18} {DIM}{tag}{RESET}")
            continue
        print(f"\n{await agent.ask(text)}")


def show_journal(count: int) -> None:
    entries = journal.read(journal.journal_path())
    for e in entries[-count:]:
        print(f"{e['time']}  {e['outcome']:<9}  {e['tool']}\n  you: {e['request']}\n  {DIM}{e['result']}{RESET}")
    if not entries:
        print("Nothing recorded yet.")


async def run(args: argparse.Namespace) -> None:
    cfg = config.load()
    if args.model:
        cfg.model = args.model
    async with Agent(cfg, confirm=confirm, notify=notify) as agent:
        if args.command == "ask":
            print(await agent.ask(" ".join(args.question)))
        else:
            await chat(agent)


def main() -> None:
    parser = argparse.ArgumentParser(prog="lumen-agent", description="Local desktop agent on Ollama.")
    parser.add_argument("--model", help="override the model from the config")
    sub = parser.add_subparsers(dest="command")
    ask = sub.add_parser("ask", help="ask one question and exit")
    ask.add_argument("question", nargs="+")
    log = sub.add_parser("journal", help="show recent proposed changes and their outcome")
    log.add_argument("-n", "--count", type=int, default=20)
    args = parser.parse_args()
    if args.command == "journal":
        show_journal(args.count)
        return
    try:
        anyio.run(run, args)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
