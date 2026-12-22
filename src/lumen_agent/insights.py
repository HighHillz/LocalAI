"""Facts about the user's money, worked out here so the model only explains them.

Each function takes the sheet's transactions and returns short text that states
every number the model may need, already calculated. Spending means Expense rows.
Income is money in. Investment and Withdrawal only change the form money takes:
a Withdrawal records the invested amount taken out of a fund, and the "Stocks &
Funds" Income that follows it records the cash received, so their difference is
the profit or loss on that sale.
"""

from __future__ import annotations

import collections
import datetime
import re
import statistics
from typing import Any

from .dates import Period, month_period

Row = dict[str, Any]

PROCEEDS = re.compile(r"stock|fund|invest", re.I)  # the Income category for money from a sale
PAIR_DAYS = 7  # how long after a Withdrawal its proceeds may be recorded
NOTABLE_RUPEES = 300  # a category change smaller than this isn't worth mentioning
NOTABLE_SHARE = 0.4  # nor one under 40% of the usual amount
MAX_CATEGORIES = 8


def rs(x: float) -> str:
    """₹2,940 or ₹1,176.29: paise only when there are some."""
    sign = "-" if x < 0 else ""
    x = abs(x)
    return f"{sign}₹{x:,.0f}" if abs(x - round(x)) < 0.005 else f"{sign}₹{x:,.2f}"


def change(now: float, before: float) -> str:
    diff = now - before
    if abs(diff) < 0.005:
        return "no change"
    sign = "+" if diff > 0 else "-"
    share = f", {sign}{abs(diff) / before:.0%}" if before else ", none before"
    return f"{sign}{rs(abs(diff))}{share}"


def within(rows: list[Row], p: Period) -> list[Row]:
    return [r for r in rows if p.holds(r["date"])]


def total(rows: list[Row], type: str) -> float:
    return round(sum(r["amount"] for r in rows if r["type"] == type), 2)


def category(row: Row) -> str:
    return str(row["category"] or "").strip() or "Uncategorized"


def by_category(rows: list[Row]) -> collections.Counter[str]:
    sums: collections.Counter[str] = collections.Counter()
    for r in rows:
        if r["type"] == "Expense":
            sums[category(r)] += r["amount"]
    return sums


def key(description: Any) -> str:
    """Descriptions that differ only in case, spacing or punctuation count as one."""
    return " ".join(re.findall(r"[a-z]+", str(description).lower())) or str(description).strip().lower()


def drivers(now: list[Row], before: list[Row], cat: str) -> str:
    """The descriptions that account for most of a category's change."""
    sums: dict[str, list[float]] = collections.defaultdict(lambda: [0.0, 0.0, 0, 0])
    names: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for side, rows in ((0, now), (1, before)):
        for r in rows:
            if r["type"] == "Expense" and category(r) == cat:
                k = key(r["description"])
                sums[k][side] += r["amount"]
                sums[k][side + 2] += 1
                names[k][str(r["description"]).strip()] += 1
    diff = sum(s[0] - s[1] for s in sums.values())
    ranked = sorted(sums.items(), key=lambda kv: abs(kv[1][0] - kv[1][1]), reverse=True)
    shown = [
        f"{names[k].most_common(1)[0][0]} {s[2]:.0f}× {rs(s[0])} vs {s[3]:.0f}× {rs(s[1])}"
        for k, s in ranked[:2]
        if diff and (s[0] - s[1]) * diff > 0 and abs(s[0] - s[1]) >= 0.25 * abs(diff)
    ]
    return f"; mostly {', '.join(shown)}" if shown else ""


def sales(rows: list[Row]) -> tuple[list[tuple[list[Row], Row]], list[Row]]:
    """Investments sold: each "Stocks & Funds" Income with the Withdrawals recorded up
    to a week before it, and the Withdrawals that have no proceeds recorded yet."""
    done: list[tuple[list[Row], Row]] = []
    waiting: list[Row] = []
    for r in sorted(rows, key=lambda r: (str(r["date"]), str(r["id"]))):
        if r["type"] == "Withdrawal":
            waiting.append(r)
        elif r["type"] == "Income" and PROCEEDS.search(category(r)):
            day = datetime.date.fromisoformat(str(r["date"]))
            sold = [w for w in waiting if 0 <= (day - datetime.date.fromisoformat(str(w["date"]))).days <= PAIR_DAYS]
            waiting = [w for w in waiting if w not in sold]
            done.append((sold, r))
    return done, waiting


def sale_lines(rows: list[Row], p: Period) -> list[str]:
    done, waiting = sales(rows)
    lines = []
    for sold, proceeds in done:
        if not p.holds(proceeds["date"]) or not sold:
            continue
        cost = round(sum(w["amount"] for w in sold), 2)
        gain = round(proceeds["amount"] - cost, 2)
        what = ", ".join(str(w["description"]).removeprefix("Withdrawal:").strip() for w in sold)
        result = "profit" if gain >= 0 else "loss"
        lines.append(
            f"sold {rs(cost)} of investments ({what}) for {rs(proceeds['amount'])} on {proceeds['date']}: "
            f"{result} {rs(abs(gain))} ({gain / cost:+.1%})"
        )
    for w in waiting:
        if p.holds(w["date"]):
            lines.append(f"withdrew {rs(w['amount'])} from {w['description']} on {w['date']}; the cash received isn't recorded yet")
    return lines


def aligned(a: Period, b: Period) -> tuple[Period, Period]:
    """If either period isn't over yet, both are cut to the same number of days, so
    "this month so far" is compared with the same days of last month."""
    if not (a.partial or b.partial) or a.days == b.days:
        return a, b
    days = min(a.days, b.days)
    return a.first(days), b.first(days)


def compare(rows: list[Row], a: Period, b: Period) -> str:
    a, b = aligned(a, b)
    now, before = within(rows, a), within(rows, b)
    lines = [f"{a.label} ({a.days} days) compared with {b.label} ({b.days} days):"]
    for name, type in (("spent", "Expense"), ("income", "Income"), ("invested", "Investment")):
        x, y = total(now, type), total(before, type)
        if x or y:
            lines.append(f"{name}: {rs(x)} vs {rs(y)} ({change(x, y)})")
    x, y = by_category(now), by_category(before)
    cats = sorted(x.keys() | y.keys(), key=lambda c: abs(x[c] - y[c]), reverse=True)
    if cats:
        lines.append("spending by category, biggest change first:")
    for c in cats[:MAX_CATEGORIES]:
        lines.append(f"  {c}: {rs(x[c])} vs {rs(y[c])} ({change(x[c], y[c])}){drivers(now, before, c)}")
    if len(cats) > MAX_CATEGORIES:
        lines.append(f"  ({len(cats) - MAX_CATEGORIES} smaller changes not shown)")
    for p, label in ((a, a.label), (b, b.label)):
        lines += [f"{label}: {s}" for s in sale_lines(rows, p)]
    if len(lines) == 1:
        lines.append("no transactions in either period")
    return "\n".join(lines)


def usual_months(rows: list[Row], p: Period, count: int, today: datetime.date) -> list[list[Row]]:
    """For each of the `count` whole months before p's month that come after the
    first recorded transaction, its rows from the same days of the month as p."""
    first = min((str(r["date"]) for r in rows), default="9999")
    found = []
    month = p.start.replace(day=1)
    for _ in range(count):
        month = (month - datetime.timedelta(days=1)).replace(day=1)
        whole = month_period(month.year, month.month, today)
        if whole.end.isoformat() < first:
            break
        days = p.end.day if p.partial else whole.days
        found.append(within(rows, whole.first(days)))
    return found


def month_report(rows: list[Row], p: Period, count: int, today: datetime.date) -> str:
    now = within(rows, p)
    spent, income, invested = total(now, "Expense"), total(now, "Income"), total(now, "Investment")
    proceeds = sum(r["amount"] for r in now if r["type"] == "Income" and PROCEEDS.search(category(r)))
    expenses = [r for r in now if r["type"] == "Expense"]
    span = f"{p.start:%d %b} – {p.end:%d %b}, {p.days} days"
    lines = [f"{p.label} ({span}):"]
    lines.append(f"spent {rs(spent)} on {len(expenses)} expense{'s' * (len(expenses) != 1)}")
    if income:
        part = f" ({rs(proceeds)} of it from selling investments)" if proceeds else ""
        lines.append(f"income {rs(income)}{part}; spent {spent / income:.0%} of income")
    if invested:
        lines.append(f"invested {rs(invested)}")
    lines.append(f"cash left (income - spent - invested): {rs(income - spent - invested)}")

    past = usual_months(rows, p, count, today)
    if past:
        totals = [total(m, "Expense") for m in past]
        usual = statistics.median(totals)
        days = f"the first {p.days} days of a month" if p.partial else "a month"
        lines.append(
            f"usual spending for {days}: {rs(usual)} (median of the last {len(past)} months, "
            f"from {rs(min(totals))} to {rs(max(totals))}); this {'period' if p.partial else 'month'}: {change(spent, usual)}"
        )
        cats = by_category(now)
        usual_cats = {c: statistics.median(by_category(m)[c] for m in past) for c in set(cats).union(*map(by_category, past))}
        notable = sorted(
            (c for c, u in usual_cats.items()
             if abs(cats[c] - u) >= NOTABLE_RUPEES and (not u or abs(cats[c] - u) / u >= NOTABLE_SHARE)),
            key=lambda c: abs(cats[c] - usual_cats[c]),
            reverse=True,
        )
        for c in notable[:4]:
            lines.append(f"  {c}: {rs(cats[c])}, usually {rs(usual_cats[c])} ({change(cats[c], usual_cats[c])})")
        counts = [sum(r["type"] == "Expense" for r in m) for m in past]
        if statistics.median(counts) >= 5 and len(expenses) < 0.6 * statistics.median(counts):
            lines.append(
                f"only {len(expenses)} expense{'s' * (len(expenses) != 1)} recorded, usually about {statistics.median(counts):.0f} "
                "by this point; some may not be logged yet"
            )
    else:
        lines.append("no earlier months to compare with")
    if expenses:
        lines.append("biggest expenses:")
        lines += [
            f"  {r['date']}  {rs(r['amount'])}  {r['description']} ({category(r)})"
            for r in sorted(expenses, key=lambda r: r["amount"], reverse=True)[:3]
        ]
    lines += sale_lines(rows, p)
    return "\n".join(lines)


def categories_report(rows: list[Row], p: Period) -> str:
    sums = by_category(within(rows, p))
    if not sums:
        return f"No expenses recorded for {p.label}."
    spent = sum(sums.values())
    lines = [f"expenses by category, {p.label} ({p.days} days):"]
    lines += [f"  {c}: {rs(a)} ({a / spent:.0%})" for c, a in sums.most_common()]
    lines.append(f"  total: {rs(spent)}")
    return "\n".join(lines)
