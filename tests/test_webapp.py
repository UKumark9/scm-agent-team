"""The web app's server, with fake LLMs. No API key needed."""

import itertools
import json
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("langgraph.checkpoint.sqlite")
pytest.importorskip("fastapi")

from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402
from langgraph.store.sqlite import SqliteStore  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "webapp"))

from engine import Engine  # noqa: E402
from server import build_app  # noqa: E402

call_ids = itertools.count()
OURS = {"X-Requested-With": "scm-chat"}


def say(text):
    return {"role": "assistant", "content": text}


def use(tool, **arguments):
    function = {"name": tool, "arguments": json.dumps(arguments)}
    call = {"id": f"w{next(call_ids)}", "type": "function", "function": function}
    return {"role": "assistant", "content": "", "tool_calls": [call]}


def play(*replies):
    """A fake LLM. A reply can also be an error to raise, or an Event to wait for."""
    replies = list(replies)

    def call_llm(messages):
        reply = replies.pop(0)
        if isinstance(reply, threading.Event):
            assert reply.wait(10)
            reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return call_llm


class FakeTools:
    def __init__(self):
        self.saved, self.functions = [], {}

    def run_tool(self, name, arguments):
        return json.dumps(self.functions[name](**json.loads(arguments)), default=str)

    def build_ticket(self, order_id, reason):
        return {"order_id": order_id, "days_late": 12}

    def save_ticket(self, ticket):
        self.saved.append(ticket)
        return "saved"

    def escalations(self):
        return self.saved


@pytest.fixture
def start(tmp_path):
    """start(**llms) gives a browser-like client. Call it again to restart the app."""
    opened = []

    def start(tools=None, **llms):
        saver = SqliteSaver.from_conn_string(str(tmp_path / "chats.db"))
        store = SqliteStore.from_conn_string(str(tmp_path / "facts.db"))
        opened.extend([saver, store])
        checkpointer, facts = saver.__enter__(), store.__enter__()
        facts.setup()
        engine = Engine(llms, tools or FakeTools(), None, checkpointer, facts)
        app = build_app(engine, ["testserver"])
        return TestClient(app, headers=OURS)

    yield start
    for manager in opened:
        manager.__exit__(None, None, None)


def finished(client, chat_id):
    for _ in range(200):
        chat = client.get(f"/api/chats/{chat_id}").json()
        if not chat["running"]:
            return chat
        time.sleep(0.05)
    raise AssertionError("still running")


def begin(client, text="Hello"):
    reply = client.post("/api/chats", json={"text": text})
    assert reply.status_code == 200, reply.text
    return reply.json()["id"]


def texts(chat):
    return [m["text"] for m in chat["messages"]]


def test_chat_shows_live_steps_even_from_parallel_specialists(start):
    tasks = [{"agent": "delivery", "task": "a"}, {"agent": "sales", "task": "b"}]
    client = start(
        supervisor=play(use("assign_tasks", tasks=tasks), say("Done.")),
        delivery=play(RuntimeError("boom")),
        sales=play(say("ok")),
        reviewer=play(say("APPROVED")),
    )
    chat_id = begin(client, "How is SP?")
    events = client.get(f"/api/chats/{chat_id}/events").text
    assert "plan, round 1" in events
    assert "[delivery] failed" in events  # logged from a specialist's own thread
    assert events.rstrip().endswith("event: done\ndata: {}")
    chat = finished(client, chat_id)
    assert texts(chat) == ["How is SP?", "Done."]  # no tool calls or reports
    assert client.get("/api/chats").json()["chats"] == [
        {"id": chat_id, "title": "How is SP?"}
    ]


def test_chats_survive_a_restart_and_can_be_deleted(start):
    first = start(supervisor=play(say("One."), say("Other.")))
    chat_id = begin(first, "First")
    finished(first, chat_id)
    finished(first, begin(first, "Second chat"))

    second = start(supervisor=play(say("Two.")))
    second.post(f"/api/chats/{chat_id}/messages", json={"text": "More"})
    assert texts(finished(second, chat_id)) == ["First", "One.", "More", "Two."]
    assert [c["title"] for c in second.get("/api/chats").json()["chats"]] == [
        "First",
        "Second chat",
    ]
    assert second.delete(f"/api/chats/{chat_id}").status_code == 200
    assert second.get(f"/api/chats/{chat_id}").status_code == 404


def test_only_one_message_at_a_time(start):
    gate = threading.Event()
    client = start(supervisor=play(gate, say("Done.")))
    chat_id = begin(client)
    assert client.get(f"/api/chats/{chat_id}").json()["running"]
    again = client.post(f"/api/chats/{chat_id}/messages", json={"text": "hurry"})
    assert again.status_code == 409
    assert client.delete(f"/api/chats/{chat_id}").status_code == 409
    gate.set()
    assert texts(finished(client, chat_id)) == ["Hello", "Done."]


def test_escalation_waits_and_each_ticket_needs_its_own_approval(start):
    tools = FakeTools()
    client = start(
        tools,
        supervisor=play(
            use("propose_escalation", order_id="o1", reason="r"),
            use("propose_escalation", order_id="o2", reason="r"),
            say("o1 saved, o2 rejected."),
        ),
        reviewer=play(say("APPROVED")),
    )
    chat_id = begin(client, "Escalate")
    url = f"/api/chats/{chat_id}"
    assert finished(client, chat_id)["ticket"]["order_id"] == "o1"
    # A new message can't get round it, and nor can approving a different order.
    assert client.post(f"{url}/messages", json={"text": "x"}).status_code == 409
    other = {"order_id": "o2", "approved": True}
    assert client.post(f"{url}/decision", json=other).status_code == 409
    assert tools.saved == []

    client.post(f"{url}/decision", json={"order_id": "o1", "approved": True})
    chat = finished(client, chat_id)
    assert [t["order_id"] for t in tools.saved] == ["o1"]
    assert chat["ticket"]["order_id"] == "o2"  # not approved along with the first

    # Only a real true approves.
    fake = {"order_id": "o2", "approved": "true"}
    assert client.post(f"{url}/decision", json=fake).status_code == 400
    assert finished(client, chat_id)["ticket"]["order_id"] == "o2"
    client.post(f"{url}/decision", json={"order_id": "o2", "approved": False})
    assert finished(client, chat_id)["ticket"] is None
    assert len(tools.saved) == 1


def test_failed_question_can_be_continued_and_hides_details(start):
    limit = RuntimeError("429 in organization org_secret: limit on requests per day")
    client = start(supervisor=play(limit, say("Done.")))
    chat_id = begin(client)
    chat = finished(client, chat_id)
    assert chat["unfinished"] and "daily limit" in chat["error"]
    assert "org_secret" not in json.dumps(chat)
    assert client.post(f"/api/chats/{chat_id}/resume", json={}).status_code == 200
    chat = finished(client, chat_id)
    assert texts(chat) == ["Hello", "Done."]
    assert not chat["unfinished"] and chat["error"] is None


def test_other_websites_cannot_use_the_app(start):
    client = start(supervisor=play(say("Done.")))
    body = {"text": "Hi"}
    evil = {"Origin": "https://evil.example"}
    assert client.post("/api/chats", json=body, headers=evil).status_code == 403
    plain = {"X-Requested-With": ""}  # what a form on another site would send
    assert client.post("/api/chats", json=body, headers=plain).status_code == 403
    assert client.get("/api/chats", headers={"Host": "evil.example"}).status_code == 400
    hidden = {"Origin": "null"}  # a sandboxed page
    assert client.post("/api/chats", json=body, headers=hidden).status_code == 403
    assert client.get("/api/chats").json() == {"chats": []}
    page = client.get("/")
    assert "default-src 'self'" in page.headers["content-security-policy"]


@pytest.mark.parametrize(
    "body", [{}, {"text": " "}, {"text": 5}, {"text": "x" * 4001}, []]
)
def test_bad_questions_are_refused(start, body):
    reply = start().post("/api/chats", json=body)
    assert reply.status_code == 400 and isinstance(reply.json()["error"], str)


def test_documentation_page_lists_the_api_and_can_use_it(start):
    client = start(supervisor=play(say("Done.")))
    assert "cdn.jsdelivr.net" in client.get("/docs").headers["content-security-policy"]
    assert (
        "/api/chats/{chat_id}/decision" in client.get("/openapi.json").json()["paths"]
    )
    same = {"Origin": "http://testserver", "X-Requested-With": ""}
    reply = client.post("/api/chats", json={"text": "Hi"}, headers=same)
    assert reply.status_code == 200
    finished(client, reply.json()["id"])


def test_memory_can_be_seen_and_forgotten(start):
    client = start(supervisor=play(use("remember", fact="Manages SP"), say("Noted.")))
    chat_id = begin(client, "I manage SP")
    finished(client, chat_id)
    (fact,) = client.get("/api/memory").json()["facts"]
    assert fact["text"] == "Manages SP"
    assert "TOTAL" in client.get(f"/api/chats/{chat_id}/context").json()["text"]
    assert client.delete(f"/api/memory/{fact['id']}").status_code == 200
    assert client.get("/api/memory").json() == {"facts": []}
