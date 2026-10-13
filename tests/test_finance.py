import anyio
import httpx
import pytest

from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from lumen_agent.servers import finance
from lumen_agent.servers.finance import SheetError, sheet_month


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


def test_sheet_month():
    assert sheet_month("2026-09") == "Sep 2026"
    assert sheet_month(" 2027-01 ") == "Jan 2027"
    with pytest.raises(SheetError):
        sheet_month("Sept")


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
    monkeypatch.setattr(finance, "post", lambda action, **p: {"Travel": 900, "Food": 4200, "Bills": 2400})
    assert finance.spending_by_category("2026-09").splitlines() == [
        "expenses by category, Sep 2026:",
        "  Food: 4,200.00 (56%)",
        "  Bills: 2,400.00 (32%)",
        "  Travel: 900.00 (12%)",
        "  total: 7,500.00",
    ]


def test_add_transaction_is_the_only_tool_that_asks_first():
    tools = anyio.run(finance.server.list_tools)
    asks_first = {t.name for t in tools if not (t.annotations and t.annotations.read_only_hint)}
    assert asks_first == {"add_transaction"}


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


def test_add_transaction_names_the_missing_arguments(monkeypatch):
    sent = replies(monkeypatch)
    with pytest.raises(SheetError, match="Expense needs account and category"):
        finance.add_transaction("2026-10-11", "Lunch", 250, "Expense")
    with pytest.raises(SheetError, match="Transfer needs to_account"):
        finance.add_transaction("2026-10-11", "Top up", 5000, "Transfer", from_account="Bank")
    assert sent == []


def test_an_expense_takes_its_account_from_from_account(monkeypatch):
    row = {"id": 7, "date": "2026-10-11", "type": "Expense", "amount": 120, "description": "Auto", "account": "Wallet", "category": "Travel"}
    sent = replies(monkeypatch, httpx.Response(200, json={"success": True, "data": row}))
    finance.add_transaction("2026-10-11", "Auto", 120, "Expense", category="Travel", from_account="Wallet")
    assert sent[0]["transaction"] == {
        "date": "2026-10-11", "description": "Auto", "amount": 120, "type": "Expense", "account": "Wallet", "category": "Travel",
    }
