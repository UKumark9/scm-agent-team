"""
Stage 2: the Stage 1 agent rebuilt in LangGraph, with memory.

    python labs/stage2_langgraph/graph_agent.py                  # chat
    python labs/stage2_langgraph/graph_agent.py --ask "..."      # one question

The LLM function and the data tools are imported from Stage 1. Only the loop is new.
Start reading at build_graph().
"""

import argparse
import json
import logging
import operator
import os
import sys
import uuid
import warnings
from pathlib import Path
from typing import Annotated, TypedDict

with warnings.catch_warnings(record=True):  # hides a harmless startup warning
    from langgraph.graph import END, START, StateGraph

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage1_agent_loop"))

from agent import SYSTEM_PROMPT, groq_llm  # noqa: E402  (Stage 1)

MEMORY_PROMPT = """

This is an ongoing chat. Use earlier messages to understand follow-ups such as
"what about SP?". When the user tells you something lasting about themselves,
call remember."""


class ChatState(TypedDict):
    """
    STATE: everything the graph knows about one chat.

    A node returns only what changed, and LangGraph merges it in.
    operator.add means "append to the list"; without it, a new value replaces
    the old one, which is what we want for steps.
    """

    messages: Annotated[list, operator.add]
    steps: int


def build_graph(
    call_llm, call_llm_without_tools, run_tool, user_facts, checkpointer, max_steps=8
):
    """The Stage 1 while-loop, drawn as boxes (nodes) and arrows (edges)."""

    def with_system_prompt(messages):
        # Built fresh each time, so newly remembered facts appear straight away.
        text = SYSTEM_PROMPT + MEMORY_PROMPT + "\n\n" + user_facts()
        return [{"role": "system", "content": text}, *messages]

    # ── Nodes: functions that read the state and return changes to it ────────

    def llm(state):
        reply = retry_if_empty(call_llm, with_system_prompt(state["messages"]))
        return {"messages": [reply], "steps": state["steps"] + 1}

    def tools(state):
        results = []
        for call in state["messages"][-1]["tool_calls"]:
            name, arguments = call["function"]["name"], call["function"]["arguments"]
            if times_called_this_turn(state["messages"], name, arguments) > 1:
                error = "You already made this exact call. Use that result."
                content = json.dumps({"error": error})
            else:
                content = run_tool(name, arguments)
            results.append(
                {"role": "tool", "tool_call_id": call["id"], "content": content}
            )
        return {"messages": results}

    def wrap_up(state):
        """Out of steps: answer with what we have, instead of discarding it."""
        note = {
            "role": "user",
            "content": "You have run out of steps and cannot call any more tools. "
            "Answer using only the results above, and say what is missing.",
        }
        messages = with_system_prompt(state["messages"])
        return {"messages": [retry_if_empty(call_llm_without_tools, [*messages, note])]}

    # ── Conditional edges: functions that choose the next node ───────────────

    def after_llm(state):
        return "tools" if state["messages"][-1].get("tool_calls") else END

    def after_tools(state):
        return "wrap_up" if state["steps"] >= max_steps else "llm"

    graph = StateGraph(ChatState)
    graph.add_node("llm", llm)
    graph.add_node("tools", tools)
    graph.add_node("wrap_up", wrap_up)
    graph.add_edge(START, "llm")
    graph.add_conditional_edges("llm", after_llm, ["tools", END])
    graph.add_conditional_edges("tools", after_tools, ["llm", "wrap_up"])
    graph.add_edge("wrap_up", END)

    # CHECKPOINTS: with a checkpointer, the state is saved after every node.
    return graph.compile(checkpointer=checkpointer)


def retry_if_empty(call_llm, messages):
    """Real LLMs occasionally return nothing at all. Try once more, then say so."""
    for _ in range(2):
        reply = call_llm(messages)
        if reply.get("tool_calls") or reply.get("content"):
            return reply
    return {"role": "assistant", "content": "The model returned an empty reply."}


def times_called_this_turn(messages, name, arguments):
    count = 0
    for message in reversed(messages):
        if message["role"] == "user":
            break
        for call in message.get("tool_calls", []):
            function = call["function"]
            count += (function["name"], function["arguments"]) == (name, arguments)
    return count


def ask(graph, thread_id, question=None, log=print):
    """
    Ask one question in a chat and return the answer.

    thread_id picks the chat. LangGraph loads that chat's last checkpoint, which
    is all that SHORT-TERM MEMORY is. Returns None if there was nothing to do.
    """
    config = {"configurable": {"thread_id": thread_id}}

    def run(graph_input):
        # "sync" finishes saving each checkpoint before the next node starts.
        for update in graph.stream(
            graph_input, config, stream_mode="updates", durability="sync"
        ):
            for node, change in update.items():
                show(node, change, log)
        return graph.get_state(config).values["messages"][-1]["content"]

    answer = None
    if graph.get_state(config).next:
        # The last run died partway. None means "carry on from the checkpoint".
        log("[RESUME] Finishing the question that was interrupted")
        answer = run(None)
        if question:
            log(f"[RESUMED ANSWER] {answer}\n")
    if question:
        # We send only the new message. The reducer appends it to the saved ones.
        new_message = {"role": "user", "content": question}
        answer = run({"messages": [new_message], "steps": 0})
    return answer


def show(node, change, log):
    for message in change["messages"]:
        for call in message.get("tool_calls", []):
            function = call["function"]
            log(f"[{node}] calls {function['name']}({function['arguments']})")
        if message["role"] == "tool":
            log(f"[{node}] {message['content'][:300]}")
        elif not message.get("tool_calls"):
            log(f"[{node}] writes the answer")


def show_checkpoints(graph, thread_id):
    config = {"configurable": {"thread_id": thread_id}}
    for snapshot in reversed(list(graph.get_state_history(config))):
        count = len(snapshot.values.get("messages", []))
        upcoming = ", ".join(snapshot.next) or "(finished)"
        print(f"  {snapshot.created_at[:19]}  {count:>2} messages  next: {upcoming}")


def crash_on_second_call(call_llm):
    """For learning: fail after the first tool result has been checkpointed."""
    calls = []

    def wrapped(messages):
        calls.append(1)
        if len(calls) == 2:
            raise SystemExit("\n*** Simulated crash. Run again to resume. ***")
        return call_llm(messages)

    return wrapped


HELP = """Commands: /new  start a new chat      /memory  show what I know about you
          /steps  show checkpoints    /quit"""


def main():
    parser = argparse.ArgumentParser(description="Stage 2: LangGraph and memory")
    parser.add_argument("--ask", metavar="QUESTION", help="ask once, then exit")
    parser.add_argument("--thread", default="main", help="which chat to use")
    parser.add_argument("--user", default="me", help="whose long-term memory to use")
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--simulate-crash", action="store_true")
    parser.add_argument(
        "--memory-dir", type=Path, default=PROJECT_ROOT / "data" / "agent_memory"
    )
    args = parser.parse_args()

    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.disable(logging.WARNING)

    from dotenv import load_dotenv
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.store.sqlite import SqliteStore
    from memory import MEMORY_SCHEMAS, UserMemory
    from tools import TOOL_SCHEMAS, SupplyChainTools  # Stage 1

    load_dotenv(PROJECT_ROOT / ".env")
    if not os.getenv("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is not set. Add it to .env.")

    folder = args.memory_dir.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with (
        SqliteSaver.from_conn_string(str(folder / "chats.db")) as checkpointer,
        SqliteStore.from_conn_string(str(folder / "facts.db")) as store,
    ):
        store.setup()
        memory = UserMemory(store, args.user)
        toolbox = SupplyChainTools()
        toolbox.functions["remember"] = memory.remember
        toolbox.functions["forget"] = memory.forget

        call_llm = groq_llm(TOOL_SCHEMAS + MEMORY_SCHEMAS)
        if args.simulate_crash:
            call_llm = crash_on_second_call(call_llm)
        graph = build_graph(
            call_llm,
            groq_llm([]),
            toolbox.run_tool,
            memory.as_prompt,
            checkpointer,
            args.max_steps,
        )

        if args.ask:
            try:
                print(f"\nANSWER: {ask(graph, args.thread, args.ask)}")
            except Exception as error:
                sys.exit(f"\nThat failed: {error}\nRun again to resume this chat.")
            return

        thread = args.thread
        print(f"Chat '{thread}'.\n{HELP}")
        unfinished = ask(graph, thread)
        if unfinished:
            print(f"\nAgent: {unfinished}")
        while True:
            try:
                text = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text == "/quit":
                break
            elif text == "/new":
                thread = uuid.uuid4().hex[:6]
                print(f"New chat. Reopen it later with: --thread {thread}")
            elif text == "/memory":
                print(memory.as_prompt())
            elif text == "/steps":
                show_checkpoints(graph, thread)
            elif text.startswith("/"):
                print(HELP)
            elif text:
                try:
                    print(f"\nAgent: {ask(graph, thread, text)}")
                except Exception as error:
                    print(f"\nThat failed: {error}\nYour next message will retry it.")


if __name__ == "__main__":
    main()
