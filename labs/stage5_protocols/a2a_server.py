"""
A2A SERVER: the Stage 3 team, offered to other agents over the network.

    python labs/stage5_protocols/a2a_server.py       # leave it running

MCP connects an agent to TOOLS. A2A (Agent2Agent) connects an agent to another AGENT.
The caller sees a name, some skills and an answer. It never sees our prompts, tools,
specialists or data, and it doesn't matter which framework either side uses.
"""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage3_multi_agent"))

from a2a.helpers import new_task_from_user_message, new_text_message, new_text_part  # noqa: E402
from a2a.server.agent_execution import AgentExecutor  # noqa: E402
from a2a.server.request_handlers import DefaultRequestHandler  # noqa: E402
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes  # noqa: E402
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater  # noqa: E402
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill  # noqa: E402
from starlette.applications import Starlette  # noqa: E402


def agent_card(url):
    """
    THE AGENT CARD: a public business card, always at /.well-known/agent-card.json.
    Other agents read it to decide whether we can help.
    """
    return AgentCard(
        name="Supply chain team",
        description="Answers questions about a Brazilian online store's deliveries, "
        "sales and delivery policies, September 2016 to October 2018.",
        version="1.0.0",
        supported_interfaces=[
            AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")
        ],
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id="delivery-and-sales",
                name="Delivery and sales figures",
                description="Late rates, late orders, revenue and forecasts.",
                tags=["delivery", "sales", "forecast"],
                examples=["Which state has the worst late rate?"],
            ),
            AgentSkill(
                id="policy",
                name="Delivery policy",
                description="Targets, severity levels and customer compensation.",
                tags=["policy"],
                examples=["What is a customer owed for a Critical delay?"],
            ),
        ],
    )


class TeamExecutor(AgentExecutor):
    """Turns an A2A request into a question for the team, and the answer into a TASK."""

    def __init__(self, ask_team):
        self.ask_team = ask_team  # (question, chat_id) -> answer

    async def execute(self, context, event_queue):
        if not context.current_task:
            await event_queue.enqueue_event(new_task_from_user_message(context.message))
        # A task moves through states the caller can follow: submitted, working, and
        # then completed or failed.
        task = TaskUpdater(event_queue, context.task_id, context.context_id)
        await task.start_work()
        question = context.get_user_input().strip()
        try:
            # context_id is A2A's name for a chat, so it becomes our thread_id.
            answer = await asyncio.to_thread(
                self.ask_team, question, context.context_id
            )
        except Exception as error:
            # Details go to our log. The caller is a stranger and gets none.
            logging.error("The team failed: %s", error)
            await task.failed(new_text_message("Sorry, the team could not answer."))
            return
        await task.add_artifact([new_text_part(answer)], name="answer")
        await task.complete()

    async def cancel(self, context, event_queue):
        # Only reports it. A question already being answered still runs to its end.
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


def build_app(ask_team, url):
    card = agent_card(url)
    handler = DefaultRequestHandler(TeamExecutor(ask_team), InMemoryTaskStore(), card)
    return Starlette(
        routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")]
    )


def refuse(ticket):
    """Another program must not approve an escalation: PROC-002 needs a manager."""
    return {
        "approved": False,
        "comment": "Escalations can't be made by remote agents. Use the team's own chat.",
    }


def real_team():
    from team import ask, build_team, make_llms  # first: it hides a startup warning
    from langgraph.checkpoint.memory import InMemorySaver
    from team_tools import TeamTools

    # Remote callers get no long-term memory: they would all share the same facts.
    tools = TeamTools(escalations_file=None)
    team = build_team(make_llms(), tools, lambda: "", InMemorySaver())
    return lambda question, chat_id: ask(team, chat_id, question, refuse)


def main():
    parser = argparse.ArgumentParser(description="Stage 5: an A2A server")
    parser.add_argument("--port", type=int, default=9999)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    import uvicorn
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
    if not os.getenv("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is not set. Add it to .env.")

    url = f"http://127.0.0.1:{args.port}"
    app = build_app(real_team(), url)
    print(f"Supply chain team at {url}  (Ctrl+C to stop)")
    # 127.0.0.1 means this computer only. There is no login, so keep it that way.
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
