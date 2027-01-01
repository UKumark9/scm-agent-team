"""Stage 2 graph: memory, checkpoints and stop conditions. No API key needed."""

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("langgraph.checkpoint.sqlite")

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402
from langgraph.store.memory import InMemoryStore  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "stage2_langgraph"))

from graph_agent import ask, build_graph  # noqa: E402
from memory import UserMemory  # noqa: E402


def say(text):
    return {"role": "assistant", "content": text}


def tool_request(**arguments):
    function = {"name": "t", "arguments": json.dumps(arguments)}
    call = {"id": "1", "type": "function", "function": function}
    return {"role": "assistant", "content": "", "tool_calls": [call]}


def users_seen(messages):
    return say(" | ".join(m["content"] for m in messages if m["role"] == "user"))


def make(call_llm, run_tool=lambda n, a: "{}", saver=None, facts=lambda: "", **kwargs):
    saver = saver or InMemorySaver()
    return build_graph(
        call_llm, lambda messages: say("partial"), run_tool, facts, saver, **kwargs
    )


def quiet(graph, thread, question=None):
    return ask(graph, thread, question, log=lambda text: None)


def test_chat_remembers_earlier_messages_but_threads_are_separate():
    graph = make(users_seen)
    quiet(graph, "a", "AL?")
    assert quiet(graph, "a", "and SP?") == "AL? | and SP?"
    assert quiet(graph, "b", "and SP?") == "and SP?"


def test_chat_survives_a_restart(tmp_path):
    for question, expected in [("AL?", "AL?"), ("and SP?", "AL? | and SP?")]:
        with SqliteSaver.from_conn_string(str(tmp_path / "c.db")) as saver:
            assert quiet(make(users_seen, saver=saver), "a", question) == expected


def test_resumes_after_a_crash_without_rerunning_the_tool(tmp_path):
    tool_runs = []

    def run_tool(name, arguments):
        tool_runs.append(name)
        return "42"

    def crashing(messages):
        if messages[-1]["role"] == "tool":
            raise RuntimeError("crash")
        return tool_request()

    with SqliteSaver.from_conn_string(str(tmp_path / "c.db")) as saver:
        with pytest.raises(RuntimeError):
            quiet(make(crashing, run_tool, saver), "a", "q")
    with SqliteSaver.from_conn_string(str(tmp_path / "c.db")) as saver:
        healthy = make(lambda messages: say(messages[-1]["content"]), run_tool, saver)
        assert quiet(healthy, "a") == "42"
        assert quiet(healthy, "a") is None  # nothing left to resume
    assert len(tool_runs) == 1


def test_max_steps_gives_a_partial_answer_and_resets_each_question():
    calls = []

    def call_llm(messages):
        calls.append(1)
        return tool_request(n=len(messages))

    graph = make(call_llm, max_steps=2)
    assert quiet(graph, "a", "q1") == "partial"
    assert quiet(graph, "a", "q2") == "partial"
    assert len(calls) == 4


def test_empty_reply_is_retried_then_reported():
    replies = iter([say(""), say("second try"), say(""), say("")])
    graph = make(lambda messages: next(replies))
    assert quiet(graph, "a", "q") == "second try"
    assert "empty reply" in quiet(graph, "a", "q")


def test_repeated_call_runs_once_per_question():
    tool_runs = []
    graph = make(
        lambda messages: tool_request(n=1),
        lambda name, arguments: tool_runs.append(name) or "{}",
        max_steps=3,
    )
    quiet(graph, "a", "q1")
    assert len(tool_runs) == 1
    quiet(graph, "a", "q2")
    assert len(tool_runs) == 2


def test_long_term_facts_reach_new_chats_but_not_other_users():
    store = InMemoryStore()
    ana, bo = UserMemory(store, "ana"), UserMemory(store, "bo")
    ana.remember("Manages SP")
    ana.remember("Manages SP")
    assert list(ana.facts().values()) == ["Manages SP"]
    assert bo.facts() == {}

    graph = make(lambda messages: say(messages[0]["content"]), facts=ana.as_prompt)
    assert "Manages SP" in quiet(graph, "brand-new-chat", "hi")

    ana.forget(next(iter(ana.facts())))
    assert ana.facts() == {}
    with pytest.raises(ValueError):
        ana.forget("nope")
