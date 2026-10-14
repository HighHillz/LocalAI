import anyio
import httpx
import pytest

from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from lumen_agent.agent import server_params
from lumen_agent.config import Config, load
from lumen_agent.servers import medicine
from lumen_agent.servers.medicine import SheetError, line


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

    monkeypatch.setattr(medicine.httpx, "post", fake_post)
    return sent


def ok(data):
    return httpx.Response(200, json={"success": True, "data": data})


COFSILS = {
    "id": 6, "name": "Cofsils", "batch": "4M60530", "location": "Hostel room cupboard right drawer",
    "quantity": 1, "expiry": "2027-10-31", "daysLeft": 382, "status": "Active", "notes": "",
}
B_COMPLEX = {
    "id": 1, "name": "B-Complex", "batch": "", "location": "Hostel room cupboard right drawer",
    "quantity": 1, "expiry": "2026-12-31", "daysLeft": 78, "status": "Active", "notes": "",
}


def test_line_with_and_without_a_batch():
    assert line(COFSILS) == (
        "#6  Cofsils (batch 4M60530), qty 1: 2027-10-31, expires in 382 days (Hostel room cupboard right drawer)"
    )
    assert line(B_COMPLEX).startswith("#1  B-Complex, qty 1: 2026-12-31, expires in 78 days")


def test_line_expired_today_undated_and_unnumbered():
    assert "EXPIRED 3 days ago" in line(dict(B_COMPLEX, daysLeft=-3))
    assert "expires today" in line(dict(B_COMPLEX, daysLeft=0))
    assert line({"id": None, "name": "Iodex", "expiry": "", "daysLeft": None}) == "#?  Iodex: no expiry date recorded"


def test_line_shows_notes():
    assert line(dict(B_COMPLEX, notes="half used")).endswith("; note: half used")


def test_expiring_when_nothing_is_due(monkeypatch):
    replies(monkeypatch, ok({"days": 30, "medicines": [], "undated": []}))
    assert medicine.medicines_expiring(30) == "Nothing expires within 30 days."


def test_expiring_lists_undated_medicines(monkeypatch):
    sent = replies(monkeypatch, ok({"days": 90, "medicines": [B_COMPLEX], "undated": [COFSILS]}))
    assert medicine.medicines_expiring(90).splitlines() == [
        line(B_COMPLEX),
        "no expiry date recorded: Cofsils (batch 4M60530)",
    ]
    assert sent[0]["action"] == "expiring" and sent[0]["days"] == 90


def test_list_all_shows_each_status(monkeypatch):
    replies(monkeypatch, ok([B_COMPLEX, dict(COFSILS, status="Used")]))
    lines = medicine.list_medicines("all").splitlines()
    assert lines[0].endswith("[Active]") and lines[1].endswith("[Used]")


def test_post_raises_the_scripts_error(monkeypatch):
    replies(monkeypatch, httpx.Response(200, json={"success": False, "error": "Unauthorized"}))
    with pytest.raises(SheetError, match="^Unauthorized$"):
        medicine.post("list")


def test_post_explains_a_sign_in_page(monkeypatch):
    replies(monkeypatch, httpx.Response(200, text="<!DOCTYPE html><html>Sign in</html>"))
    with pytest.raises(SheetError, match="access setting"):
        medicine.post("list")


def test_post_retries_one_network_error(monkeypatch):
    sent = replies(monkeypatch, httpx.ConnectError("down"), ok([]))
    assert medicine.post("list") == []
    assert len(sent) == 2


def test_sheet_errors_reach_the_model(monkeypatch):
    replies(monkeypatch, httpx.Response(200, json={"success": False, "error": "No medicine has id 99."}))

    async def call():
        with pytest.raises(ToolError) as e:
            await medicine.server.call_tool("set_medicine_status", {"id": 99, "status": "Used"})
        return e.value

    error = anyio.run(call)
    assert not isinstance(error, UnexpectedToolError)
    assert "No medicine has id 99." in str(error)


def test_only_the_two_writes_ask_first():
    tools = anyio.run(medicine.server.list_tools)
    asks_first = {t.name for t in tools if not (t.annotations and t.annotations.read_only_hint)}
    assert asks_first == {"add_medicine", "set_medicine_status"}


def test_add_medicine_sends_batch_and_leaves_out_empty_fields(monkeypatch):
    sent = replies(monkeypatch, ok(COFSILS))
    assert medicine.add_medicine("Cofsils", "2027-10", batch="4M60530") == "Added " + line(COFSILS)
    assert sent[0]["action"] == "addMedicine"
    assert sent[0]["medicine"] == {"name": "Cofsils", "expiry": "2027-10", "batch": "4M60530", "quantity": 1}
    assert sent[0]["requestId"]


def test_each_write_gets_its_own_request_id(monkeypatch):
    sent = replies(monkeypatch, ok(COFSILS), ok(COFSILS))
    medicine.set_medicine_status(6, "Used")
    medicine.set_medicine_status(6, "Used")
    assert sent[0]["requestId"] != sent[1]["requestId"]


def test_set_status_names_the_batch(monkeypatch):
    replies(monkeypatch, ok(dict(COFSILS, status="Used")))
    assert medicine.set_medicine_status(6, "Used") == "#6 Cofsils (batch 4M60530) is now Used."


def test_config_reads_the_medicine_section(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[medicine]\nurl = "https://example.test/exec"\nkey_file = "/k"\nalert_days = [0, 30, 7, 7]\n')
    cfg = load(path)
    assert cfg.medicine_url == "https://example.test/exec"
    assert str(cfg.medicine_key_file) == "/k"
    assert cfg.medicine_alert_days == [30, 7, 0]


def test_medicine_server_starts_only_when_configured(tmp_path):
    key = tmp_path / "medicine.key"
    cfg = Config(medicine_url="https://example.test/exec", medicine_key_file=key)
    assert "medicine" not in server_params(cfg)
    key.write_text("secret\n")
    params = server_params(cfg)["medicine"]
    assert params.env == {"LUMEN_MEDICINE_URL": "https://example.test/exec", "LUMEN_MEDICINE_KEY": "secret"}
