"""Stage 1 agent loop, its tools, and the customer KPI fix. No API key needed."""

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "stage1_agent_loop"))

from agent import run_agent, scripted_llm  # noqa: E402
from tools import SupplyChainTools  # noqa: E402

from scm_chatbot.tools.analytics import SCMAnalytics  # noqa: E402

needs_data = pytest.mark.skipif(
    not (ROOT / "data/train/df_Orders.csv").exists(), reason="dataset not downloaded"
)


def tool_request(**arguments):
    function = {"name": "t", "arguments": json.dumps(arguments)}
    call = {"id": "1", "type": "function", "function": function}
    return {"role": "assistant", "content": "", "tool_calls": [call]}


def run(call_llm, run_tool=lambda name, args: "{}", **kwargs):
    return run_agent("q", call_llm, run_tool, log=lambda text: None, **kwargs)


def test_stops_on_final_answer():
    result = run(lambda messages: {"role": "assistant", "content": "done"})
    assert (result["stop_reason"], result["answer"]) == ("final_answer", "done")


def test_stops_on_empty_reply():
    result = run(lambda messages: {"role": "assistant", "content": ""})
    assert result["stop_reason"] == "empty_reply"


def test_stops_at_max_steps():
    result = run(lambda messages: tool_request(n=len(messages)), max_steps=4)
    assert (result["stop_reason"], result["steps"]) == ("max_steps", 4)


def test_repeated_call_is_warned_then_stopped():
    executed = []
    result = run(
        lambda messages: tool_request(n=1),
        lambda name, args: executed.append(name) or "{}",
    )
    assert (result["stop_reason"], result["steps"]) == ("repeated_call", 3)
    assert len(executed) == 1


def test_stops_on_timeout():
    result = run(lambda messages: tool_request(), max_seconds=-1)
    assert result["stop_reason"] == "timeout"


def test_tool_result_reaches_the_llm():
    def call_llm(messages):
        if messages[-1]["role"] == "tool":
            return {"role": "assistant", "content": messages[-1]["content"]}
        return tool_request()

    assert run(call_llm, lambda name, args: "42")["answer"] == "42"


@pytest.fixture(scope="module")
def tools():
    return SupplyChainTools()


@needs_data
def test_kpis_match_reference_figures(tools):
    overall = tools.get_kpis()[0]
    assert overall["delivered_orders"] == 96476
    assert overall["late_orders"] == 6535
    assert overall["late_rate_pct"] == 6.77
    worst = tools.get_kpis(group_by="state")["rows"][0]
    assert (worst["state"], worst["delivered_orders"]) == ("AL", 397)
    assert worst["late_rate_pct"] == 21.41


@needs_data
def test_late_orders_sort_by_days_late_or_date(tools):
    worst = tools.get_late_orders(state="AL", limit=3)
    assert [o["delay_days"] for o in worst] == [50, 38, 35]

    recent = tools.get_late_orders(state="AL", sort_by="most_recent", limit=3)
    al_late = tools.orders.query("state == 'AL' and is_delayed")
    expected = al_late.sort_values("order_purchase_timestamp", ascending=False)
    assert [o["order_id"] for o in recent] == expected["order_id"].head(3).tolist()


@needs_data
@pytest.mark.parametrize(
    "name, arguments",
    [
        ("get_kpis", '{"group_by": "state", "state": "XX"}'),
        ("get_kpis", '{"group_by": "planet"}'),
        ("get_kpis", "not json"),
        ("get_late_orders", '{"sort_by": "color"}'),
        ("no_such_tool", "{}"),
    ],
)
def test_tool_errors_become_text(tools, name, arguments):
    assert "error" in json.loads(tools.run_tool(name, arguments))


@needs_data
def test_demo_chains_two_tool_calls(tools):
    result = run(scripted_llm(), tools.run_tool)
    assert result["steps"] == 3
    assert "AL" in result["answer"] and "21.41%" in result["answer"]


def test_repeat_customers_are_counted_by_person():
    class Data:
        # Ana ordered twice: two customer_ids, one customer_unique_id.
        customers = pd.DataFrame(
            {
                "customer_id": ["c1", "c2", "c3"],
                "customer_unique_id": ["ana", "ana", "bo"],
            }
        )
        orders = pd.DataFrame(
            {
                "order_id": ["o1", "o2", "o3"],
                "customer_id": ["c1", "c2", "c3"],
                "customer_state": ["SP", "SP", "AL"],
            }
        )
        payments = pd.DataFrame(
            {"order_id": ["o1", "o2", "o3"], "payment_value": [10.0, 20.0, 5.0]}
        )
        products = order_items = None

    result = SCMAnalytics(Data()).analyze_customer_behavior()
    assert result["total_customers"] == result["active_customers"] == 2
    assert result["repeat_customer_rate"] == 50.0
    assert result["top_spending_customers"]["ana"] == 30.0
