import datetime

import pytest

from lumen_agent.dates import resolve_date

SUNDAY = datetime.date(2026, 12, 20)


@pytest.mark.parametrize(
    ("text", "expected", "exact"),
    [
        ("today", "2026-12-20", True),
        ("Yesterday", "2026-12-19", True),
        ("day before yesterday", "2026-12-18", True),
        ("3 days ago", "2026-12-17", True),
        ("last week", "2026-12-13", False),
        ("a couple of weeks ago", "2026-12-06", False),
        ("last month", "2026-11-20", False),
        ("last Friday", "2026-12-18", True),
        ("on friday", "2026-12-18", True),
        ("sunday", "2026-12-20", True),
        ("last sunday", "2026-12-13", True),
        ("12 Dec", "2026-12-12", True),
        ("Dec 25th", "2025-12-25", True),
        ("the 5th of January, 2026", "2026-01-05", True),
        ("05/11/2026", "2026-11-05", True),
        ("2026-12-12", "2026-12-12", True),
    ],
)
def test_phrases(text, expected, exact):
    assert resolve_date(text, SUNDAY) == (datetime.date.fromisoformat(expected), exact)


def test_month_lengths():
    assert resolve_date("last month", datetime.date(2026, 3, 31))[0] == datetime.date(2026, 2, 28)
    assert resolve_date("last month", datetime.date(2027, 1, 5))[0] == datetime.date(2026, 12, 5)


@pytest.mark.parametrize("text", ["sometime", "Expense", "31 Feb", "2026-02-31", "12 foo"])
def test_anything_else_is_an_error(text):
    with pytest.raises(ValueError):
        resolve_date(text, SUNDAY)

