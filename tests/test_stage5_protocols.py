"""Stage 5: MCP, the OpenAI Agents SDK and A2A. No API key needed."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

for package in ("mcp", "agents", "a2a", "langgraph"):
    pytest.importorskip(package)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "stage5_protocols"))

import a2a_client  # noqa: E402
import a2a_server  # noqa: E402
import httpx  # noqa: E402
import mcp_client  # noqa: E402
import sdk_team  # noqa: E402
from a2a.client import A2ACardResolver, ClientConfig, create_client  # noqa: E402
from agents import Model, ModelResponse, SQLiteSession, Usage  # noqa: E402
from agents.mcp import MCPServerStdio  # noqa: E402
from mcp import Client  # noqa: E402
from openai.types.responses import (  # noqa: E402
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

needs_data = pytest.mark.skipif(
    not (ROOT / "data/train/df_Orders.csv").exists(), reason="dataset not downloaded"
)


def quiet(text):
    pass


def script(*replies):
    """A fake LLM for the Stage 1 loop. A reply is text, or (tool, arguments)."""
    replies = list(replies)
    seen = []

    def call_llm(messages):
        seen.append(list(messages))
        reply = replies.pop(0)
        if isinstance(reply, str):
            return {"role": "assistant", "content": reply}
        function = {"name": reply[0], "arguments": json.dumps(reply[1])}
        call = {"id": str(len(seen)), "type": "function", "function": function}
        return {"role": "assistant", "content": "", "tool_calls": [call]}

    return call_llm, seen


# ── MCP ──────────────────────────────────────────────────────────────────────


@needs_data
def test_agent_finds_and_uses_tools_over_a_real_mcp_connection():
    llm, seen = script(
        ("get_kpis", {"group_by": "state", "limit": 1}),
        ("get_kpis", {"state": "ZZ"}),
        ("save_ticket", {}),
        "AL",
    )
    offered = []

    def make_llm(tools):
        offered.extend(tools)
        return llm

    async def go():
        async with Client(mcp_client.server_command()) as client:
            policy = await client.read_resource("policy://delivery_sla_policy")
            assert "POL-001" in policy.contents[0].text
            return await mcp_client.answer(client, "Worst state?", make_llm, quiet)

    assert asyncio.run(go())["answer"] == "AL"
    # Only reading is offered: nothing that saves or sends.
    assert {t["function"]["name"] for t in offered} == {
        "get_kpis",
        "get_late_orders",
        "get_sales",
        "check_late_rate_policy",
    }
    # Offering null made an LLM leave the state out when it meant to give one.
    assert '"null"' not in json.dumps(offered)
    results = [m["content"] for m in seen[-1] if m["role"] == "tool"]
    assert json.loads(results[0])["rows"][0]["late_rate_pct"] == 21.41
    assert "Valid states" in results[1]  # a helpful error reaches the LLM
    assert "error" in results[2]


# ── OpenAI Agents SDK ────────────────────────────────────────────────────────


class FakeModel(Model):
    def __init__(self, *replies):
        self.replies = list(replies)

    async def get_response(self, *args, **kwargs):
        reply = self.replies.pop(0)
        number = str(len(self.replies))
        if isinstance(reply, str):
            text = ResponseOutputText(text=reply, type="output_text", annotations=[])
            item = ResponseOutputMessage(
                id=number,
                role="assistant",
                type="message",
                status="completed",
                content=[text],
            )
        else:
            item = ResponseFunctionToolCall(
                call_id=f"{id(self)}-{number}",
                type="function_call",
                name=reply[0],
                arguments=json.dumps(reply[1]),
            )
        return ModelResponse(output=[item], usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


class FakeTools:
    def __init__(self):
        self.saved = []

    def build_ticket(self, order_id, reason):
        if order_id != "o1":
            raise ValueError("No such order")
        return {"order_id": order_id}

    def save_ticket(self, ticket):
        self.saved.append(ticket)
        return "saved"


def sdk_ask(tools, large, small, questions, approve=lambda request: False):
    command = mcp_client.server_command()

    async def go():
        server = MCPServerStdio(
            {"command": command.command, "args": command.args},
            client_session_timeout_seconds=60,
        )
        async with server:
            agent = sdk_team.build_agents(server, tools, "POL", large, small)
            session, answers = SQLiteSession("t"), []
            for question in questions:
                answer, agent = await sdk_team.ask(agent, question, session, approve)
                answers.append((agent.name, answer))
            return answers

    return asyncio.run(go())


@needs_data
def test_sdk_worker_reports_back_but_a_handoff_takes_over():
    large = FakeModel(("ask_analyst", {"input": "AL?"}), "AL 21.41%")
    large.replies.append(("transfer_to_policy_desk", {}))
    small = FakeModel(("get_kpis", {"state": "AL"}), "21.41%", "Ten days.", "Yes.")
    answers = sdk_ask(FakeTools(), large, small, ["AL?", "What is Major?", "Sure?"])
    assert answers == [
        ("supervisor", "AL 21.41%"),
        ("policy_desk", "Ten days."),
        ("policy_desk", "Yes."),
    ]


@pytest.mark.parametrize(
    "order_id, approved, asked, saved",
    [("o1", True, 1, 1), ("o1", False, 1, 0), ("bad", True, 0, 0)],
)
def test_sdk_saves_only_valid_approved_tickets(order_id, approved, asked, saved):
    tools, requests = FakeTools(), []

    def approve(request):
        assert tools.saved == []
        requests.append(request)
        return approved

    large = FakeModel(
        ("escalate_order", {"order_id": order_id, "reason": "r"}), "Done."
    )
    answers = sdk_ask(tools, large, FakeModel(), ["Escalate"], approve)
    assert answers == [("supervisor", "Done.")]
    assert (len(requests), len(tools.saved)) == (asked, saved)


# ── A2A ──────────────────────────────────────────────────────────────────────


def with_remote_team(ask_team, use):
    """Run use(client, card) against the server, without opening a network port."""
    url = "http://team.test"

    async def go():
        transport = httpx.ASGITransport(a2a_server.build_app(ask_team, url))
        async with httpx.AsyncClient(transport=transport, base_url=url) as http:
            card = await A2ACardResolver(http, url).get_agent_card()
            client = await create_client(card, ClientConfig(httpx_client=http))
            return await use(client, card)

    return asyncio.run(go())


def test_one_agent_asks_another_and_stays_in_the_same_chat():
    chats = []

    def team(question, chat_id):
        chats.append((question, chat_id))
        return f"Answer {len(chats)}"

    llm, seen = script(
        ("ask_remote_agent", {"question": "Owed?"}),
        ("ask_remote_agent", {"question": "And SP?"}),
        "Dear customer",
    )

    async def use(client, card):
        return await a2a_client.answer(client, card, "Help", lambda tools: llm, quiet)

    assert with_remote_team(team, use)["answer"] == "Dear customer"
    assert "Supply chain team" in seen[0][0]["content"]
    assert [m["content"] for m in seen[-1] if m["role"] == "tool"] == [
        "Answer 1",
        "Answer 2",
    ]
    assert [question for question, _ in chats] == ["Owed?", "And SP?"]
    assert chats[0][1] == chats[1][1]

    # A different caller gets a different chat.
    with_remote_team(
        team, lambda client, card: a2a_client.send(client, "Hi", log=quiet)
    )
    assert chats[2][1] != chats[0][1]


def test_remote_caller_does_not_see_internal_errors():
    def team(question, chat_id):
        raise RuntimeError("secret detail")

    async def use(client, card):
        with pytest.raises(RuntimeError) as error:
            await a2a_client.send(client, "Hi", log=quiet)
        return str(error.value)

    message = with_remote_team(team, use)
    assert "could not answer" in message and "secret" not in message


def test_remote_agents_cannot_approve_escalations():
    assert a2a_server.refuse({"order_id": "o1"})["approved"] is False
