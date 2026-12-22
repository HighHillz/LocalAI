from types import SimpleNamespace

import anyio

from lumen_agent.agent import DECLINED, REPEATED, Agent, ToolRef
from lumen_agent.config import Config


class FakeClient:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(content=[SimpleNamespace(text="done")], structured_content=None, is_error=False)


def make_agent(approve):
    asked = []

    async def confirm(name, args, summary):
        asked.append(name)
        return approve

    agent = Agent(Config(), confirm=confirm)
    client = FakeClient()
    agent.tools = {
        "read_thing": ToolRef(client=client, read_only=True, schema={}),
        "write_thing": ToolRef(client=client, read_only=False, schema={}),
    }
    return agent, client, asked


def test_read_only_tools_run_without_asking():
    agent, client, asked = make_agent(approve=False)
    assert anyio.run(agent.call, "read_thing", {}) == "done"
    assert asked == [] and client.calls == [("read_thing", {})]


def test_declined_write_never_reaches_the_server():
    agent, client, asked = make_agent(approve=False)
    assert anyio.run(agent.call, "write_thing", {"x": 1}) == "The user declined this action."
    assert asked == ["write_thing"] and client.calls == []


def test_approved_write_runs():
    agent, client, asked = make_agent(approve=True)
    assert anyio.run(agent.call, "write_thing", {"x": 1}) == "done"
    assert client.calls == [("write_thing", {"x": 1})]


def test_unknown_tool_is_an_error_not_a_crash():
    agent, client, _ = make_agent(approve=True)
    assert anyio.run(agent.call, "nope", {}).startswith("Error:")


def test_long_output_is_capped():
    agent, client, _ = make_agent(approve=True)
    agent.cfg.max_tool_output = 3
    assert anyio.run(agent.call, "read_thing", {}).startswith("don\n... [cut at 3")


def test_leaked_reasoning_is_stripped():
    from lumen_agent.agent import strip_reasoning

    assert strip_reasoning("Let me think...\n</think>\n\nThe answer is 4050.") == "The answer is 4050."
    assert strip_reasoning("<think>hmm</think>Hi") == "Hi"
    assert strip_reasoning("  plain answer ") == "plain answer"


def test_a_failed_call_repeated_in_one_turn_is_not_asked_again():
    agent, client, asked = make_agent(approve=False)
    call = SimpleNamespace(function=SimpleNamespace(name="write_thing", arguments={"x": 1}))
    turns = [SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call])) for _ in range(3)]
    turns.append(SimpleNamespace(message=SimpleNamespace(content="I couldn't do that.", tool_calls=None)))

    async def chat(**kwargs):
        return turns.pop(0)

    agent.llm = SimpleNamespace(chat=chat)
    assert anyio.run(agent.ask, "do it") == "I couldn't do that."
    assert asked == ["write_thing"]
    assert [m["content"] for m in agent.messages if isinstance(m, dict) and m["role"] == "tool"] == [DECLINED, REPEATED, REPEATED]


PLAN = '{"summary": "Add Coffee?", "args": {"transaction": {"amount": 50}}}'


def make_planner(answer, planned=PLAN, journal_file=None):
    """An agent with one plan tool, `add`, carried out by `commit_add`."""
    calls, shown = [], []

    class Client:
        async def call_tool(self, name, args):
            calls.append((name, args))
            text = planned if name == "add" else "Added #1"
            return SimpleNamespace(content=[SimpleNamespace(text=text)], structured_content=None, is_error=text.startswith("no "))

    async def confirm(name, args, summary):
        shown.append((args, summary))
        return answer

    agent = Agent(Config(journal_file=journal_file), confirm=confirm)
    agent.tools = {
        "add": ToolRef(client=Client(), read_only=False, schema={"function": {"name": "add"}}, commit="commit_add"),
        "commit_add": ToolRef(client=Client(), read_only=False, schema={"function": {"name": "commit_add"}}),
    }
    return agent, calls, shown


def test_an_approved_plan_is_carried_out_exactly_as_shown():
    agent, calls, shown = make_planner(True)
    assert anyio.run(agent.call, "add", {"amount": 50}) == "Added #1"
    assert shown == [({"transaction": {"amount": 50}}, "Add Coffee?")]
    assert calls == [("add", {"amount": 50}), ("commit_add", shown[0][0])]


def test_a_correction_declines_and_reaches_the_model():
    agent, calls, _ = make_planner("use my wallet")
    assert anyio.run(agent.call, "add", {}) == DECLINED + " They said: use my wallet"
    assert [name for name, _ in calls] == ["add"]


def test_a_plan_that_fails_is_not_put_to_the_user():
    agent, calls, shown = make_planner(True, planned="no such account")
    assert anyio.run(agent.call, "add", {}) == "Error: no such account"
    assert shown == [] and len(calls) == 1


def test_the_model_can_neither_see_nor_call_a_commit_tool():
    agent, calls, shown = make_planner(True)
    assert anyio.run(agent.call, "commit_add", {}).startswith("Error: there is no tool")
    seen = []

    async def chat(**kwargs):
        seen.extend(t["function"]["name"] for t in kwargs["tools"])
        return SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None))

    agent.llm = SimpleNamespace(chat=chat)
    anyio.run(agent.ask, "hi")
    assert seen == ["add"] and calls == [] and shown == []


def test_every_proposed_change_is_journalled_privately(tmp_path):
    from lumen_agent import journal

    path = tmp_path / "data" / "journal.jsonl"
    agent, _, _ = make_planner("use my wallet", journal_file=path)
    agent.request = "coffee 50"
    anyio.run(agent.call, "add", {"amount": 50})
    [entry] = journal.read(path)
    assert (entry["request"], entry["outcome"], entry["model_args"]) == ("coffee 50", "corrected", {"amount": 50})
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_plan_tool_gets_the_users_words_including_corrections():
    agent, calls, _ = make_planner("use my wallet")
    agent.tools["add"].wants_said = True
    agent.said = ["coffee 50"]
    anyio.run(agent.call, "add", {"amount": 50})
    anyio.run(agent.call, "add", {"amount": 50})
    assert [args["said"] for _, args in calls] == ["coffee 50", "coffee 50\nuse my wallet"]


def test_numbers_the_tools_never_gave_are_found():
    from lumen_agent.agent import unchecked

    tool = "spent: ₹2,940 vs ₹2,130 (+₹810, +38%)\nFood: ₹1,176.29 on 2026-12-16 (#732)"
    assert unchecked("You spent ₹2,940, up ₹810 (38%) on 16 December 2026.", [tool]) == []
    assert unchecked("About ₹2.9k, roughly 3,000 rupees; bus ₹1,176.3 or ₹1,176, item #732.", [tool]) == []
    assert unchecked("Together that is ₹5,070, or 72% more.", [tool]) == ["5,070", "72"]
    assert unchecked("3 items, 7 days", [tool]) == []


def test_an_answer_with_made_up_numbers_gets_one_more_try():
    agent, _, _ = make_agent(approve=True)
    agent.messages.append({"role": "tool", "tool_name": "x", "content": "spent ₹400"})
    answers = ["You spent ₹450.", "You spent ₹400."]

    async def chat(**kwargs):
        return SimpleNamespace(message=SimpleNamespace(content=answers.pop(0), tool_calls=None))

    agent.llm = SimpleNamespace(chat=chat)
    assert anyio.run(agent.ask, "how much?") == "You spent ₹400."
    assert [getattr(m, "content", None) or m["content"] for m in agent.messages[-2:]] == ["how much?", "You spent ₹400."]


def test_an_answer_that_stays_wrong_is_flagged():
    agent, _, _ = make_agent(approve=True)

    async def chat(**kwargs):
        return SimpleNamespace(message=SimpleNamespace(content="You spent ₹450.", tool_calls=None))

    agent.llm = SimpleNamespace(chat=chat)
    assert anyio.run(agent.ask, "how much?").endswith("(Not found in the data I looked up: 450. Check these.)")
