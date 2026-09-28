import datetime

from lumen_agent.agent import upcoming_days


def test_upcoming_days_labels_and_weekdays():
    rows = upcoming_days(datetime.date(2026, 9, 23), count=10).splitlines()
    assert rows[0].strip() == "Wed 2026-09-23 (today)"
    assert rows[1].strip() == "Thu 2026-09-24 (tomorrow)"
    assert rows[2].strip() == "Fri 2026-09-25"
    assert rows[9].strip() == "Fri 2026-10-02"


def test_upcoming_days_crosses_year_end():
    rows = upcoming_days(datetime.date(2026, 12, 30), count=4).splitlines()
    assert rows[3].strip() == "Sat 2027-01-02"
