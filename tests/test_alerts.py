import json

import pytest

from lumen_agent import alerts
from lumen_agent.alerts import due, stage
from lumen_agent.config import Config

STAGES = [30, 7, 0]


def med(days_left, id=1, expiry="2026-12-31"):
    return {"id": id, "name": "B-Complex", "batch": "", "expiry": expiry, "daysLeft": days_left, "location": "Drawer"}


def test_stage():
    assert stage(31, STAGES) is None
    assert stage(30, STAGES) == 30
    assert stage(5, STAGES) == 7
    assert stage(0, STAGES) == 0
    assert stage(-4, STAGES) == 0


def test_first_sighting_alerts_and_the_same_stage_does_not():
    shown, state = due([med(20)], STAGES, {})
    assert len(shown) == 1 and state == {"1:2026-12-31": 30}
    shown, state = due([med(19)], STAGES, state)
    assert shown == [] and state == {"1:2026-12-31": 30}


def test_crossing_into_the_next_stage_alerts():
    shown, state = due([med(7)], STAGES, {"1:2026-12-31": 30})
    assert len(shown) == 1 and state == {"1:2026-12-31": 7}


def test_a_medicine_that_leaves_the_list_is_forgotten():
    assert due([], STAGES, {"1:2026-12-31": 7}) == ([], {})


def test_a_changed_expiry_date_alerts_again():
    shown, state = due([med(25, expiry="2027-01-31")], STAGES, {"1:2026-12-31": 7})
    assert len(shown) == 1 and state == {"1:2027-01-31": 30}


def test_unnumbered_and_far_off_medicines_are_skipped():
    assert due([med(10, id=None), med(90)], STAGES, {}) == ([], {})


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """main() against a fake sheet and a fake notify, with its state in tmp_path."""
    key = tmp_path / "medicine.key"
    key.write_text("k")
    monkeypatch.setattr(alerts.config, "load", lambda: Config(medicine_url="https://example.test", medicine_key_file=key))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    from lumen_agent.servers import medicine

    sheet = {"medicines": []}
    monkeypatch.setattr(medicine, "post", lambda action, **p: {"days": p["days"], "medicines": sheet["medicines"], "undated": []})
    shown = {"ok": True, "calls": []}

    def fake_notify(m):
        shown["calls"].append(m["id"])
        return shown["ok"]

    monkeypatch.setattr(alerts, "notify", fake_notify)
    return sheet, shown


def test_main_remembers_what_was_shown(setup):
    sheet, shown = setup
    sheet["medicines"] = [med(20)]
    alerts.main()
    alerts.main()
    assert shown["calls"] == [1]
    assert json.loads(alerts.state_file().read_text()) == {"1:2026-12-31": 30}


def test_an_alert_that_failed_to_show_is_tried_again(setup):
    sheet, shown = setup
    sheet["medicines"] = [med(20), med(6, id=2, expiry="2026-10-20")]
    shown["ok"] = False
    with pytest.raises(SystemExit, match="2 alert"):
        alerts.main()
    assert json.loads(alerts.state_file().read_text()) == {}
    shown["ok"] = True
    alerts.main()
    assert shown["calls"] == [1, 2, 1, 2]


def test_a_failed_stage_change_keeps_the_previous_stage(setup):
    sheet, shown = setup
    alerts.state_file().parent.mkdir(parents=True)
    alerts.state_file().write_text(json.dumps({"1:2026-12-31": 30}))
    sheet["medicines"] = [med(7)]
    shown["ok"] = False
    with pytest.raises(SystemExit):
        alerts.main()
    assert json.loads(alerts.state_file().read_text()) == {"1:2026-12-31": 30}
