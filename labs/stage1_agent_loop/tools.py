"""
TOOL CALLING: what the agent is able to do.

A tool has two halves:
  1. a normal Python function that does the work
  2. a JSON description, which is the ONLY part the LLM ever sees

The LLM never runs code. It replies "please call get_kpis with these arguments",
and run_tool() below runs it.
"""

import json
import os
from pathlib import Path

import pandas as pd

from scm_chatbot.core.dataset import SCMDataset

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MIN_ORDERS = 20  # a "100% late" group of 2 orders would mislead the LLM


class SupplyChainTools:
    def __init__(self):
        os.chdir(PROJECT_ROOT)  # SCMDataset reads data/ relative to the project
        data = SCMDataset()
        if not data.load():
            raise RuntimeError("Could not load data/train. See data/README.md.")

        self.data = data

        # Only delivered orders can be judged late or on time.
        orders = data.orders[data.orders["order_delivered_timestamp"].notna()]
        self.orders = orders.assign(
            state=orders["customer_state"], month=orders["order_month"].astype(str)
        )
        items = data.order_items.merge(data.products, on="product_id", how="left")
        # One row per order and category, so a 3-item order isn't counted 3 times.
        self.order_categories = (
            items[["order_id", "product_category_name"]]
            .dropna()
            .drop_duplicates()
            .rename(columns={"product_category_name": "category"})
        )
        self.functions = {
            "get_kpis": self.get_kpis,
            "get_late_orders": self.get_late_orders,
        }

    # ── The Python half ──────────────────────────────────────────────────────

    def get_kpis(self, group_by="none", state=None, sort_by="late_rate_pct", limit=5):
        """Delivery KPIs, overall or ranked by group."""
        if group_by not in ("none", "state", "category", "month"):
            raise ValueError("group_by must be none, state, category or month")
        if sort_by not in ("late_rate_pct", "late_orders"):
            raise ValueError("sort_by must be late_rate_pct or late_orders")

        rows = self._in_state(state)
        if group_by == "none":
            return self._summarise(rows.assign(all="all"), "all").to_dict("records")
        if group_by == "category":
            rows = rows.merge(self.order_categories, on="order_id")

        table = self._summarise(rows, group_by)
        big_enough = table[table["delivered_orders"] >= MIN_ORDERS]
        top = big_enough.sort_values(sort_by, ascending=False)
        return {
            "rows": top.head(self._limit(limit)).to_dict("records"),
            "groups_hidden_for_having_under_20_orders": len(table) - len(big_enough),
        }

    def get_late_orders(self, state=None, sort_by="most_days_late", limit=5):
        """Individual late orders: the most days late, or the most recent."""
        columns = {
            "most_days_late": "delay_days",
            "most_recent": "order_purchase_timestamp",
        }
        if sort_by not in columns:
            raise ValueError(f"sort_by must be one of {list(columns)}")
        rows = self._in_state(state)
        late = rows[rows["is_delayed"]].nlargest(self._limit(limit), columns[sort_by])
        late = late.assign(
            ordered_on=late["order_purchase_timestamp"].dt.strftime("%Y-%m-%d")
        )
        fields = ["order_id", "state", "ordered_on", "delay_days"]
        return late[fields].to_dict("records")

    def _in_state(self, state):
        if not state:
            return self.orders
        rows = self.orders[self.orders["state"] == state.upper()]
        if rows.empty:
            # A helpful error lets the LLM correct itself on the next step.
            valid = ", ".join(sorted(self.orders["state"].unique()))
            raise ValueError(f"Unknown state {state!r}. Valid states: {valid}")
        return rows

    @staticmethod
    def _limit(limit):
        return max(1, min(int(limit), 20))

    @staticmethod
    def _summarise(rows, key):
        late_days = rows["delay_days"].where(rows["is_delayed"])
        table = (
            rows.assign(late_days=late_days)
            .groupby(key)
            .agg(
                delivered_orders=("order_id", "count"),
                late_orders=("is_delayed", "sum"),
                avg_days_late=("late_days", "mean"),
            )
            .reset_index()
        )
        rate = table["late_orders"] / table["delivered_orders"] * 100
        table["late_rate_pct"] = rate.astype(float).round(2)
        table["avg_days_late"] = table["avg_days_late"].round(1)
        return table.astype(object).where(pd.notna(table), None)

    # ── The bridge: the LLM's request in, text out ───────────────────────────

    def run_tool(self, name, arguments_json):
        """Run one requested tool. Errors become text so the LLM can recover."""
        try:
            if name not in self.functions:
                raise ValueError(f"Unknown tool {name!r}. Use: {list(self.functions)}")
            arguments = json.loads(arguments_json or "{}") or {}
            return json.dumps(self.functions[name](**arguments), default=str)
        except Exception as error:
            return json.dumps({"error": str(error)})


# ── The JSON half ────────────────────────────────────────────────────────────
# Good descriptions matter: this text is how the LLM decides which tool to use.

_STATE = {"type": "string", "description": "Two-letter Brazilian state, e.g. SP"}
_LIMIT = {"type": "integer", "description": "How many rows to return, 1 to 20"}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_kpis",
            "description": "Delivery KPIs for delivered orders: order count, late "
            "orders, late rate and average days late. Returns the worst groups first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "group_by": {
                        "type": "string",
                        "enum": ["none", "state", "category", "month"],
                        "description": "Use 'none' for one overall figure",
                    },
                    "state": _STATE,
                    "sort_by": {
                        "type": "string",
                        "enum": ["late_rate_pct", "late_orders"],
                    },
                    "limit": _LIMIT,
                },
                "required": ["group_by"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_late_orders",
            "description": "List individual orders that arrived late, sorted by how "
            "many days late they were or by how recently they were ordered.",
            "parameters": {
                "type": "object",
                "properties": {
                    "state": _STATE,
                    "sort_by": {
                        "type": "string",
                        "enum": ["most_days_late", "most_recent"],
                        "description": "Default: most_days_late",
                    },
                    "limit": _LIMIT,
                },
            },
        },
    },
]
