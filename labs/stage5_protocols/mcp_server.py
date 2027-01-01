"""
MCP SERVER: our data tools, offered to any AI app that speaks MCP.

MCP (Model Context Protocol) is a standard plug between AI apps and tools. Until now
our tools worked only inside our own Python code. Here the same functions run as a
separate program, which Claude, an IDE or someone else's agent can use unchanged.

You don't run this by hand. A client starts it and talks to it through stdin and
stdout (see mcp_client.py), so don't print() here.
"""

import logging
import sys
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

PROJECT_ROOT = Path(__file__).resolve().parents[2]
for folder in ("stage1_agent_loop", "stage3_multi_agent"):
    sys.path.insert(0, str(PROJECT_ROOT / "labs" / folder))

from agent import get_model_name  # noqa: E402, F401  (also makes src/ importable)
from mcp.server import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from pydantic import Field  # noqa: E402
from team_tools import POLICIES, TeamTools, read_policy  # noqa: E402

server = MCPServer(
    "scm-data",
    instructions="Brazilian online store deliveries and sales, September 2016 to "
    "October 2018. Read only.",
    log_level="WARNING",
)


@lru_cache(maxsize=1)
def data():
    """Loaded on first use, so the server starts at once."""
    return TeamTools(escalations_file=None)


def run(function, **arguments):
    """Our tools explain mistakes with ValueError. Pass that on so the LLM can recover."""
    try:
        return function(**arguments)
    except ValueError as error:
        raise ToolError(str(error)) from error


# ── TOOLS: actions the LLM chooses ───────────────────────────────────────────
# No JSON this time. MCP builds the schema from the type hints and the docstring.
# Check what it builds: with "str | None" the schema offered null as a choice, and an
# LLM kept sending null even after saying it should ask about AL.

State = Annotated[
    str,
    Field(
        description="Two-letter Brazilian state, e.g. SP. Empty for the whole country"
    ),
]


@server.tool()
def get_kpis(
    group_by: Literal["none", "state", "category", "month"] = "none",
    state: State = "",
    sort_by: Literal["late_rate_pct", "late_orders"] = "late_rate_pct",
    limit: int = 5,
) -> dict:
    """Delivery KPIs for delivered orders: count, late orders, late rate, average days
    late. Use group_by 'none' for one overall figure. Groups are sorted worst first.
    limit is 1 to 20."""
    result = run(
        data().get_kpis, group_by=group_by, state=state, sort_by=sort_by, limit=limit
    )
    return result if isinstance(result, dict) else {"rows": result}


@server.tool()
def get_late_orders(
    state: State = "",
    sort_by: Literal["most_days_late", "most_recent"] = "most_days_late",
    limit: int = 5,
) -> dict:
    """Individual late orders with their full order IDs, sorted by days late or by how
    recently they were ordered. limit is 1 to 20."""
    return {
        "rows": run(data().get_late_orders, state=state, sort_by=sort_by, limit=limit)
    }


@server.tool()
def get_sales(
    group_by: Literal["none", "state", "category", "month"] = "none",
    state: State = "",
    sort_by: Literal["revenue", "orders", "name"] = "revenue",
    limit: int = 5,
) -> dict:
    """Revenue, order count and average order value, overall or by group.
    Sort by 'name' to get months in date order."""
    return run(
        data().get_sales, group_by=group_by, state=state, sort_by=sort_by, limit=limit
    )


@server.tool()
def check_late_rate_policy(state: State = "") -> dict:
    """Check late rates against company policy, month by month. Always use this to say
    whether a state or the country meets policy. To check a state, you must give it."""
    return run(data().check_late_rate_policy, state=state)


# ── RESOURCES: documents the app can read, like files ────────────────────────


@server.resource("policy://{name}", mime_type="text/markdown")
def policy(name: str) -> str:
    """A company policy document."""
    return read_policy(name)


@server.resource("policy://index")
def policy_index() -> str:
    """The names of the policy documents."""
    return "\n".join(POLICIES)


# ── PROMPTS: ready-made requests the user picks, often from a menu ───────────


@server.prompt()
def state_review(state: str) -> str:
    """Review one state's deliveries and sales."""
    return (
        f"Review {state}: its late rate against the national rate, its three worst "
        "categories, its revenue, and whether it meets late-rate policy."
    )


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    server.run()  # stdio
