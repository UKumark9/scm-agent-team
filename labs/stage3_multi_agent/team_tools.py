"""
The specialists: what each one knows, and which tools it may use.

Each specialist gets only its own tools. A short menu is easier for an LLM to
choose from, and an agent can't misuse a tool it doesn't have.
"""

import json
import threading
import warnings

from tools import PROJECT_ROOT, TOOL_SCHEMAS, SupplyChainTools  # Stage 1

POLICY_DIR = PROJECT_ROOT / "data" / "sample_docs"
POLICIES = sorted(path.stem for path in POLICY_DIR.glob("*.md"))

# Monthly late-rate limits from POL-001 section 2. Update them if the policy changes.
SLA_LIMITS = {
    "national": {"target_pct": 6, "action_above_pct": 8},
    "state": {"target_pct": 10, "action_above_pct": 15},
}
SLA_MIN_STATE_ORDERS = 100


class TeamTools(SupplyChainTools):
    """Stage 1's delivery tools, plus sales, forecasts, policies and escalations."""

    def __init__(self, escalations_file):
        super().__init__()
        self.escalations_file = escalations_file
        self.forecast_lock = threading.Lock()  # specialists run in parallel
        payments = self.data.payments.groupby("order_id")["payment_value"].sum()
        sales = self.data.orders.merge(payments, on="order_id", how="left")
        self.sales = sales.assign(
            state=sales["customer_state"], month=sales["order_month"].astype(str)
        )
        self.functions.update(
            get_sales=self.get_sales,
            forecast=self.forecast,
            read_policy=read_policy,
            check_late_rate_policy=self.check_late_rate_policy,
        )

    # ── Delivery specialist, in addition to Stage 1's tools ──────────────────

    def check_late_rate_policy(self, state=None):
        """
        Apply POL-001's limits month by month, as the policy requires. Agents kept
        comparing them with all-time rates, and the reviewer agent didn't notice.
        """
        limits = SLA_LIMITS["state" if state else "national"]
        months = self._summarise(self._in_state(state), "month")
        rate = months["late_rate_pct"].astype(float)
        large = months["delivered_orders"].astype(int) >= SLA_MIN_STATE_ORDERS
        over = rate > limits["action_above_pct"]
        breaches = months[over & large] if state else months[over]
        missed = int((rate > limits["target_pct"]).sum())
        place = state.upper() if state else "The country"
        verdict = (
            f"{place} was above the {limits['target_pct']}% monthly target in {missed} "
            f"of {len(months)} months, and triggered the action threshold (above "
            f"{limits['action_above_pct']}%) in {len(breaches)}."
        )
        if state:
            verdict += (
                f" {int((~large).sum())} months had under {SLA_MIN_STATE_ORDERS} "
                "deliveries, which POL-001 says can't trigger action."
            )
        result = {
            "verdict": verdict,
            "policy": "POL-001",
            **limits,
            "months_with_deliveries": len(months),
            "months_above_target": missed,
            "months_that_trigger_action": len(breaches),
            # Tiny months (one order, 100% late) would top this list and mislead.
            "worst_triggering_months": months[over & large]
            .sort_values("late_rate_pct", ascending=False)
            .head(3)[["month", "delivered_orders", "late_orders", "late_rate_pct"]]
            .to_dict("records"),
            "months_are": "by order date",
        }
        if state:
            result["months_too_small_to_trigger_action"] = int((~large).sum())
            result["minimum_orders_per_month"] = SLA_MIN_STATE_ORDERS
        return result

    # ── Sales specialist ─────────────────────────────────────────────────────

    def get_sales(self, group_by="none", state=None, sort_by="revenue", limit=5):
        if group_by not in ("none", "state", "category", "month"):
            raise ValueError("group_by must be none, state, category or month")
        if sort_by not in ("revenue", "orders", "name"):
            raise ValueError("sort_by must be revenue, orders or name")
        rows = self.sales
        if state:
            self._in_state(state)  # raises a helpful error for unknown states
            rows = rows[rows["state"] == state.upper()]

        value, meaning = "payment_value", "Customer payments, including freight"
        if group_by == "category":
            # A payment covers a whole order, so categories use item prices.
            items = self.data.order_items.merge(
                self.data.products[["product_id", "product_category_name"]],
                on="product_id",
            ).rename(columns={"product_category_name": "category"})
            rows = items[items["order_id"].isin(rows["order_id"])]
            value, meaning = "price", "Item prices, excluding freight"
        elif group_by == "none":
            rows = rows.assign(none="all")

        table = (
            rows.groupby(group_by)
            .agg(revenue=(value, "sum"), orders=("order_id", "nunique"))
            .reset_index()
        )
        table["average_per_order"] = (table["revenue"] / table["orders"]).round(2)
        table["revenue"] = table["revenue"].round(2)
        column = group_by if sort_by == "name" else sort_by
        table = table.sort_values(column, ascending=sort_by == "name")
        return {
            "currency": "BRL",
            "revenue_means": meaning,
            "note": "September and October 2018 are incomplete",
            "rows": table.head(max(1, min(int(limit), 30))).to_dict("records"),
        }

    # ── Forecast specialist ──────────────────────────────────────────────────

    def forecast(self, metric, days=30):
        if metric not in ("orders", "revenue", "late_rate"):
            raise ValueError("metric must be orders, revenue or late_rate")
        days = int(days)
        if not 7 <= days <= 90:
            raise ValueError("days must be from 7 to 90")

        import matplotlib

        matplotlib.use("Agg")
        warnings.filterwarnings("ignore", category=FutureWarning)
        from scm_chatbot.tools.forecasting_engine import ForecastingEngine

        with self.forecast_lock:
            engine = ForecastingEngine(
                self.data.orders,
                self.data.order_items,
                self.data.payments,
                self.data.products,
            )
            run = {
                "orders": engine.forecast_sarima,
                "revenue": engine.forecast_revenue,
                "late_rate": engine.forecast_delay_rate,
            }[metric]
            result = run(days)
        if "error" in result:
            raise ValueError(result["error"])

        # Don't hand over a bad forecast and hope the LLM notices. Withhold it.
        error = result["metrics"]["mape"]
        if error > 50:
            raise ValueError(
                f"No usable {metric} forecast: when tested on past weeks it was wrong "
                f"by {error:,.0f}% on average. Tell the user it is not available."
            )
        return {
            "forecast": result["summary_text"].replace("**", ""),
            "reliability": "moderate" if error <= 25 else "low: treat as a rough guide",
            "average_error_pct": round(error, 1),
            "starts_after": "the end of the data in 2018, not today",
            "covers": "the whole country; state forecasts are not available",
        }

    # ── Escalations: the rules from PROC-002, enforced in code ───────────────

    def build_ticket(self, order_id, reason):
        """Draft a ticket from the data. The LLM supplies only the id and reason."""
        orders = self.orders[self.orders["order_id"] == order_id]
        if orders.empty:
            raise ValueError(f"No delivered order {order_id!r}. Use the full order ID.")
        order = orders.iloc[0]
        days_late = int(order["delay_days"])
        if days_late <= 3:
            raise ValueError(
                f"{max(days_late, 0)} days late. PROC-002 allows escalation only from "
                "4 days late (Major)."
            )
        items = self.data.order_items
        limits = items.loc[items["order_id"] == order_id, "shipping_limit_date"]
        handover = order["order_delivered_carrier_date"]
        seller_late = str(handover) > str(limits.min())
        return {
            "order_id": order_id,
            "send_to": "seller" if seller_late else "carrier",
            "severity": "Critical" if days_late >= 11 else "Major",
            "days_late": days_late,
            "destination_state": order["state"],
            "carrier_handover": str(handover)[:10],
            "estimated_delivery": str(order["order_estimated_delivery_date"])[:10],
            "reason": reason,
        }

    def escalations(self):
        if not self.escalations_file.exists():
            return []
        lines = self.escalations_file.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line]

    def save_ticket(self, ticket):
        if ticket["order_id"] in [t["order_id"] for t in self.escalations()]:
            return "already saved earlier"
        with self.escalations_file.open("a", encoding="utf-8") as file:
            file.write(json.dumps(ticket) + "\n")
        return "approved and saved to the outbox (not sent)"


def all_policies():
    return "\n\n".join(read_policy(name) for name in POLICIES)


def read_policy(name):
    if name not in POLICIES:
        raise ValueError(f"Unknown policy. Choose from {POLICIES}")
    return (POLICY_DIR / f"{name}.md").read_text(encoding="utf-8")


def tool_schema(name, description, /, required=(), **properties):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
            },
        },
    }


def choice(*options, description=""):
    return {"type": "string", "enum": list(options), "description": description}


POLICY_TOOL = tool_schema(
    "read_policy",
    "Read one company policy document in full.",
    required=["name"],
    name=choice(*POLICIES),
)

# "about" is what the supervisor reads when deciding who gets a task.
SPECIALISTS = {
    "delivery": {
        "about": "late and on-time deliveries by state, category or month; lists of "
        "individual late orders with their order IDs; whether late rates meet or break "
        "company policy limits",
        "tools": [
            *TOOL_SCHEMAS,
            tool_schema(
                "check_late_rate_policy",
                "Check late rates against company policy limits, month by month. Always "
                "use this to say whether a state or the country meets or breaks policy. "
                "Never compare an all-time rate with a limit.",
                state={
                    "type": "string",
                    "description": "Two-letter state. Omit for the national check",
                },
            ),
        ],
    },
    "sales": {
        "about": "revenue, order counts and average order value by state, category "
        "or month",
        "tools": [
            tool_schema(
                "get_sales",
                "Revenue, order count and average order value, overall or by group.",
                required=["group_by"],
                group_by=choice("none", "state", "category", "month"),
                state={"type": "string", "description": "Two-letter state, e.g. SP"},
                sort_by=choice(
                    "revenue", "orders", "name", description="name = by date for months"
                ),
                limit={"type": "integer", "description": "1 to 30 rows"},
            )
        ],
    },
    "forecast": {
        "about": "national forecasts of orders, revenue or the late rate, 7 to 90 "
        "days ahead (never by state)",
        "tools": [
            tool_schema(
                "forecast",
                "Forecast one national metric. Reports how reliable it is.",
                required=["metric", "days"],
                metric=choice("orders", "revenue", "late_rate"),
                days={"type": "integer", "description": "7 to 90"},
            )
        ],
    },
    "policy": {
        "about": "company rules: delivery targets, severity levels, escalation, "
        "compensation",
        "tools": [POLICY_TOOL],
    },
}

SPECIALIST_PROMPT = """You are the {name} specialist on a supply chain team.
You cover: {about}.

- Your tools already cover all the data, September 2016 to October 2018. If a task
  names that whole period, just use the tool without any date.
- Use your tools to do the task you are given, then report back to your supervisor.
- Every figure must come from a tool result. Never guess.
- When reporting a rule, include its conditions: period, minimum sizes, exclusions.
- Report the figures with their counts, and any warning the tool gives.
- If part of the task is outside what you cover, say so. Don't attempt it.
- Be brief: facts only, no advice unless asked."""
