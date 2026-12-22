import datetime

from lumen_agent import insights
from lumen_agent.dates import resolve_period

TODAY = datetime.date(2026, 12, 10)
N = iter(range(1, 10_000))


def row(date, amount, description="Coffee", category="Food", type="Expense", account="Bank"):
    return {"id": next(N), "date": date, "description": description, "type": type,
            "amount": amount, "account": account, "category": category}


def history():
    """Six ordinary months, then a December with a lot of Swiggy."""
    rows = []
    for month in range(6, 12):
        for day in (2, 5, 8, 20):
            rows.append(row(f"2026-{month:02}-{day:02}", 100))
        rows.append(row(f"2026-{month:02}-03", 500, "Rent share", "Bills"))
        rows.append(row(f"2026-{month:02}-01", 3000, "Allowance", "Income", "Income"))
    rows += [row("2026-12-02", 100), row("2026-12-05", 100), row("2026-12-03", 500, "Rent share", "Bills")]
    rows += [row(f"2026-12-0{d}", 400, "Swiggy") for d in (4, 6, 7)]
    rows.append(row("2026-12-01", 3000, "Allowance", "Income", "Income"))
    return rows


def period(text):
    return resolve_period(text, TODAY)


def test_rupees():
    assert insights.rs(2940) == "₹2,940"
    assert insights.rs(1176.29) == "₹1,176.29"
    assert insights.change(2940, 2130) == "+₹810, +38%"
    assert insights.change(0, 400) == "-₹400, -100%"
    assert insights.change(400, 0) == "+₹400, none before"


def test_this_month_so_far_is_compared_with_the_same_days_of_last_month():
    text = insights.compare(history(), period("this month"), period("last month"))
    lines = text.splitlines()
    assert lines[0] == "01 Dec – 10 Dec 2026 (10 days) compared with 01 Nov – 10 Nov 2026 (10 days):"
    assert "spent: ₹1,900 vs ₹800 (+₹1,100, +138%)" in lines
    assert lines[lines.index("spending by category, biggest change first:") + 1] == (
        "  Food: ₹1,400 vs ₹300 (+₹1,100, +367%); mostly Swiggy 3× ₹1,200 vs 0× ₹0"
    )


def test_month_report_against_usual():
    text = insights.month_report(history(), period("this month"), 6, TODAY)
    assert "spent ₹1,900 on 6 expenses" in text
    assert "usual spending for the first 10 days of a month: ₹800 (median of the last 6 months, from ₹800 to ₹800)" in text
    assert "  Food: ₹1,400, usually ₹300 (+₹1,100, +367%)" in text
    assert "Bills" not in text.split("biggest expenses:")[0].split("this period")[1]
    assert text.splitlines()[-3:] == [
        "  2026-12-03  ₹500  Rent share (Bills)",
        "  2026-12-04  ₹400  Swiggy (Food)",
        "  2026-12-06  ₹400  Swiggy (Food)",
    ]


def test_usual_ignores_months_before_the_first_transaction():
    text = insights.month_report(history(), period("July 2026"), 6, TODAY)
    assert "median of the last 1 months" in text


def test_few_entries_are_pointed_out():
    rows = [r for r in history() if not (r["date"] >= "2026-12-01" and r["type"] == "Expense")]
    rows.append(row("2026-12-09", 50))
    rows += [row(f"2026-{m:02}-0{d}", 10) for m in range(6, 12) for d in (1, 2, 3, 4)]
    assert "only 1 expense recorded, usually about 8 by this point" in insights.month_report(rows, period("this month"), 6, TODAY)


def test_a_sale_is_paired_with_its_withdrawals():
    rows = [
        row("2026-12-03", 1500, "ETF Investment", "", "Investment", "Dhan"),
        row("2026-12-10", 5000, "Withdrawal: ICICI Prudential Blue Chip", "", "Withdrawal", ""),
        row("2026-12-10", 2600, "Withdrawal: HDFC Flexi Cap", "", "Withdrawal", ""),
        row("2026-12-10", 8334.68, "Fund withdrawal", "Stocks & Funds", "Income"),
        row("2026-12-10", 900, "Withdrawal: Some Fund", "", "Withdrawal", ""),
    ]
    lines = insights.sale_lines(rows, period("this month"))
    assert lines[0] == (
        "sold ₹7,600 of investments (ICICI Prudential Blue Chip, HDFC Flexi Cap) for ₹8,334.68 "
        "on 2026-12-10: profit ₹734.68 (+9.7%)"
    )
    assert "₹900" in lines[1] and "isn't recorded yet" in lines[1]
    report = insights.month_report(rows, period("this month"), 6, TODAY)
    assert "income ₹8,334.68 (₹8,334.68 of it from selling investments)" in report
    assert "invested ₹1,500" in report


def test_a_loss():
    rows = [row("2026-12-01", 1000, "Withdrawal: X", "", "Withdrawal"), row("2026-12-02", 950, "Sale", "Stocks & Funds", "Income")]
    assert insights.sale_lines(rows, period("this month"))[0].endswith("loss ₹50 (-5.0%)")
