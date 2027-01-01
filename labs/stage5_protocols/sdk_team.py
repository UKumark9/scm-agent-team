"""
OPENAI AGENTS SDK: a small version of the Stage 3 team, built with a ready-made kit.

    python labs/stage5_protocols/sdk_team.py

Compare build_agents() with Stage 3's team.py. The SDK supplies the agent loop,
handoffs, memory and approvals that we wrote ourselves. It works with Groq because
Groq accepts the same request format as OpenAI.
"""

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage1_agent_loop"))
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage3_multi_agent"))

from agents import (  # noqa: E402  (the SDK's package is called "agents")
    Agent,
    ModelSettings,
    OpenAIChatCompletionsModel,
    Runner,
    SQLiteSession,
    function_tool,
    set_tracing_disabled,
)
from agents.mcp import MCPServerStdio  # noqa: E402

from agent import get_model_name  # noqa: E402  (Stage 1)
from mcp_client import server_command  # noqa: E402

# By default the SDK sends a record of every run to OpenAI. We don't want that.
set_tracing_disabled(True)


def groq_model(name):
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        base_url="https://api.groq.com/openai/v1",
        api_key=os.environ["GROQ_API_KEY"],
        max_retries=6,
    )
    return OpenAIChatCompletionsModel(model=name, openai_client=client)


def build_agents(data_server, tools, policies, large, small):
    """
    data_server: the MCP server, giving the analyst its tools
    tools: Stage 3's TeamTools, for escalation tickets
    """
    careful = ModelSettings(temperature=0.1)

    analyst = Agent(
        name="analyst",
        instructions="You are a delivery and sales analyst. Every figure must come from "
        "a tool result. Report the figures with their counts and any full order IDs.",
        mcp_servers=[data_server],
        model=small,
        model_settings=careful,
    )

    policy_desk = Agent(
        name="policy_desk",
        handoff_description="Answers questions about company policy itself.",
        instructions="Answer only from these policies, and name the document ID. If the "
        f"user asks for data, hand back to the supervisor.\n\n{policies}",
        model=small,
        model_settings=careful,
    )

    async def is_valid(context, arguments, call_id):
        """Don't bother a person with a request that the rules refuse anyway."""
        try:
            return bool(tools.build_ticket(**arguments))
        except (TypeError, ValueError):
            return False  # escalate_order then fails the same way and saves nothing

    # HUMAN IN THE LOOP: needs_approval pauses the run before the function starts.
    @function_tool(needs_approval=is_valid)
    def escalate_order(order_id: str, reason: str) -> str:
        """Save an escalation for one late order. Needs the full 32-character order ID.
        Use only when the user asks for it. A person must approve."""
        return tools.save_ticket(tools.build_ticket(order_id, reason))

    supervisor = Agent(
        name="supervisor",
        instructions="You lead a supply chain team at a Brazilian online store. Get every "
        "figure from ask_analyst, with self-contained requests: it can't see this chat. "
        "Hand questions about policy itself to policy_desk. Answer in a few sentences. "
        "Call states by their two-letter codes.",
        tools=[
            # ORCHESTRATOR-WORKER: the analyst reports back to the supervisor.
            analyst.as_tool("ask_analyst", "Get delivery or sales figures."),
            escalate_order,
        ],
        # HANDOFF: the policy desk takes over and answers the user itself.
        handoffs=[policy_desk],
        model=large,
        model_settings=careful,
    )
    policy_desk.handoffs = [supervisor]
    return supervisor


async def ask(agent, question, session, approve):
    """Returns (answer, the agent that should take the next question)."""
    result = await Runner.run(agent, question, session=session, max_turns=12)
    while result.interruptions:
        state = result.to_state()
        for item in result.interruptions:
            if approve(json.loads(item.arguments)):
                state.approve(item)
            else:
                state.reject(item, rejection_message="A person rejected this.")
        result = await Runner.run(result.last_agent, state, session=session)
    return result.final_output, result.last_agent


def ask_person(ticket):
    print("\n=== APPROVAL NEEDED: save this escalation? ===")
    for field, value in ticket.items():
        print(f"  {field.replace('_', ' ')}: {value}")
    return input("Type yes to approve: ").strip().lower() in ("y", "yes")


async def main():
    parser = argparse.ArgumentParser(description="Stage 5: the OpenAI Agents SDK")
    parser.add_argument(
        "--memory-dir", type=Path, default=PROJECT_ROOT / "data" / "agent_memory"
    )
    args = parser.parse_args()
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    import logging

    from dotenv import load_dotenv
    from team_tools import TeamTools, all_policies

    logging.disable(logging.WARNING)
    load_dotenv(PROJECT_ROOT / ".env")
    if not os.getenv("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is not set. Add it to .env.")

    folder = args.memory_dir.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    command = server_command()
    server = MCPServerStdio(
        {"command": command.command, "args": command.args},
        cache_tools_list=True,
        client_session_timeout_seconds=60,
    )
    async with server:
        tools = TeamTools(folder / "escalations.jsonl")

        def approve(request):
            # Show the ticket built from our data, not just what the LLM said.
            return ask_person(tools.build_ticket(**request))

        supervisor = build_agents(
            server,
            tools,
            all_policies(),
            groq_model(get_model_name()),
            groq_model(os.getenv("GROQ_SPECIALIST_MODEL") or "openai/gpt-oss-20b"),
        )
        # SHORT-TERM MEMORY: the SDK saves and reloads the chat by its ID.
        session = SQLiteSession(uuid.uuid4().hex[:6], folder / "sdk_chats.db")
        agent = supervisor
        print("Ask a question, or type /quit.")
        while True:
            try:
                text = (await asyncio.to_thread(input, "\nYou: ")).strip()
                if text == "/quit":
                    break
                if text:
                    answer, agent = await ask(agent, text, session, approve)
                    print(f"\n{agent.name}: {answer}")
            except (EOFError, KeyboardInterrupt):
                break
            except Exception as error:
                print(f"\nThat failed: {error}")


if __name__ == "__main__":
    asyncio.run(main())
