"""
Stage 1: an AI agent in plain Python, with no agent framework.

    python labs/stage1_agent_loop/agent.py "Which state has the worst delays?"
    python labs/stage1_agent_loop/agent.py --demo      # no API key needed

Start reading at run_agent(). Everything else supports it.
"""

import argparse
import json
import logging
import os
import sys
import time
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from scm_chatbot.llm.llm_client import get_model_name  # noqa: E402

DEFAULT_QUESTION = (
    "Which state has the worst late-delivery rate, "
    "and which product categories are late there?"
)

# REACT PATTERN: the prompt asks for Reason -> Act -> Observe, over and over.
SYSTEM_PROMPT = """You are a delivery analyst for a Brazilian online store.

Work in steps:
1. Reason: in one short sentence, say what you need to find out next.
2. Act: call one tool.
3. Observe: read the result, then decide whether you need another step.

Rules:
- Every figure in your answer must come from a tool result. Never guess.
- If a tool returns an error, fix your arguments and try again.
- If the question could mean two things, say which meaning you used.
- Describe results only as the tool sorted them: "most late" is not "most recent".
- Mention it when a figure is based on a small number of orders.
- When you have enough, stop calling tools and answer in a few sentences."""


def run_agent(
    question,
    call_llm,
    run_tool,
    max_steps=8,
    max_seconds=60,
    log=print,
    system_prompt=SYSTEM_PROMPT,
    history=(),
):
    """
    THE AGENT LOOP. Returns {"answer", "stop_reason", "steps", "messages"}.

    call_llm(messages) -> the LLM's reply, as a message dict
    run_tool(name, arguments_json) -> the tool's result, as text
    system_prompt and history are used from Stage 3 on, where several different
    agents share this loop.
    """
    # The LLM remembers nothing between calls. This list is its entire memory
    # of the task, so we resend all of it every time.
    messages = [
        {"role": "system", "content": system_prompt},
        *history,
        {"role": "user", "content": question},
    ]
    times_called = Counter()
    started = time.monotonic()

    def stop(reason, step, answer=None):
        log(f"\n[STOP] {reason}")
        answer = answer or f"I stopped before finishing ({reason})."
        return {
            "answer": answer,
            "stop_reason": reason,
            "steps": step,
            "messages": messages,
        }

    for step in range(1, max_steps + 1):
        # STOP CONDITION: out of time (checked between steps)
        if time.monotonic() - started > max_seconds:
            return stop("timeout", step - 1)

        log(f"\n--- Step {step} ---")
        reply = call_llm(messages)
        messages.append(reply)
        tool_calls = reply.get("tool_calls")

        # STOP CONDITION: no tool requested, so this is the final answer
        if not tool_calls:
            if not reply.get("content"):
                return stop("empty_reply", step)
            return stop("final_answer", step, reply["content"])

        if reply.get("content"):
            log(f"[REASON]  {reply['content']}")

        for call in tool_calls:
            name = call["function"]["name"]
            arguments = call["function"]["arguments"]
            log(f"[ACT]     {name}({arguments})")

            # STOP CONDITION: stuck making the same call. Warn once, then stop.
            times_called[(name, arguments)] += 1
            repeats = times_called[(name, arguments)]
            if repeats >= 3:
                return stop("repeated_call", step)
            if repeats == 2:
                result = json.dumps(
                    {"error": "You already made this exact call. Use that result."}
                )
            else:
                result = run_tool(name, arguments)

            log(f"[OBSERVE] {result}")
            # The id tells the LLM which request this result belongs to.
            messages.append(
                {"role": "tool", "tool_call_id": call["id"], "content": result}
            )

    # STOP CONDITION: too many steps
    return stop("max_steps", max_steps)


# ── Two interchangeable "brains" ─────────────────────────────────────────────


def groq_llm(tool_schemas, model=None):
    """A real LLM. It decides which tools to call."""
    from groq import BadRequestError, Groq

    # Reads GROQ_API_KEY. Free keys allow few requests per minute, so when Groq
    # says "too many requests" the client waits and tries again.
    client = Groq(timeout=30, max_retries=6)
    options = {"tools": tool_schemas} if tool_schemas else {}

    def request(messages):
        return client.chat.completions.create(
            model=model or get_model_name(),
            messages=messages,
            temperature=0.1,
            **options,
        )

    def call_llm(messages):
        try:
            response = request(messages)
        except BadRequestError as error:
            # Now and then the LLM writes a malformed tool call. Try once more.
            if "tool_use_failed" not in str(error):
                raise
            response = request(messages)
        message = response.choices[0].message
        reply = {"role": "assistant", "content": message.content or ""}
        if message.tool_calls:
            reply["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    },
                }
                for call in message.tool_calls
            ]
        return reply

    return call_llm


def scripted_llm():
    """
    A fake LLM for learning and tests. Its choices are hard-coded for
    DEFAULT_QUESTION, but the tools it calls and their figures are real.
    """

    def ask(reason, call_id, **arguments):
        function = {"name": "get_kpis", "arguments": json.dumps(arguments)}
        call = {"id": call_id, "type": "function", "function": function}
        return {"role": "assistant", "content": reason, "tool_calls": [call]}

    def call_llm(messages):
        seen = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if not seen:
            return ask("First I need the worst state.", "1", group_by="state", limit=3)
        worst = seen[0]["rows"][0]
        if len(seen) == 1:
            reason = f"{worst['state']} is worst. Now I'll check categories there."
            return ask(reason, "2", group_by="category", state=worst["state"], limit=3)
        categories = ", ".join(
            f"{r['category']} ({r['late_orders']} of {r['delivered_orders']} late)"
            for r in seen[1]["rows"]
        )
        answer = (
            f"{worst['state']} has the worst late-delivery rate: "
            f"{worst['late_rate_pct']}% of {worst['delivered_orders']} delivered "
            f"orders. Its worst categories are {categories}."
        )
        return {"role": "assistant", "content": answer}

    return call_llm


def main():
    parser = argparse.ArgumentParser(description="Stage 1: a hand-written agent loop")
    parser.add_argument("question", nargs="?", default=DEFAULT_QUESTION)
    parser.add_argument("--demo", action="store_true", help="scripted LLM, no API key")
    parser.add_argument("--max-steps", type=int, default=8)
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.disable(logging.WARNING)  # hide data-loading messages

    from dotenv import load_dotenv
    from tools import TOOL_SCHEMAS, SupplyChainTools

    load_dotenv(PROJECT_ROOT / ".env")
    if args.demo:
        if args.question != DEFAULT_QUESTION:
            parser.error("--demo only knows the default question")
        print("DEMO: the LLM's decisions are scripted; the tools and figures are real.")
        call_llm = scripted_llm()
    elif os.getenv("GROQ_API_KEY"):
        print(f"Model: {get_model_name()}")
        call_llm = groq_llm(TOOL_SCHEMAS)
    else:
        parser.error("GROQ_API_KEY is not set. Add it to .env, or use --demo.")

    print(f"Question: {args.question}")
    tools = SupplyChainTools()
    result = run_agent(args.question, call_llm, tools.run_tool, args.max_steps)
    print(f"\nANSWER: {result['answer']}")


if __name__ == "__main__":
    main()
