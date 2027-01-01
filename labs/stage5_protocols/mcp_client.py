"""
MCP CLIENT: the Stage 1 agent, using tools it discovers at run time.

    python labs/stage5_protocols/mcp_client.py --list        # no API key needed
    python labs/stage5_protocols/mcp_client.py "Which state has the worst late rate?"

This file never mentions get_kpis or get_sales. It asks the server what it has.
Point server_command() at a different MCP server and the agent gets different tools.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage1_agent_loop"))

from agent import groq_llm, run_agent  # noqa: E402  (Stage 1)
from mcp import Client, MCPError, StdioServerParameters  # noqa: E402


def server_command():
    """How to start our server. It doesn't inherit secrets such as GROQ_API_KEY."""
    script = Path(__file__).with_name("mcp_server.py")
    return StdioServerParameters(command=sys.executable, args=[str(script)])


def to_llm_schema(tool):
    """MCP and the LLM API describe tools almost identically."""
    function = {
        "name": tool.name,
        "description": tool.description or "",
        "parameters": tool.input_schema,
    }
    return {"type": "function", "function": function}


def text_of(result):
    text = "\n".join(c.text for c in result.content if c.type == "text")
    return json.dumps({"error": text}) if result.is_error else text


async def answer(client, question, make_llm=groq_llm, log=print):
    """Run the unchanged Stage 1 loop with the server's tools."""
    tools = (await client.list_tools()).tools
    loop = asyncio.get_running_loop()

    def run_tool(name, arguments):
        # The Stage 1 loop is ordinary code in a worker thread, and MCP is async.
        # This hands the call to the async side and waits for the result.
        async def call():
            try:
                return text_of(
                    await client.call_tool(name, json.loads(arguments or "{}"))
                )
            except (MCPError, ValueError) as error:
                return json.dumps({"error": str(error)})

        return asyncio.run_coroutine_threadsafe(call(), loop).result(timeout=60)

    llm = make_llm([to_llm_schema(tool) for tool in tools])
    return await asyncio.to_thread(run_agent, question, llm, run_tool, log=log)


async def show(client):
    print("TOOLS")
    for tool in (await client.list_tools()).tools:
        print(f"  {tool.name}({', '.join(tool.input_schema['properties'])})")
    print("RESOURCES")
    for resource in (await client.list_resources()).resources:
        print(f"  {resource.uri}")
    for template in (await client.list_resource_templates()).resource_templates:
        print(f"  {template.uri_template}")
    print("PROMPTS")
    for prompt in (await client.list_prompts()).prompts:
        print(f"  {prompt.name}")
    result = await client.call_tool("get_kpis", {"group_by": "none"})
    print(f"\nExample call, get_kpis:\n  {text_of(result)}")


async def main():
    parser = argparse.ArgumentParser(description="Stage 5: an MCP client")
    parser.add_argument("question", nargs="?")
    parser.add_argument(
        "--list", action="store_true", help="show what the server offers"
    )
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
    if not args.list and not args.question:
        parser.error("give a question, or use --list")
    if args.question and not os.getenv("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is not set. Add it to .env, or use --list.")

    async with Client(server_command()) as client:
        if args.list:
            await show(client)
        else:
            try:
                result = await answer(client, args.question)
                print(f"\nANSWER: {result['answer']}")
            except Exception as error:  # for example, Groq's daily limit
                print(f"\nThat failed: {error}")


if __name__ == "__main__":
    asyncio.run(main())
