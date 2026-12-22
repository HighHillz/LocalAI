"""Turns the way people say dates into dates, so the model never calculates them."""

from __future__ import annotations

import calendar
import datetime
import re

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

