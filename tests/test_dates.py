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


from lumen_agent.dates import period_before, resolve_period  # noqa: E402


def span(text, today=SUNDAY):
    p = resolve_period(text, today)
    return p.start.isoformat(), p.end.isoformat(), p.partial


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("this month", ("2026-12-01", "2026-12-20", True)),
        ("last month", ("2026-11-01", "2026-11-30", False)),
        ("in November", ("2026-11-01", "2026-11-30", False)),
        ("Jan", ("2026-01-01", "2026-01-31", False)),
        ("december 2025", ("2025-12-01", "2025-12-31", False)),
        ("2026-02", ("2026-02-01", "2026-02-28", False)),
        ("last year", ("2025-01-01", "2025-12-31", False)),
        ("this year", ("2026-01-01", "2026-12-20", True)),
        ("this week", ("2026-12-14", "2026-12-20", False)),
        ("last week", ("2026-12-07", "2026-12-13", False)),
        ("last 30 days", ("2026-11-21", "2026-12-20", False)),
        ("from 1 Dec to 15 Dec", ("2026-12-01", "2026-12-15", False)),
        ("October to November", ("2026-10-01", "2026-11-30", False)),
        ("yesterday", ("2026-12-19", "2026-12-19", False)),
    ],
)
def test_periods(text, expected):
    assert span(text) == expected


def test_a_month_name_means_the_latest_one_that_has_started():
    assert span("March", datetime.date(2027, 1, 10))[:2] == ("2026-03-01", "2026-03-31")


def test_the_period_before():
    before = lambda text: (lambda p: (p.start.isoformat(), p.end.isoformat()))(period_before(resolve_period(text, SUNDAY), SUNDAY))
    assert before("this month") == ("2026-11-01", "2026-11-30")
    assert before("January") == ("2025-12-01", "2025-12-31")
    assert before("last week") == ("2026-11-30", "2026-12-06")
    assert before("last 30 days") == ("2026-10-22", "2026-11-20")


@pytest.mark.parametrize("text", ["sometime", "last week to yesterday's lunch", "15 Dec to 1 Dec"])
def test_unclear_periods_are_errors(text):
    with pytest.raises(ValueError):
        resolve_period(text, SUNDAY)
