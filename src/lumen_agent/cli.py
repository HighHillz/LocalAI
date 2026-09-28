"""Terminal front end.

    lumen-agent                 interactive chat (/reset clears it, /tools lists tools)
    lumen-agent ask "question"  one question, one answer
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import anyio

from . import config
from .agent import Agent

DIM, BOLD, RESET = "\033[2m", "\033[1m", "\033[0m"


def show_args(args: dict[str, Any]) -> str:
    text = json.dumps(args, ensure_ascii=False)
    return text if len(text) <= 300 else text[:300] + "…"


async def confirm(name: str, args: dict[str, Any]) -> bool:
    print(f"\n{BOLD}Approve {name}?{RESET} {show_args(args)}")
    answer = await anyio.to_thread.run_sync(lambda: input("  [y/N] "))
    return answer.strip().lower() in ("y", "yes")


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
                tag = "read-only" if ref.read_only else "asks first"
                print(f"  {name:<18} {DIM}{tag}{RESET}")
            continue
        print(f"\n{await agent.ask(text)}")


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
    args = parser.parse_args()
    try:
        anyio.run(run, args)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
