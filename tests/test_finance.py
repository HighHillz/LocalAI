import datetime
import json

import anyio
import httpx
import pytest

from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from lumen_agent.servers import finance
from lumen_agent.servers.finance import SheetError


def replies(monkeypatch, *answers):
    """Makes httpx.post return (or raise) each answer in turn, and records the bodies sent."""
    sent = []
    queue = list(answers)

    def fake_post(url, json, **kwargs):
        sent.append(json)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(finance.httpx, "post", fake_post)
    return sent


def test_post_returns_data_and_sends_the_key(monkeypatch):
    monkeypatch.setattr(finance, "KEY", "k")
    sent = replies(monkeypatch, httpx.Response(200, json={"success": True, "data": {"a": 1}}))
    assert finance.post("summary", month=None) == {"a": 1}
    assert sent == [{"apiKey": "k", "action": "summary"}]


def test_post_raises_the_scripts_error(monkeypatch):
    replies(monkeypatch, httpx.Response(200, json={"success": False, "error": "Unauthorized"}))
    with pytest.raises(SheetError, match="^Unauthorized$"):
        finance.post("summary")


def test_post_explains_a_sign_in_page(monkeypatch):
    replies(monkeypatch, httpx.Response(200, text="<!DOCTYPE html><html>Sign in</html>"))
    with pytest.raises(SheetError, match="access setting"):
        finance.post("summary")


def test_post_retries_one_network_error(monkeypatch):
    sent = replies(
        monkeypatch,
        httpx.ConnectError("down"),
        httpx.Response(200, json={"success": True, "data": [1]}),
    )
    assert finance.post("recentTransactions", limit=3) == [1]
    assert len(sent) == 2


def test_post_gives_up_after_two_network_errors(monkeypatch):
    replies(monkeypatch, httpx.ConnectError("down"), httpx.ConnectError("down"))
    with pytest.raises(SheetError, match="couldn't reach"):
        finance.post("summary")


def test_spending_by_category_sorts_and_totals(monkeypatch):
    rows = [
        {"date": "2026-09-03", "type": "Expense", "amount": 900, "category": "Travel"},
        {"date": "2026-09-04", "type": "Expense", "amount": 4200, "category": "Food"},
        {"date": "2026-09-05", "type": "Expense", "amount": 2400, "category": "Bills"},
        {"date": "2026-09-06", "type": "Income", "amount": 9999, "category": "Income"},
        {"date": "2026-10-01", "type": "Expense", "amount": 50, "category": "Food"},
    ]
    monkeypatch.setattr(finance, "rows_between", lambda *a: (rows, True))
    assert finance.spending_by_category("September 2026").splitlines() == [
        "expenses by category, September 2026 (30 days):",
        "  Food: ₹4,200 (56%)",
        "  Bills: ₹2,400 (32%)",
        "  Travel: ₹900 (12%)",
        "  total: ₹7,500",
    ]


def test_only_the_tools_that_change_the_sheet_ask_first():
    tools = {t.name: t for t in anyio.run(finance.server.list_tools)}
    asks_first = {n for n, t in tools.items() if not (t.annotations and t.annotations.read_only_hint)}
    pairs = {n: t.meta["commit"] for n, t in tools.items() if t.meta and "commit" in t.meta}
    assert pairs == {
        "add_transaction": "commit_add",
        "edit_transaction": "commit_edit",
        "delete_transaction": "commit_delete",
    }
    assert asks_first == pairs.keys() | set(pairs.values())


def test_options_shows_only_accounts_and_categories(monkeypatch):
    monkeypatch.setattr(
        finance,
        "post",
        lambda action, **p: {
            "types": ["Expense", "Income", "Investment", "Transfer"],
            "lists": {"Categories": ["Food"], "Types": ["Income"], "Accounts": ["Bank"], "Months": ["Sep 2026"]},
        },
    )
    assert finance.transaction_options().splitlines() == [
        "types: Expense, Income, Investment, Transfer",
        "Categories: Food",
        "Accounts: Bank",
    ]


def test_sheet_errors_reach_the_model(monkeypatch):
    replies(monkeypatch, httpx.Response(200, json={"success": False, "error": "Unknown account."}))

    async def call():
        with pytest.raises(ToolError) as e:
            await finance.server.call_tool("finance_overview", {})
        return e.value

    error = anyio.run(call)
    assert not isinstance(error, UnexpectedToolError)
    assert "Unknown account." in str(error)


ROWS = [
    {"id": 1, "date": "2026-12-01", "description": "Coffee", "type": "Expense", "amount": 40, "account": "Bank", "category": "Food"},
    {"id": 2, "date": "2026-12-02", "description": "Zine from stall", "type": "Expense", "amount": 90, "account": "Wallet", "category": "Shopping"},
    {"id": 3, "date": "2026-12-03", "description": "Fund setup", "type": "Transfer", "amount": 500, "account": "Bank → Dhan", "category": "Transfer"},
]
LISTS = {
    "Accounts": ["Bank", "Wallet", "Dhan"],
    "Expense Category": ["Food", "Travel", "Shopping", "Stocks & Funds", "Miscellaneous"],
    "Income Category": ["Income", "Stocks & Funds"],
}


@pytest.fixture
def sheet(monkeypatch):
    """A sheet with ROWS in it; returns the writes sent to it."""
    writes = []

    def fake_post(action, **params):
        if action == "options":
            return {"types": ["Expense", "Income", "Investment", "Transfer"], "lists": LISTS}
        if action == "transactions":
            return [t for t in ROWS if (params["from"] or "") <= t["date"] <= (params["to"] or "9999")]
        writes.append((action, params))
        return {"id": 4, **finance.as_row(params["transaction"])} if "transaction" in params else params["expected"]

    monkeypatch.setattr(finance, "post", fake_post)
    monkeypatch.setattr(finance, "_options", {})
    monkeypatch.setattr(finance, "DEFAULT_ACCOUNT", "Bank")
    return writes


def planned(text):
    data = json.loads(text)
    return data["args"], data["summary"]


def test_an_expense_needs_only_an_amount_and_a_description(sheet):
    args, summary = planned(finance.add_transaction(50, "Coffee"))
    assert args["transaction"] == {
        "date": datetime.date.today().isoformat(), "description": "Coffee", "type": "Expense",
        "amount": 50, "account": "Bank", "category": "Food",
    }
    assert "₹50.00" in summary and sheet == []


def test_category_comes_from_the_model_then_history_then_keywords(sheet):
    def category(description, **kw):
        args, summary = planned(finance.add_transaction(50, description, date="today", **kw))
        return args["transaction"]["category"], "←" in summary

    assert category("Zine") == ("Shopping", False)
    assert category("Metro") == ("Travel", False)
    assert category("Gift") == ("Miscellaneous", True)
    assert category("Coffee", category="travel") == ("Travel", True)
    assert category("Coffee", category="Beverages") == ("Food", False)
    assert category("Credit interest", type="Income", category="Food") == ("Income", False)
    assert category("Index units", type="Investment") == ("Stocks & Funds", False)
    assert category("Gift", category="Income") == ("Miscellaneous", True)  # not an expense category


def test_a_transfer_starts_from_the_default_account(sheet):
    for type in ("Transfer", "Expense"):  # the model sometimes calls a transfer an expense
        args, _ = planned(finance.add_transaction(5000, "Fund setup", type=type, to_account="dhan"))
        t = args["transaction"]
        assert (t["type"], t["fromAccount"], t["toAccount"]) == ("Transfer", "Bank", "Dhan")


def test_an_expense_takes_its_account_from_from_account(sheet):
    args, _ = planned(finance.add_transaction(120, "Auto", from_account="Wallet"))
    assert args["transaction"]["account"] == "Wallet"


def test_bad_values_are_refused_before_the_user_is_asked(sheet):
    with pytest.raises(SheetError, match="Choose one of: Bank, Wallet, Dhan"):
        finance.add_transaction(50, "Coffee", account="Savings")
    with pytest.raises(SheetError, match="Transfer needs"):
        finance.add_transaction(50, "Move", type="Transfer")
    with pytest.raises(SheetError, match="can't tell which date"):
        finance.add_transaction(50, "Coffee", date="sometime")


def test_edit_shows_and_sends_only_what_changes(sheet):
    args, summary = planned(finance.edit_transaction("1", amount=60))
    assert "40 → 60" in summary and "Food →" not in summary
    assert args["expected"] == ROWS[0]
    assert args["transaction"] == {**{k: v for k, v in ROWS[0].items() if k != "id"}, "amount": 60}
    with pytest.raises(SheetError, match="already has"):
        finance.edit_transaction("1", amount=40)
    with pytest.raises(SheetError, match="no transaction #9"):
        finance.edit_transaction("#9", amount=40)


def test_editing_a_transfer_keeps_its_accounts(sheet):
    args, _ = planned(finance.edit_transaction("3", amount=700))
    assert (args["transaction"]["fromAccount"], args["transaction"]["toAccount"]) == ("Bank", "Dhan")


def test_editing_an_older_transfer_written_with_a_plain_arrow(sheet, monkeypatch):
    old = {**ROWS[2], "account": "Bank > Dhan"}
    monkeypatch.setattr(finance, "rows_between", lambda *a: ([old], True))
    args, _ = planned(finance.edit_transaction("3", amount=700))
    assert (args["transaction"]["fromAccount"], args["transaction"]["toAccount"]) == ("Bank", "Dhan")


def test_delete_plans_the_row_it_will_remove(sheet):
    args, summary = planned(finance.delete_transaction("the zine"))
    assert "Zine" in summary and args == {"id": 2, "expected": ROWS[1]} and sheet == []
    assert finance.commit_delete(**args).startswith("Deleted #2")
    assert sheet[0][0] == "deleteTransaction"


def test_find_transactions(sheet):
    assert finance.find_transactions("food").startswith("#1 ")
    assert [l.split()[0] for l in finance.find_transactions(start="2026-12-02").splitlines()] == ["#3", "#2"]
    assert finance.find_transactions(amount=90).startswith("#2 ")
    assert finance.find_transactions("pizza") == "No matching transactions."


def test_an_older_script_still_answers_from_recent_transactions(monkeypatch):
    def old_script(action, **params):
        if action != "recentTransactions":
            raise SheetError("Unknown action: " + action)
        return ROWS[::-1]

    monkeypatch.setattr(finance, "post", old_script)
    assert "only the latest 50" in finance.find_transactions("coffee")
    with pytest.raises(SheetError, match="too old"):
        finance.commit_delete(1, ROWS[0])


def test_an_account_the_user_never_named_is_ignored(sheet):
    def account(said, **kw):
        return planned(finance.add_transaction(50, "Coffee", said=said, **kw))[0]["transaction"]["account"]

    assert account("I spent 50 on coffee", from_account="Wallet") == "Bank"
    assert account("coffee 50 from my wallet", account="Wallet") == "Wallet"
    assert account("coffee 50 in cash", account="Wallet") == "Wallet"
    assert account("coffee 50 in cash", from_account="Cash") == "Wallet"
    assert account("coffee 50 in cash") == "Wallet"
    assert account("tea from my wallet\ncoffee 50") == "Bank"


def test_a_transfer_to_something_else_is_an_expense(sheet):
    args, summary = planned(finance.add_transaction(80, "Auto", type="Transfer", from_account="Wallet", to_account="college"))
    assert (args["transaction"]["type"], args["transaction"]["account"]) == ("Expense", "Wallet")
    assert "not a transfer" in summary


def test_words_that_fit_several_transactions_list_them(sheet, monkeypatch):
    monkeypatch.setattr(finance, "rows_between", lambda *a: ([*ROWS, {**ROWS[0], "id": 8}], True))
    with pytest.raises(SheetError, match="(?s)2 transactions match.*#8.*#1"):
        finance.delete_transaction("coffee")
    with pytest.raises(SheetError, match="described like"):
        finance.delete_transaction("pizza")


def test_a_date_the_user_never_said_is_ignored(sheet):
    def day(said, date):
        return planned(finance.add_transaction(80, "Auto", date=date, said=said))[0]["transaction"]["date"]

    today = datetime.date.today()
    assert day("auto 80 from wallet", "yesterday") == today.isoformat()
    assert day("auto 80 yesterday", "yesterday") == (today - datetime.timedelta(days=1)).isoformat()
    assert day("auto 80 on 12 Dec 2026", "2026-12-12") == "2026-12-12"


def test_an_edit_uses_only_accounts_the_user_named(sheet):
    args, _ = planned(finance.edit_transaction("1", from_account="Bank", to_account="Wallet", said="make the coffee from my wallet"))
    assert args["transaction"]["account"] == "Wallet"
