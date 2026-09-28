from types import SimpleNamespace

import anyio

from lumen_agent.agent import Agent, ToolRef
from lumen_agent.config import Config


class FakeClient:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(content=[SimpleNamespace(text="done")], structured_content=None, is_error=False)


def make_agent(approve):
    asked = []

    async def confirm(name, args):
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
