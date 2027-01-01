"""Stage 4: context, compaction and skills. No API key needed."""

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("langgraph.checkpoint.sqlite")

from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
for folder in ("stage3_multi_agent", "stage4_context"):
    sys.path.insert(0, str(ROOT / "labs" / folder))

from context import CLEARED, Context, estimate_tokens  # noqa: E402
from skill_library import SkillLibrary  # noqa: E402
from smart_team import context_report  # noqa: E402
from team import ask, build_team  # noqa: E402


def say(text):
    return {"role": "assistant", "content": text}


def user(text):
    return {"role": "user", "content": text}


def use(tool, **arguments):
    function = {"name": tool, "arguments": json.dumps(arguments)}
    call = {"id": "1", "type": "function", "function": function}
    return {"role": "assistant", "content": "", "tool_calls": [call]}


def result(text):
    return {"role": "tool", "tool_call_id": "1", "content": text}


def turn(n):
    """One finished question: a tool call, its result, and an answer."""
    answer = say(f"State {n} is {n}.5% late. " + "More words here. " * 40)
    return [user(f"q{n}"), use("t", n=n), result(f"raw {n} " * 50), answer]


def chat(turns):
    return [m for n in range(1, turns + 1) for m in turn(n)] + [user("now?")]


def make(summarise=lambda m: say("State 1 is 1.5% late."), compact_at=100, **kwargs):
    return Context(summarise, compact_at, log=lambda text: None, **kwargs)


def broken(messages):
    raise RuntimeError("rate limit")


def test_only_old_tool_results_are_cleared():
    messages = chat(3)
    original = json.dumps(messages)
    view = make().view({"messages": messages})
    results = [m["content"] for m in view if m["role"] == "tool"]
    assert results[:2] == [CLEARED, CLEARED] and results[2].startswith("raw 3")
    # Everything else is kept, and the saved chat itself isn't changed.
    assert [m for m in view if m["role"] != "tool"] == [
        m for m in messages if m["role"] != "tool"
    ]
    assert json.dumps(messages) == original


def test_short_chats_are_not_compacted():
    def never(messages):
        raise AssertionError("should not be called")

    assert make(never, compact_at=100_000).compact({"messages": chat(5)}) == {}
    # One earlier question is always kept in full, however long it is.
    assert make(never, compact_at=1).compact({"messages": chat(1)}) == {}


def test_compaction_replaces_old_messages_and_keeps_recent_ones():
    context, state = make(), {"messages": chat(3)}
    before = context.view(state)
    state |= context.compact(state)
    view = context.view(state)
    assert "State 1 is 1.5% late." in view[0]["content"]
    assert view[1:] == state["messages"][8:]  # question 3 and the current one
    assert estimate_tokens(view) < estimate_tokens(before)


def test_second_compaction_adds_to_the_first_without_rewriting_it():
    seen = []

    def summarise(messages):
        seen.append(messages[1]["content"])
        return say(f"Summary number {len(seen)}.")

    # The real chat bodies contain these digits, so the figure check accepts them.
    context, state = make(summarise), {"messages": chat(3)}
    for message in state["messages"]:
        message["content"] += " 1 2"
    state |= context.compact(state)
    assert context.compact(state) == {}  # nothing new to summarise
    state["messages"] += [*turn(4)[1:], user("next?")]
    state |= context.compact(state)
    assert "q3" in seen[1] and "q1" not in seen[1]
    assert state["summary"]["text"] == (
        "Questions 1 to 2:\nSummary number 1.\n\nQuestions 3 to 3:\nSummary number 2."
    )


def test_short_old_messages_are_copied_without_an_llm_call():
    messages = [user("SP?"), say("4.49%"), user("RJ?"), say("12.1%"), user("MG?")]
    text = make(broken, compact_at=1).compact({"messages": messages})["summary"]["text"]
    assert "SP?" in text and "4.49%" in text and "RJ?" not in text


def test_invented_figure_in_a_summary_is_rejected():
    replies = [say("State 1 is 99% late."), say("State 1 is 1.5% late.")]
    context = make(lambda m: replies.pop(0))
    assert context.compact({"messages": chat(3)})["summary"]["text"].endswith(
        "\nState 1 is 1.5% late."
    )


@pytest.mark.parametrize("summarise", [broken, lambda m: say("It is 99% late.")])
def test_fallback_keeps_real_text_when_summarising_fails(summarise):
    text = make(summarise).compact({"messages": chat(3)})["summary"]["text"]
    assert "State 1 is 1.5% late." in text and "99" not in text


class Tools:
    def __init__(self, skills):
        self.skills = skills

    def run_tool(self, name, arguments):
        return json.dumps(self.skills.load_skill(**json.loads(arguments)))


def test_team_loads_a_skill_then_compacts_and_survives_a_restart(tmp_path):
    skills, seen = SkillLibrary(), []
    replies = [use("load_skill", name="executive-summary")]
    replies += [
        say("Answer one. " * 60),
        say("Two. " * 20),
        say("Three."),
        say("Four."),
    ]

    def supervisor(messages):
        seen.append(list(messages))
        return replies.pop(0)

    def run(question):
        with SqliteSaver.from_conn_string(str(tmp_path / "c.db")) as saver:
            team = build_team(
                {"supervisor": supervisor},
                Tools(skills),
                lambda: "",
                saver,
                lambda text: None,
                make(lambda m: say("They saw answer one.")),
                skills,
            )
            ask(team, "t", question, log=lambda text: None)
            return team.get_state({"configurable": {"thread_id": "t"}}).values

    run("How is business?")
    procedure = "Readers are busy managers"
    assert "executive-summary" in seen[0][0]["content"]  # the description is there
    assert procedure not in json.dumps(seen[0])  # the instructions aren't, yet
    assert procedure in seen[1][-1]["content"]

    run("Second")
    state = run("Third")
    assert "They saw answer one." in seen[3][1]["content"]
    assert procedure not in json.dumps(seen[3])
    assert state["messages"][0] == user("How is business?")  # nothing was deleted

    run("Fourth")
    assert "They saw answer one." in seen[4][1]["content"]


def test_skill_files_are_valid_and_unknown_names_are_refused(tmp_path):
    skills = SkillLibrary()
    assert len(skills.skills) == 3
    with pytest.raises(ValueError, match="Choose from"):
        skills.load_skill("../../.env")

    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "SKILL.md").write_text("---\nname: bad\n---\nHi", "utf-8")
    with pytest.raises(ValueError, match="needs a description"):
        SkillLibrary(tmp_path)


def test_context_report_works_before_and_after_the_first_message():
    context, skills = make(), SkillLibrary()
    assert "TOTAL" in context_report({}, context, skills, "")
    state = {"messages": chat(3)}
    state |= context.compact(state)
    assert "summary of old chat" in context_report(state, context, skills, "facts")
