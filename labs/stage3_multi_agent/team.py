"""
Stage 3: a team of agents.

    python labs/stage3_multi_agent/team.py                 # chat
    python labs/stage3_multi_agent/team.py --ask "..."     # one question

Every specialist runs the Stage 1 loop. Memory and checkpoints are from Stage 2.
Start reading at build_team(), then follow supervisor().
"""

import argparse
import json
import logging
import operator
import os
import re
import sys
import unicodedata
import uuid
from pathlib import Path
from typing import Annotated, TypedDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage1_agent_loop"))
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage2_langgraph"))

from agent import groq_llm, run_agent  # noqa: E402  (Stage 1)
from graph_agent import END, START, StateGraph, retry_if_empty  # noqa: E402
from langgraph.types import Command, Send, interrupt  # noqa: E402
from memory import MEMORY_SCHEMAS, UserMemory  # noqa: E402  (Stage 2)
from team_tools import (  # noqa: E402
    SPECIALIST_PROMPT,
    SPECIALISTS,
    TeamTools,
    all_policies,
    tool_schema,
)

MAX_ROUNDS = 6  # times the supervisor may think per question
MAX_TASKS = 3  # tasks per round
MAX_REVIEWS = 2  # times the reviewer may send a draft back

SUPERVISOR_PROMPT = """You are the supervisor of a supply chain team at a Brazilian
online store. You plan the work, delegate it, and write the final answer.
The data covers September 2016 to October 2018. Specialists' figures cover that whole
period unless grouped by month, so don't put date ranges in tasks.

Your specialists:
{team}

How to work:
1. Plan. Split the question into the fewest tasks that answer it. Often that is one.
2. Delegate with assign_tasks. Specialists can't see this chat or each other's
   reports, so put every detail they need in the task.
3. Tasks assigned together run at the same time. If a task needs another's result,
   wait for that report and assign it in the next round.
4. Read the reports. Assign more work if something is missing, otherwise answer.

Rules:
- Every figure must come from a report or earlier in this chat. Never guess.
- To say whether a late rate meets or breaks policy, ask the delivery specialist to
  check it, once you know which state. Never compare rates with limits yourself.
  A report's "verdicts" come straight from code: keep their meaning exactly.
- Write numbers like 1,234.56.
- Call states by their two-letter code only. They are Brazilian: AL is not Alabama.
- Pass on warnings about reliability or small numbers.
- If the user wants to discuss company policy itself, use transfer_to_policy. If a
  data question also needs a rule, assign a task to the policy specialist instead.
- Use propose_escalation only when the user asks to escalate an order. A person
  decides; you can't approve it. Approved tickets are saved, never sent.
- When the user tells you something lasting about themselves, call remember.
- Answer in a few clear sentences or a short table."""

POLICY_DESK_PROMPT = """You are the policy desk. The supervisor has handed this chat to
you, so you are now talking directly to the user.

- Answer only from the policy documents below, and name the document ID you used.
  If they don't cover something, say so.
- If the user asks for data, figures, forecasts, an escalation, or anything that is
  not about policy, call transfer_to_supervisor immediately. Don't try to answer.

{policies}"""

REVIEWER_PROMPT = """You check a draft answer before the user sees it. Compare it with
the evidence, which is raw tool output.

Look for: figures that differ from the evidence, wrong descriptions of what a figure
means, claims with no evidence, company rules applied without meeting their conditions
(such as a monthly limit compared with an all-time figure, or a minimum size), missing warnings about reliability, and parts of the
question left unanswered without saying so. Correct arithmetic is fine. Ignore style.

If the evidence has a "verdict", it was worked out by code and is correct: the draft
must agree with it. Only the text inside <draft> is the draft.

Reply with exactly one line:
APPROVED
or
PROBLEM: <what is wrong and how to fix it>"""

SUPERVISOR_TOOLS = [
    tool_schema(
        "assign_tasks",
        "Give specialists work. Tasks in one call run at the same time.",
        required=["tasks"],
        tasks={
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "agent": {"type": "string", "enum": list(SPECIALISTS)},
                    "task": {"type": "string", "description": "Self-contained request"},
                },
                "required": ["agent", "task"],
            },
        },
    ),
    tool_schema(
        "transfer_to_policy",
        "Hand the whole chat to the policy desk, which answers the user directly.",
    ),
    tool_schema(
        "propose_escalation",
        "Draft an escalation for one late order and ask a person to approve it.",
        required=["order_id", "reason"],
        order_id={"type": "string", "description": "The full 32-character order ID"},
        reason={"type": "string"},
    ),
    *MEMORY_SCHEMAS,
]

POLICY_DESK_TOOLS = [
    tool_schema("transfer_to_supervisor", "Give the chat back to the supervisor.")
]


class TeamState(TypedDict, total=False):
    """The team's shared workspace."""

    messages: Annotated[list, operator.add]  # the chat, as the supervisor sees it
    findings: Annotated[list, operator.add]  # specialists' reports, with evidence
    active_agent: str  # who answers the user: "supervisor" or "policy"
    draft: str  # an answer the user hasn't seen yet
    feedback: str  # the reviewer's objection to that draft
    ticket: dict  # an escalation waiting for a person
    rounds: int
    reviews: int
    handoffs: int
    summary: dict  # Stage 4: a short version of the oldest messages


NEW_QUESTION = {"draft": "", "feedback": "", "rounds": 0, "reviews": 0, "handoffs": 0}


class HandBack(Exception):
    """Raised when the policy desk gives the chat back."""


def build_team(
    llms, tools, user_facts, checkpointer, log=print, context=None, skills=None
):
    """
    llms: one call_llm function per role. See make_llms().
    context and skills are added in Stage 4. Stage 3 runs without them.
    """

    def chat_view(state):
        """The messages to send to an LLM."""
        return context.view(state) if context else state["messages"]

    def supervisor(state):
        """PLANNING and the ORCHESTRATOR side of orchestrator-worker."""
        parts = [
            supervisor_prompt(),
            skills.catalogue() if skills else "",
            user_facts(),
        ]
        system = "\n\n".join(part for part in parts if part)
        view = [{"role": "system", "content": system}, *chat_view(state)]
        if state["feedback"]:
            view += [
                {"role": "assistant", "content": state["draft"]},
                user_note(
                    f"A reviewer rejected that draft: {state['feedback']}\n"
                    "Fix it. Assign more tasks if you need more evidence. Write the "
                    "full corrected answer, and don't mention the review."
                ),
            ]

        rounds = state["rounds"] + 1
        if rounds < MAX_ROUNDS:
            reply = retry_if_empty(llms["supervisor"], view)
        else:
            note = "No more tasks are allowed. Answer now with what you have."
            reply = retry_if_empty(
                llms["supervisor_no_tools"], [*view, user_note(note)]
            )

        if not reply.get("tool_calls"):
            update = {"draft": reply["content"], "feedback": "", "rounds": rounds}
            return Command(goto="reviewer", update=update)

        reply = {**reply, "tool_calls": reply["tool_calls"][:1]}
        call = reply["tool_calls"][0]
        name = call["function"]["name"]

        def go(node, *results, **changes):
            messages = [reply, *(tool_message(call, r) for r in results)]
            changes = {"messages": messages, "rounds": rounds, **changes}
            return Command(goto=node, update=changes)

        try:
            arguments = json.loads(call["function"]["arguments"] or "{}") or {}

            if name == "assign_tasks":
                tasks = check_tasks(arguments["tasks"])
                log(f"[supervisor] plan, round {rounds}:")
                for task in tasks:
                    log(f"    -> {task['agent']}: {task['task']}")
                # Send starts one specialist per task, all at the same time.
                return go([Send("specialist", {**t, "id": call["id"]}) for t in tasks])

            if name == "transfer_to_policy":
                if state["handoffs"]:
                    raise ValueError(
                        "The policy desk already saw this question. Assign a task to "
                        "the policy specialist instead."
                    )
                log("[supervisor] hands the chat to the policy desk")
                return go(
                    "policy_desk", "Transferred.", active_agent="policy", handoffs=1
                )

            if name == "propose_escalation":
                ticket = tools.build_ticket(arguments["order_id"], arguments["reason"])
                return go("approval", ticket=ticket)

            if name in ("remember", "forget", "load_skill"):
                log(f"[supervisor] {name}: {arguments}")
                return go("supervisor", tools.run_tool(name, json.dumps(arguments)))

            raise ValueError(f"Unknown tool {name!r}")
        except (KeyError, TypeError, ValueError) as error:
            log(f"[supervisor] request refused: {error}")
            return go("supervisor", json.dumps({"error": str(error)}))

    def specialist(task):
        """A WORKER: does one task in its own private loop, then reports back."""
        name = task["agent"]
        spec = SPECIALISTS[name]
        allowed = {tool["function"]["name"] for tool in spec["tools"]}

        def run_tool(tool, arguments):
            if tool not in allowed:
                return json.dumps({"error": f"You only have: {sorted(allowed)}"})
            log(f"[{name}] {tool}({arguments})")
            return tools.run_tool(tool, arguments)

        try:
            result = run_agent(
                task["task"],
                llms[name],
                run_tool,
                max_steps=5,
                max_seconds=120,
                log=lambda text: None,
                system_prompt=SPECIALIST_PROMPT.format(name=name, about=spec["about"]),
            )
            report = result["answer"]
            evidence = [m["content"] for m in result["messages"] if m["role"] == "tool"]
            if result["stop_reason"] != "final_answer":
                report += f" Raw results so far: {evidence}"
        except Exception as error:  # one failed specialist shouldn't sink the team
            log(f"[{name}] failed: {error}")
            report, evidence = f"This task failed: {error}", []
        finding = {**task, "report": report, "evidence": evidence}
        return {"findings": [finding]}

    def collect(state):
        """Runs once every specialist has finished. Hands the reports over."""
        call = state["messages"][-1]["tool_calls"][0]
        reports = [
            {
                "agent": f["agent"],
                "task": f["task"],
                "report": f["report"],
                # Copied by code, so a specialist's paraphrase can't change them.
                "verdicts": verdicts_in(f["evidence"]),
            }
            for f in state["findings"]
            if f["id"] == call["id"]
        ]
        log(f"[team] {len(reports)} report(s) back to the supervisor")
        return {"messages": [tool_message(call, json.dumps(reports))]}

    def reviewer(state):
        """REFLECTION: check the draft, and send it back if it is wrong."""
        draft = state["draft"]
        turn = this_question(state["messages"])
        ids = {call["id"] for m in turn for call in m.get("tool_calls", [])}
        findings = [f for f in state["findings"] if f["id"] in ids]
        evidence = json.dumps([f["evidence"] or f["report"] for f in findings])
        known = evidence + json.dumps(state["messages"], ensure_ascii=False)
        unknown = figures_without_source(draft, known)

        problem = None
        if unknown or len(findings) > 1:
            prompt = (
                f"QUESTION:\n{turn[0]['content']}\n\nEVIDENCE:\n{evidence[:15000]}\n\n"
                f"OTHER RESULTS:\n{[m['content'] for m in turn if m['role'] == 'tool']}"
                f"\n\nFIGURES TO DOUBLE-CHECK (not found word for word in the "
                f"evidence, so perhaps invented, perhaps just calculated):\n{unknown}"
                f"\n\n<draft>\n{draft}\n</draft>"
            )
            system = {"role": "system", "content": REVIEWER_PROMPT}
            verdict = retry_if_empty(llms["reviewer"], [system, user_note(prompt)])
            verdict = verdict["content"].strip().strip("*")
            if not verdict.upper().startswith("APPROVED"):
                problem = re.sub(r"^\W*PROBLEM\W*", "", verdict, flags=re.I)
            log(f"[reviewer] {'problem: ' + problem if problem else 'approved'}")
        else:
            log("[reviewer] simple answer, every figure has a source")

        if problem:
            if state["reviews"] < MAX_REVIEWS and state["rounds"] < MAX_ROUNDS:
                update = {"feedback": problem, "reviews": state["reviews"] + 1}
                return Command(goto="supervisor", update=update)
            draft += f"\n\nNote: this answer did not pass review. Concern: {problem}"
        answer = {"role": "assistant", "content": draft}
        return Command(goto=END, update={"messages": [answer]})

    def approval(state):
        """
        HUMAN IN THE LOOP. interrupt() saves the state and stops the graph until a
        person answers, even if that is days later in another process.
        This node then runs again from the top, so nothing may happen before it.
        """
        decision = interrupt(state["ticket"])["decision"]
        if decision.get("approved") is True:
            result = {"status": tools.save_ticket(state["ticket"])}
        else:
            result = {"status": "rejected by a person, nothing was saved"}
            result["comment"] = decision.get("comment", "")
        log(f"[approval] {result['status']}")
        call = state["messages"][-1]["tool_calls"][0]
        result = json.dumps({**result, "ticket": state["ticket"]})
        return {"messages": [tool_message(call, result)]}

    def policy_desk(state):
        """HANDOFF: this agent now owns the chat and answers the user directly."""
        # It gets the conversation, but not the supervisor's private tool calls.
        chat = [
            {"role": m["role"], "content": m["content"]}
            for m in chat_view(state)
            if m["role"] in ("user", "assistant") and not m.get("tool_calls")
        ]

        def run_tool(name, arguments):
            if name == "transfer_to_supervisor":
                raise HandBack
            return json.dumps({"error": "Your only tool is transfer_to_supervisor"})

        # The policies are short, so they go straight into the prompt. Given a tool to
        # read them, the agent sometimes skipped it and invented a rule.
        policies = all_policies()
        question = chat[-1]["content"]
        try:
            for _ in range(2):
                result = run_agent(
                    question,
                    llms["policy_desk"],
                    run_tool,
                    max_steps=3,
                    max_seconds=120,
                    log=lambda text: None,
                    system_prompt=POLICY_DESK_PROMPT.format(policies=policies),
                    history=chat[:-1],
                )
                known = policies + json.dumps(chat, ensure_ascii=False)
                unknown = figures_without_source(result["answer"], known)
                if not unknown:
                    log("[policy desk] answers; every figure has a source")
                    break
                log(f"[policy desk] figures not in any policy: {unknown}")
                question += f"\n(Don't use {unknown}: no policy says that.)"
            else:
                result["answer"] += f"\n\nNote: no policy contains {unknown}."
        except HandBack:
            log("[policy desk] hands the chat back to the supervisor")
            update = {"active_agent": "supervisor", "handoffs": 1}
            return Command(goto="supervisor", update=update)
        answer = {"role": "assistant", "content": result["answer"]}
        return Command(goto=END, update={"messages": [answer]})

    def whose_turn(state):
        policy = state.get("active_agent") == "policy"
        return "policy_desk" if policy else "supervisor"

    graph = StateGraph(TeamState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("specialist", specialist)
    graph.add_node("collect", collect)
    graph.add_node("reviewer", reviewer)
    graph.add_node("approval", approval)
    graph.add_node("policy_desk", policy_desk)
    entry = START
    if context:
        graph.add_node("compact", context.compact)
        graph.add_edge(START, "compact")
        entry = "compact"
    graph.add_conditional_edges(entry, whose_turn, ["supervisor", "policy_desk"])
    graph.add_edge("specialist", "collect")
    graph.add_edge("collect", "supervisor")
    graph.add_edge("approval", "supervisor")
    # supervisor, reviewer and policy_desk pick the next node with Command(goto=...)
    return graph.compile(checkpointer=checkpointer)


# ── Helpers ──────────────────────────────────────────────────────────────────


def supervisor_prompt():
    team = "\n".join(f"- {n}: {s['about']}" for n, s in SPECIALISTS.items())
    return SUPERVISOR_PROMPT.format(team=team)


def user_note(text):
    return {"role": "user", "content": text}


def tool_message(call, content):
    return {"role": "tool", "tool_call_id": call["id"], "content": content}


def check_tasks(tasks):
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= MAX_TASKS:
        raise ValueError(f"Assign between 1 and {MAX_TASKS} tasks")
    for task in tasks:
        if task["agent"] not in SPECIALISTS:
            raise ValueError(f"No specialist {task['agent']!r}: {list(SPECIALISTS)}")
    return [{"agent": task["agent"], "task": str(task["task"])} for task in tasks]


def this_question(messages):
    """The latest user message and everything after it."""
    last = max(i for i, m in enumerate(messages) if m["role"] == "user")
    return messages[last:]


def verdicts_in(evidence):
    results = [json.loads(text) for text in evidence]
    return [r["verdict"] for r in results if isinstance(r, dict) and "verdict" in r]


def figures_without_source(draft, known):
    """
    Numbers and order IDs in the draft that appear nowhere in the known text.
    Plain code: free, instant and never distracted. The LLM reviewer then judges
    what this can't, such as whether a figure is described correctly.
    """

    def clean(text):
        return unicodedata.normalize("NFKC", text)

    def numbers(text):
        found = re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?!\w)", clean(text))
        return [number.rstrip(",") for number in found]

    draft = re.sub(r"(?m)^\s*\d+[.)]\s", "", clean(draft))  # list numbering
    # Write 96 962,06 and 96.962,06 as 96,962.06
    draft = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", ",", draft)
    draft = re.sub(r"(?<=\d)\.(?=\d{3},\d)", ",", draft)
    draft = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", draft)
    sources = {float(n.replace(",", "")) for n in numbers(known)}
    missing = []
    for text in numbers(draft):
        plain = text.replace(",", "")
        decimals = len(plain.partition(".")[2])
        rounding = 0.5 * 10**-decimals + 1e-9  # 21.4 is a fair rounding of 21.41
        if not any(abs(source - float(plain)) <= rounding for source in sources):
            missing.append(text)
    ids = re.findall(r"\b[0-9a-f]{32}\b", draft)
    return missing + [order_id for order_id in ids if order_id not in known]


def make_llms(extra_supervisor_tools=()):
    """
    The supervisor and reviewer get the stronger model. Specialists and the policy
    desk do simpler work on a smaller one, which has its own Groq limits.
    """
    small = os.getenv("GROQ_SPECIALIST_MODEL") or "openai/gpt-oss-20b"
    llms = {name: groq_llm(s["tools"], small) for name, s in SPECIALISTS.items()}
    return {
        **llms,
        "supervisor": groq_llm([*SUPERVISOR_TOOLS, *extra_supervisor_tools]),
        "supervisor_no_tools": groq_llm([]),
        "reviewer": groq_llm([]),
        "policy_desk": groq_llm(POLICY_DESK_TOOLS, small),
    }


def ask(graph, thread_id, question=None, decide=lambda ticket: None, log=print):
    """
    Ask the team a question. decide(ticket) returns {"approved": bool, "comment": str},
    or None to leave the ticket waiting. Returns None if there was nothing to do.
    """
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    def run(graph_input):
        graph.invoke(graph_input, config, durability="sync")

    def settle():
        """Get decisions until nothing is waiting. False if one was postponed."""
        while waiting := graph.get_state(config).interrupts:
            decision = decide(waiting[0].value)
            if decision is None:
                return False
            # Wrapped, because LangGraph ignores an empty {} and would ask forever.
            run(Command(resume={"decision": decision}))
        return True

    def answer():
        return graph.get_state(config).values["messages"][-1]["content"]

    postponed = "An escalation is waiting for approval. Nothing has been saved."
    snapshot = graph.get_state(config)
    result = None
    if snapshot.next:
        log("[resume] finishing the earlier question first")
        if not snapshot.interrupts:
            run(None)
        if not settle():
            return postponed
        result = answer()
        if question:
            log(f"[resume] {result}\n")
    if question:
        run({"messages": [user_note(question)], **NEW_QUESTION})
        result = answer() if settle() else postponed
    return result


def ask_person(ticket):
    print("\n=== APPROVAL NEEDED: save this escalation? ===")
    for field, value in ticket.items():
        print(f"  {field.replace('_', ' ')}: {value}")
    reply = input("Type yes to approve, or a reason to reject: ").strip()
    approved = reply.lower() in ("y", "yes")
    return {"approved": approved, "comment": "" if approved else reply}


HELP = """Commands: /new  start a new chat      /memory       what I know about you
          /quit                       /escalations  approved tickets"""


def main(parser=None, database="team_chats.db", extend=None):
    """
    Stage 4 reuses this with its own options. extend(args, tools, memory) returns
    extra build_team() options, supervisor tools and chat commands.
    """
    parser = parser or argparse.ArgumentParser(description="Stage 3: a team of agents")
    parser.add_argument("--ask", metavar="QUESTION", help="ask once, then exit")
    parser.add_argument("--thread", default="main", help="which chat to use")
    parser.add_argument("--user", default="me", help="whose long-term memory to use")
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

    load_dotenv(PROJECT_ROOT / ".env")
    if not os.getenv("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is not set. Add it to .env.")

    folder = args.memory_dir.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with (
        SqliteSaver.from_conn_string(str(folder / database)) as checkpointer,
        SqliteStore.from_conn_string(str(folder / "facts.db")) as store,
    ):
        store.setup()
        memory = UserMemory(store, args.user)
        tools = TeamTools(folder / "escalations.jsonl")
        tools.functions.update(remember=memory.remember, forget=memory.forget)
        options, extra_tools, commands = {}, [], {}
        if extend:
            options, extra_tools, commands = extend(args, tools, memory)
        llms = make_llms(extra_tools)
        team = build_team(llms, tools, memory.as_prompt, checkpointer, **options)

        if args.ask:
            try:
                print(f"\nANSWER: {ask(team, args.thread, args.ask)}")
            except Exception as error:
                sys.exit(f"\nThat failed: {error}\nRun again to resume this chat.")
            return

        thread = args.thread
        help_text = HELP + "".join(f"\n          {name}" for name in commands)
        print(f"Chat '{thread}'.\n{help_text}")
        text = None  # the first pass only finishes interrupted work
        while True:
            if text == "/new":
                thread = uuid.uuid4().hex[:6]
                print(f"New chat. Reopen it later with: --thread {thread}")
            elif text == "/memory":
                print(memory.as_prompt())
            elif text == "/escalations":
                print("\n".join(map(json.dumps, tools.escalations())) or "None yet.")
            elif text in commands:
                config = {"configurable": {"thread_id": thread}}
                print(commands[text](team.get_state(config).values))
            elif text and text.startswith("/"):
                print(help_text)
            elif text != "":
                try:
                    answer = ask(team, thread, text, ask_person)
                    if answer:
                        print(f"\nTeam: {answer}")
                except (EOFError, KeyboardInterrupt):
                    break
                except Exception as error:
                    print(f"\nThat failed: {error}\nYour next message will retry it.")
            try:
                text = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text == "/quit":
                break


if __name__ == "__main__":
    main()
