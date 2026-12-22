"""Turns the way people say dates into dates, so the model never calculates them."""

from __future__ import annotations

import calendar
import datetime
import re
from dataclasses import dataclass

DAYS = [d.lower() for d in calendar.day_name]
MONTHS = [m.lower() for m in calendar.month_name]  # index 0 is ""
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "couple of": 2}


def months_back(day: datetime.date, count: int) -> datetime.date:
    """The same day `count` months earlier, or that month's last day if it is shorter."""
    index = day.year * 12 + day.month - 1 - count
    year, month = index // 12, index % 12 + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def position(word: str, names: list[str]) -> int | None:
    """Where a full or shortened (3+ letters) name is in the list."""
    return next((i for i, n in enumerate(names) if len(word) >= 3 and n.startswith(word)), None)


def resolve_date(text: str, today: datetime.date) -> tuple[datetime.date, bool]:
    """The date a phrase means, and whether that is exact. "last week" names no
    single day, so it comes back as seven days ago and not exact. A date without
    a year is the most recent one. Raises ValueError for anything else."""
    t = re.sub(r"[,.]", " ", text.lower())
    t = re.sub(r"^(on|from)\s+", "", " ".join(t.split()))
    day = datetime.timedelta(days=1)

    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", t):
        return datetime.date(*map(int, t.split("-"))), True
    if t in ("", "today", "now", "just now", "tonight", "this morning", "this afternoon", "this evening"):
        return today, True
    if t in ("yesterday", "last night") or re.fullmatch(r"yesterday (morning|afternoon|evening|night)", t):
        return today - day, True
    if t in ("day before yesterday", "the day before yesterday"):
        return today - 2 * day, True
    if t == "tomorrow":
        return today + day, True
    if t in ("last week", "this week", "last month", "this month"):
        if t.startswith("this"):
            return today, False
        return (today - 7 * day if t == "last week" else months_back(today, 1)), False

    if m := re.fullmatch(r"(\d+|a|an|one|two|three|four|five|six|couple of|a couple of) (day|week|month)s? (ago|back)", t):
        word = m[1].removeprefix("a ")
        count = int(word) if word.isdigit() else NUMBERS[word]
        if m[2] == "month":
            return months_back(today, count), False
        return today - count * (1 if m[2] == "day" else 7) * day, m[2] == "day"

    if m := re.fullmatch(r"(?:(last|this|past) )?([a-z]+)", t):
        wanted = position(m[2], DAYS)
        if wanted is not None:
            back = (today.weekday() - wanted) % 7
            if back == 0 and m[1] in ("last", "past"):
                back = 7
            return today - back * day, True

    if m := re.fullmatch(r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}|\d{2}))?", t):  # day first, as in India
        d, month, year = int(m[1]), int(m[2]), m[3]
    elif m := re.fullmatch(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]+)(?: (\d{4}))?", t):
        d, month, year = int(m[1]), position(m[2], MONTHS) or 0, m[3]
    elif m := re.fullmatch(r"([a-z]+) (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?", t):
        d, month, year = int(m[2]), position(m[1], MONTHS) or 0, m[3]
    else:
        raise ValueError(f"can't tell which date {text!r} is")
    if year:
        return datetime.date(int(year) + (2000 if len(year) == 2 else 0), month, d), True
    date = datetime.date(today.year, month, d)
    return (date if date <= today else date.replace(year=today.year - 1)), True


@dataclass(frozen=True)
class Period:
    """A run of days, both ends included. A period that hasn't ended yet stops at
    today and is `partial`, so it can be compared with the same days of another."""

    start: datetime.date
    end: datetime.date
    label: str
    kind: str = "span"  # month, year, week, day or span
    partial: bool = False

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def holds(self, iso_date: str) -> bool:
        return self.start.isoformat() <= str(iso_date) <= self.end.isoformat()

    def first(self, days: int) -> Period:
        """The first `days` days of this period."""
        end = min(self.end, self.start + datetime.timedelta(days=days - 1))
        return Period(self.start, end, f"{self.start:%d %b} – {end:%d %b %Y}", self.kind)


def _cut(start: datetime.date, end: datetime.date, label: str, kind: str, today: datetime.date) -> Period:
    if start <= today < end:
        return Period(start, today, f"{label} so far", kind, partial=True)
    return Period(start, end, label, kind)


def month_period(year: int, month: int, today: datetime.date) -> Period:
    start = datetime.date(year, month, 1)
    end = datetime.date(year, month, calendar.monthrange(year, month)[1])
    return _cut(start, end, f"{start:%B %Y}", "month", today)


def year_period(year: int, today: datetime.date) -> Period:
    return _cut(datetime.date(year, 1, 1), datetime.date(year, 12, 31), str(year), "year", today)


def week_period(monday: datetime.date, today: datetime.date) -> Period:
    sunday = monday + datetime.timedelta(days=6)
    return _cut(monday, sunday, f"the week of {monday:%d %b %Y}", "week", today)


def resolve_period(text: str, today: datetime.date) -> Period:
    """The days a phrase covers: "this month", "November", "last week", "2025",
    "last 30 days", "1 Dec to 15 Dec", or a single date. Raises ValueError."""
    t = re.sub(r"[,.]", " ", text.lower())
    t = re.sub(r"^(in|during|for|over|of|the)\s+", "", " ".join(t.split()))
    t = re.sub(r"^(in|during|for|over|of|the)\s+", "", t)

    if m := re.fullmatch(r"(?:from |between )?(.+?) (?:to|until|till|through|and|-|–) (.+)", t):
        first, last = resolve_period(m[1], today), resolve_period(m[2], today)
        if first.start > last.end:
            raise ValueError(f"{text!r} ends before it starts")
        return _cut(first.start, last.end, f"{first.start:%d %b %Y} – {last.end:%d %b %Y}", "span", today)
    if t in ("this month", "current month", "month"):
        return month_period(today.year, today.month, today)
    if t in ("last month", "previous month"):
        before = today.replace(day=1) - datetime.timedelta(days=1)
        return month_period(before.year, before.month, today)
    if t in ("this year", "current year", "year"):
        return year_period(today.year, today)
    if t in ("last year", "previous year"):
        return year_period(today.year - 1, today)
    if t in ("this week", "current week", "week"):
        return week_period(today - datetime.timedelta(days=today.weekday()), today)
    if t in ("last week", "previous week"):
        return week_period(today - datetime.timedelta(days=today.weekday() + 7), today)
    if m := re.fullmatch(r"(?:last|past) (\d+|a|an|one|two|three|four|five|six) (day|week|month)s?", t):
        count = int(m[1]) if m[1].isdigit() else NUMBERS[m[1]]
        if m[2] == "month":
            start = months_back(today, count) + datetime.timedelta(days=1)
        else:
            start = today - datetime.timedelta(days=count * (7 if m[2] == "week" else 1) - 1)
        return Period(start, today, f"the last {count} {m[2]}{'s' if count > 1 else ''}", "span")
    if re.fullmatch(r"\d{4}", t):
        return year_period(int(t), today)
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})", t):
        return month_period(int(m[1]), int(m[2]), today)
    if m := re.fullmatch(r"([a-z]+)(?: (\d{4}))?", t):
        month = position(m[1], MONTHS)
        if month:
            year = int(m[2]) if m[2] else today.year - (month > today.month)
            return month_period(year, month, today)

    day, exact = resolve_date(text, today)
    if not exact:
        raise ValueError(f"can't tell which days {text!r} covers")
    return Period(day, day, f"{day:%a %d %b %Y}", "day")


def period_before(p: Period, today: datetime.date) -> Period:
    """The period of the same kind just before: the previous month, year or week,
    or as many days again."""
    if p.kind == "month":
        before = p.start - datetime.timedelta(days=1)
        return month_period(before.year, before.month, today)
    if p.kind == "year":
        return year_period(p.start.year - 1, today)
    if p.kind == "week":
        return week_period(p.start - datetime.timedelta(days=7), today)
    end = p.start - datetime.timedelta(days=1)
    start = end - datetime.timedelta(days=p.days - 1)
    return Period(start, end, f"{start:%d %b} – {end:%d %b %Y}" if p.days > 1 else f"{end:%a %d %b %Y}", p.kind)
