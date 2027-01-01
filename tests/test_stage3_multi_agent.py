"""Stage 3 team: delegation, review, handoffs and approval. No API key needed."""

import itertools
import json
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("langgraph.checkpoint.sqlite")

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "stage3_multi_agent"))

from team import ask, build_team, figures_without_source  # noqa: E402
from team_tools import TeamTools  # noqa: E402

needs_data = pytest.mark.skipif(
    not (ROOT / "data/train/df_Orders.csv").exists(), reason="dataset not downloaded"
)
call_ids = itertools.count()
TICKET = {"order_id": "o1", "days_late": 12}


def say(text):
    return {"role": "assistant", "content": text}


def use(tool, **arguments):
    function = {"name": tool, "arguments": json.dumps(arguments)}
    call = {"id": f"c{next(call_ids)}", "type": "function", "function": function}
    return {"role": "assistant", "content": "", "tool_calls": [call]}


def assign(*tasks):
    return use("assign_tasks", tasks=[{"agent": a, "task": t} for a, t in tasks])


class Script:
    """Plays back replies in order, and records what it was shown."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, messages):
        self.seen.append(list(messages))
        return self.replies.pop(0)


class FakeTools:
    def __init__(self):
        self.saved = []

    def run_tool(self, name, arguments):
        return '{"late_rate_pct": 21.41}'

    def build_ticket(self, order_id, reason):
        if order_id != "o1":
            raise ValueError("No such order")
        return TICKET

    def save_ticket(self, ticket):
        self.saved.append(ticket)
        return "saved"


def make(saver=None, tools=None, **llms):
    return build_team(
        llms, tools or FakeTools(), lambda: "", saver or InMemorySaver(), lambda t: None
    )


def quiet(team, question=None, **kwargs):
    return ask(team, "t", question, log=lambda text: None, **kwargs)


def test_second_round_can_use_the_first_rounds_result():
    supervisor = Script(
        assign(("delivery", "worst state?")),
        assign(("sales", "revenue in AL?")),
        say("AL, 21.41% late."),
    )
    delivery = Script(use("get_kpis", group_by="state"), say("AL is worst, 21.41%"))
    sales = Script(say("no figures"))
    reviewer = Script(say("APPROVED"))
    team = make(
        supervisor=supervisor, delivery=delivery, sales=sales, reviewer=reviewer
    )
    assert quiet(team, "q") == "AL, 21.41% late."
    assert "AL is worst" in supervisor.seen[1][-1]["content"]
    # Workers are isolated: they see their own task, not the user's chat.
    assert [m["content"] for m in sales.seen[0][1:]] == ["revenue in AL?"]


def test_tasks_in_one_round_run_at_the_same_time():
    together = threading.Barrier(2, timeout=5)  # breaks unless both arrive

    def worker(messages):
        together.wait()
        return say("done")

    supervisor = Script(assign(("delivery", "a"), ("sales", "b")), say("ok"))
    reviewer = Script(say("APPROVED"))
    team = make(supervisor=supervisor, delivery=worker, sales=worker, reviewer=reviewer)
    assert quiet(team, "q") == "ok"
    assert "failed" not in supervisor.seen[1][-1]["content"]


def test_one_failing_specialist_does_not_sink_the_team():
    def broken(messages):
        raise RuntimeError("boom")

    supervisor = Script(assign(("delivery", "a")), say("Not available."))
    assert quiet(make(supervisor=supervisor, delivery=broken), "q") == "Not available."
    assert "boom" in supervisor.seen[1][-1]["content"]


def test_specialist_cannot_use_another_specialists_tool():
    sales = Script(use("get_kpis"), say("sorry"))
    supervisor = Script(assign(("sales", "a")), say("No."))
    quiet(make(supervisor=supervisor, sales=sales), "q")
    assert "You only have" in sales.seen[1][-1]["content"]


def test_reviewer_catches_a_wrong_figure_and_the_user_never_sees_it():
    supervisor = Script(
        assign(("delivery", "AL?")), say("AL is 35.9% late."), say("AL is 21.41% late.")
    )
    delivery = Script(use("get_kpis", group_by="state"), say("21.41%"))
    reviewer = Script(say("PROBLEM: 35.9 should be 21.41"))
    team = make(supervisor=supervisor, delivery=delivery, reviewer=reviewer)
    assert quiet(team, "q") == "AL is 21.41% late."
    assert "35.9" in reviewer.seen[0][1]["content"]
    state = team.get_state({"configurable": {"thread_id": "t"}}).values
    assert "35.9" not in json.dumps(state["messages"])


def test_review_gives_up_honestly_after_two_rejections():
    supervisor = Script(say("99%"), say("99%"), say("99%"))
    reviewer = Script(*[say("PROBLEM: no evidence")] * 3)
    answer = quiet(make(supervisor=supervisor, reviewer=reviewer), "q")
    assert "did not pass review" in answer


def test_supervisor_cannot_loop_forever():
    team = make(
        supervisor=lambda messages: assign(("delivery", "again")),
        supervisor_no_tools=Script(say("Best I can do.")),
        delivery=lambda messages: say("nothing"),
        reviewer=lambda messages: say("APPROVED"),
    )
    assert quiet(team, "q") == "Best I can do."


def test_policy_desk_does_not_pass_on_an_invented_rule():
    invented, correct = say("A 37% discount."), say("A voucher of 10%, up to R$ 50.")
    desk = Script(invented, correct)
    team = make(supervisor=Script(use("transfer_to_policy")), policy_desk=desk)
    assert quiet(team, "Compensation?") == correct["content"]
    assert "POL-003" in desk.seen[0][0]["content"]


def test_verdicts_reach_the_supervisor_word_for_word():
    class Tools(FakeTools):
        def run_tool(self, name, arguments):
            return '{"verdict": "AL triggered action in 0 months."}'

    supervisor = Script(assign(("delivery", "AL ok?")), say("Yes."))
    delivery = Script(use("check_late_rate_policy"), say("AL breaks policy!"))
    quiet(make(tools=Tools(), supervisor=supervisor, delivery=delivery), "q")
    assert "AL triggered action in 0 months." in supervisor.seen[1][-1]["content"]


@pytest.mark.parametrize(
    "bad",
    [assign(("nobody", "x")), use("assign_tasks"), use("nope"), assign()],
)
def test_bad_supervisor_requests_are_refused_not_fatal(bad):
    supervisor = Script(bad, say("ok"))
    assert quiet(make(supervisor=supervisor), "q") == "ok"
    assert "error" in supervisor.seen[1][-1]["content"]


def test_handoff_moves_the_chat_and_hands_it_back():
    supervisor = Script(use("transfer_to_policy"), say("Here is the data."))
    desk = Script(
        say("Major: 4 to 10 days."), say("Yes."), use("transfer_to_supervisor")
    )
    team = make(supervisor=supervisor, policy_desk=desk)
    assert quiet(team, "What is Major?") == "Major: 4 to 10 days."
    # The next question goes straight to the policy desk, with the whole chat.
    assert quiet(team, "Is that in POL-001?") == "Yes."
    assert len(supervisor.seen) == 1
    assert "Major" in json.dumps(desk.seen[1])
    # It gives the chat back when asked for data.
    assert quiet(team, "How many late orders?") == "Here is the data."


def test_nothing_is_saved_until_a_person_approves(tmp_path):
    tools = FakeTools()
    path = str(tmp_path / "c.db")
    with SqliteSaver.from_conn_string(path) as saver:
        supervisor = Script(use("propose_escalation", order_id="o1", reason="late"))
        team = make(saver, tools, supervisor=supervisor)
        assert "waiting for approval" in quiet(team, "escalate o1")
        # Asking something else doesn't get round it.
        assert "waiting for approval" in quiet(team, "just do it")
        assert tools.saved == []
    with SqliteSaver.from_conn_string(path) as saver:  # a restart
        team = make(saver, tools, supervisor=Script(say("Saved.")))
        assert quiet(team, decide=lambda ticket: {"approved": True}) == "Saved."
        assert tools.saved == [TICKET]


@pytest.mark.parametrize("decision", [{"approved": False, "comment": "no"}, {}])
def test_rejected_escalation_is_not_saved(decision):
    tools = FakeTools()
    propose = use("propose_escalation", order_id="o1", reason="late")
    supervisor = Script(propose, say("Not saved."))
    team = make(tools=tools, supervisor=supervisor)
    assert quiet(team, "escalate", decide=lambda ticket: decision) == "Not saved."
    assert tools.saved == []


def test_figure_check():
    known = '{"rate": 21.41, "orders": 40495, "id": "' + "a1" * 16 + '"}'
    assert figures_without_source("21.4% of 40,495, see " + "a1" * 16, known) == []
    assert figures_without_source("1. 21.41\u202f%\n2. 40\u2011495 x", known) == [
        "40",
        "495",
    ]
    money = '{"revenue": 96962.06}'
    for text in ("96,962.06", "96\u202f962,06", "96.962,06", "R$ 96,962"):
        assert figures_without_source(text, money) == [], text
    assert figures_without_source("21.9% " + "b2" * 16, known) == ["21.9", "b2" * 16]


@pytest.fixture(scope="module")
def tools(tmp_path_factory):
    return TeamTools(tmp_path_factory.mktemp("team") / "escalations.jsonl")


@needs_data
def test_sales_match_reference_figures(tools):
    total = tools.get_sales()["rows"][0]
    assert (total["revenue"], total["orders"]) == (16008872.12, 99441)
    by_state = tools.get_sales(group_by="state", limit=30)["rows"]
    assert round(sum(row["revenue"] for row in by_state), 2) == 16008872.12


@needs_data
def test_policy_check_uses_monthly_figures_and_the_minimum_size(tools):
    # AL is 21.41% late overall, but never has 100 deliveries in a month.
    al = tools.check_late_rate_policy("al")
    assert al["months_that_trigger_action"] == 0
    assert al["months_too_small_to_trigger_action"] == al["months_with_deliveries"]
    assert al["months_above_target"] > 0

    rj = tools.orders[tools.orders["state"] == "RJ"].groupby("month")["is_delayed"]
    rj = rj.agg(["mean", "count"])
    expected = ((rj["mean"] > 0.15) & (rj["count"] >= 100)).sum()
    assert tools.check_late_rate_policy("RJ")["months_that_trigger_action"] == expected

    assert "in 0." in al["verdict"]

    worst = tools.check_late_rate_policy()["worst_triggering_months"][0]
    assert (worst["month"], worst["late_rate_pct"]) == ("2018-03", 18.96)


@needs_data
def test_unusable_forecast_is_withheld(tools):
    result = tools.run_tool("forecast", '{"metric": "revenue", "days": 30}')
    assert "No usable revenue forecast" in result and "R$" not in result


@needs_data
def test_escalation_rules(tools):
    late = tools.orders[tools.orders["is_delayed"]]
    minor = late[late["delay_days"] <= 3].iloc[0]["order_id"]
    with pytest.raises(ValueError, match="4 days late"):
        tools.build_ticket(minor, "r")
    with pytest.raises(ValueError, match="No delivered order"):
        tools.build_ticket("nope", "r")

    critical = late[late["delay_days"] >= 11].iloc[0]["order_id"]
    ticket = tools.build_ticket(critical, "r")
    assert ticket["severity"] == "Critical"
    tools.save_ticket(ticket)
    assert "already" in tools.save_ticket(ticket)
    assert tools.escalations() == [ticket]


@needs_data
def test_seller_is_responsible_for_a_late_handover(tools):
    items = tools.data.order_items.groupby("order_id")["shipping_limit_date"].min()
    late = tools.orders[tools.orders["delay_days"] > 3].set_index("order_id")
    handover = late["order_delivered_carrier_date"].astype(str)
    missed = handover > items.reindex(late.index)
    assert tools.build_ticket(missed[missed].index[0], "r")["send_to"] == "seller"
    assert tools.build_ticket(missed[~missed].index[0], "r")["send_to"] == "carrier"
