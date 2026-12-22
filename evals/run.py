"""Runs everyday sentences through the real model and finance server, against a
made-up sheet on this machine. Your own sheet is never contacted.

    .venv/bin/python evals/run.py [--set insights] [--model NAME] [--only TEXT] [--repeat N]

transactions.json holds changes to the sheet, checked against the rows after.
Add your own; `lumen-agent journal` shows the ones that needed correcting.
insights.json holds questions, checked for the tool used, the facts the answer
mentions, and numbers the tools never gave.
"""

from __future__ import annotations

import argparse
import datetime
import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import anyio

from lumen_agent import config
from lumen_agent.agent import Agent
from lumen_agent.dates import resolve_date

TYPES = ["Expense", "Income", "Investment", "Transfer"]
LISTS = {
    "Accounts": ["Bank", "Wallet", "Dhan"],
    "Expense Category": ["Food", "Travel", "Entertainment", "Shopping", "Education", "Laundry", "Bills",
                         "Stocks & Funds", "Miscellaneous"],
    "Income Category": ["Income", "Stocks & Funds"],
}


def starting_rows() -> list[dict[str, Any]]:
    rows = [
        (5, "Tea and snacks", "Expense", 45, "Bank", "Food"),
        (3, "Movie ticket", "Expense", 220, "Bank", "Entertainment"),
        (2, "Networks book", "Expense", 600, "Bank", "Education"),
        (1, "Bus fare", "Expense", 35, "Bank", "Travel"),
    ]
    today = datetime.date.today()
    return [
        {"id": i, "date": (today - datetime.timedelta(days=ago)).isoformat(), "description": d, "type": t,
         "amount": a, "account": acc, "category": c}
        for i, (ago, d, t, a, acc, c) in enumerate(rows, 1)
    ]


def history_rows() -> list[dict[str, Any]]:
    """Seven ordinary months, then a current month heavy on Swiggy with a fund sale."""
    today = datetime.date.today()
    rows: list[tuple[Any, ...]] = []
    month = today.replace(day=1)
    for back in range(7, -1, -1):
        start = month
        for _ in range(back):
            start = (start - datetime.timedelta(days=1)).replace(day=1)
        days = [d for d in (2, 5, 9, 14, 18, 23, 27) if back or d <= today.day]
        rows.append((start, "Allowance", "Income", 6000, "Bank", "Income"))
        rows.append((start.replace(day=3), "Hostel mess", "Expense", 1800, "Bank", "Food"))
        rows += [(start.replace(day=d), "Coffee", "Expense", 40, "Bank", "Food") for d in days]
        rows += [(start.replace(day=d), "Bus fare", "Expense", 35, "Wallet", "Travel") for d in days[::2]]
        rows.append((start.replace(day=4), "SIP", "Investment", 500, "Dhan", ""))
        if not back:
            rows += [(start.replace(day=min(d, today.day)), "Swiggy", "Expense", 450, "Bank", "Food") for d in (2, 4, 6, 8)]
            rows.append((start.replace(day=1), "Withdrawal: HDFC Flexi Cap", "Withdrawal", 2600, "", ""))
            rows.append((start.replace(day=1), "Fund withdrawal", "Income", 3334.5, "Bank", "Stocks & Funds"))
    return [
        {"id": i, "date": d.isoformat(), "description": desc, "type": t, "amount": a, "account": acc, "category": c}
        for i, (d, desc, t, a, acc, c) in enumerate(sorted(rows, key=lambda r: r[0]), 1)
    ]


class Sheet(BaseHTTPRequestHandler):
    rows: list[dict[str, Any]] = []

    def do_POST(self) -> None:
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            reply = {"success": True, "data": self.answer(request)}
        except ValueError as e:
            reply = {"success": False, "error": str(e)}
        body = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def answer(self, r: dict[str, Any]) -> Any:
        rows = Sheet.rows
        match r["action"]:
            case "options":
                return {"types": TYPES, "lists": LISTS}
            case "transactions":
                return [t for t in rows if r.get("from", "") <= t["date"] <= r.get("to", "9999")]
            case "recentTransactions":
                return sorted(rows, key=lambda t: (t["date"], t["id"]), reverse=True)[: r["limit"]]
            case "categories":
                totals: dict[str, float] = {}
                for t in rows:
                    if t["type"] == "Expense" and f"{datetime.date.fromisoformat(t['date']):%b %Y}" == r["month"]:
                        totals[t["category"]] = totals.get(t["category"], 0) + t["amount"]
                return totals
            case "monthSummary":
                sums = dict.fromkeys(TYPES, 0)
                for t in rows:
                    if f"{datetime.date.fromisoformat(t['date']):%b %Y}" == r["month"]:
                        sums[t["type"]] += t["amount"]
                return {"month": r["month"], "income": sums["Income"], "expense": sums["Expense"],
                        "investment": sums["Investment"], "cashRemaining": 0}
            case "addTransaction":
                row = {"id": max(t["id"] for t in rows) + 1, **self.row(r["transaction"])}
                rows.append(row)
                return row
            case "updateTransaction":
                old = next(t for t in rows if t["id"] == r["id"])
                old.update(self.row(r["transaction"]))
                return old
            case "deleteTransaction":
                rows[:] = [t for t in rows if t["id"] != r["id"]]
                return r["expected"]
        raise ValueError("Unknown action: " + r["action"])

    @staticmethod
    def row(t: dict[str, Any]) -> dict[str, Any]:
        move = t["type"] == "Transfer"
        return {**{k: t[k] for k in ("date", "description", "type", "amount")},
                "account": f"{t['fromAccount']} → {t['toAccount']}" if move else t["account"],
                "category": "Transfer" if move else t["category"]}

    def log_message(self, *args: Any) -> None:
        pass


def wrong_fields(row: dict[str, Any], want: dict[str, Any]) -> list[str]:
    want = dict(want)
    if "date" in want:
        want["date"] = resolve_date(want["date"], datetime.date.today())[0].isoformat()
    return [f"{k}: got {row[k]!r}, wanted {v!r}" for k, v in want.items() if row[k] != v]


def problems(case: dict[str, Any], before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[str]:
    """What differs between the sheet after the request and what the sentence asked for."""
    old, new = {t["id"]: t for t in before}, {t["id"]: t for t in after}
    added = [t for i, t in new.items() if i not in old]
    changed = [i for i in old if i in new and old[i] != new[i]]
    removed = [i for i in old if i not in new]
    expect_changed = [case["edit"]] if "edit" in case else []
    expect_removed = [case["delete"]] if "delete" in case else []
    wants = case.get("want_all") or ([case["want"]] if "want" in case and "edit" not in case else [])

    found = []
    if len(added) != len(wants):
        found.append(f"added {len(added)} rows, wanted {len(wants)}")
    if changed != expect_changed:
        found.append(f"changed {changed}, wanted {expect_changed}")
    if removed != expect_removed:
        found.append(f"deleted {removed}, wanted {expect_removed}")
    if found:
        return found
    if "edit" in case:
        return wrong_fields(new[case["edit"]], case["want"])
    order = sorted(added, key=lambda t: t["amount"]), sorted(wants, key=lambda w: w["amount"])
    return [p for row, want in zip(*order) for p in wrong_fields(row, want)]


async def main(args: argparse.Namespace) -> None:
    cases = json.loads((Path(__file__).parent / f"{args.set}.json").read_text())
    fresh = history_rows if args.set == "insights" else starting_rows
    cases = [c for c in cases if args.only.lower() in c["say"].lower()] * args.repeat
    http = HTTPServer(("127.0.0.1", 0), Sheet)
    threading.Thread(target=http.serve_forever, daemon=True).start()

    cfg = config.load()
    cfg.model = args.model or cfg.model
    cfg.finance_url = f"http://127.0.0.1:{http.server_port}"
    cfg.finance_account = "Bank"
    cfg.medicine_url = ""
    cfg.journal_file = None

    async def approve(name: str, _: dict[str, Any], summary: str | None) -> bool:
        return name in ("add_transaction", "edit_transaction", "delete_transaction")

    calls: list[str] = []
    passed, seconds = 0, []
    with tempfile.TemporaryDirectory() as folder:
        cfg.finance_key_file = Path(folder) / "key"
        cfg.finance_key_file.write_text("eval")
        async with Agent(cfg, approve, lambda n, a: calls.append(f"{n} {json.dumps(a, ensure_ascii=False)}")) as agent:
            for case in cases:
                Sheet.rows = fresh()
                before = [dict(t) for t in Sheet.rows]
                agent.reset()
                calls.clear()
                start = time.monotonic()
                answer = await agent.ask(case["say"])
                seconds.append(time.monotonic() - start)
                if "tools" in case:
                    used = [c.split()[0] for c in calls]
                    found = [] if used and used[0] in case["tools"] else [f"used {used}, wanted one of {case['tools']}"]
                    found += [f"answer doesn't mention {m!r}" for m in case.get("mentions", []) if m.lower() not in answer.lower()]
                    found += ["answer has numbers no tool gave"] if "Not found in the data" in answer else []
                    found += [] if Sheet.rows == before else ["the sheet changed"]
                else:
                    found = problems(case, before, Sheet.rows)
                passed += not found
                print(f"{'FAIL' if found else 'ok  '} {seconds[-1]:5.1f}s  {case['say']}", flush=True)
                if found:
                    print("       " + "\n       ".join([*found, *calls, "answer: " + answer]), flush=True)
    http.shutdown()
    if cases:
        print(f"\n{cfg.model}: {passed}/{len(cases)} correct, median {sorted(seconds)[len(seconds) // 2]:.1f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", default="transactions", choices=["transactions", "insights"])
    parser.add_argument("--model", default="")
    parser.add_argument("--only", default="", help="run only the sentences containing this text")
    parser.add_argument("--repeat", type=int, default=1, help="run the list this many times; answers vary")
    anyio.run(main, parser.parse_args())
