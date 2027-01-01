# Stage 5: MCP, the OpenAI Agents SDK and A2A

Until now everything ran inside one program. This stage connects it to the outside.

## Run it
From the project folder. In Git Bash, use `/` instead of `\`.

```powershell
venv\Scripts\python -m pip install -r requirements.txt -c constraints.txt

venv\Scripts\python labs\stage5_protocols\mcp_client.py --list     # no API key needed
venv\Scripts\python labs\stage5_protocols\mcp_client.py "Which state has the worst late rate?"
venv\Scripts\python labs\stage5_protocols\sdk_team.py

venv\Scripts\python labs\stage5_protocols\a2a_server.py            # leave this running
venv\Scripts\python labs\stage5_protocols\a2a_client.py --card     # in a second terminal
venv\Scripts\python labs\stage5_protocols\a2a_client.py "An order came 12 days late. What is the customer owed?"

venv\Scripts\python -m pytest tests\test_stage5_protocols.py
```

## How they fit together

```
customer service agent --A2A--> Stage 3 team           (agent to agent)

Stage 1 agent ----MCP----+
SDK team ---------MCP----+--> mcp_server.py --> data    (agent to tools)
Claude, an IDE ---MCP----+
```

## The four ideas

| Idea | In one line | Where |
|---|---|---|
| MCP server | Offers tools, documents and prompts to any AI app | `mcp_server.py` |
| MCP client | Asks a server what it has, then uses it | `mcp_client.py` |
| OpenAI Agents SDK | A ready-made agent loop, handoffs, memory and approvals | `sdk_team.py` |
| A2A | One agent asks another for help over the network | `a2a_server.py`, `a2a_client.py` |

## MCP or A2A?

| | MCP | A2A |
|---|---|---|
| Connects an agent to | Tools and data | Another agent |
| You send | A function name and arguments | A question in plain language |
| You discover it by | Listing its tools | Reading its agent card |
| Who does the thinking | You | They do |
| Long work | Usually one call, one result | A task with states you can follow |

## What you wrote by hand, and what the SDK calls it

| Your code | OpenAI Agents SDK |
|---|---|
| `run_agent` loop (Stage 1) | `Runner.run` |
| `max_steps` | `max_turns` |
| JSON tool schemas | `@function_tool`, from type hints |
| Specialists and `Send` (Stage 3) | `agent.as_tool()` |
| `transfer_to_policy` and `active_agent` | `handoffs=[...]` and `last_agent` |
| `interrupt` and `approval` | `needs_approval` and `result.interruptions` |
| Checkpointer and `thread_id` (Stage 2) | `SQLiteSession` |

The SDK version is much shorter. It has no reviewer, figure check, policy verdicts or
crash recovery in the middle of a question: you would add those yourself.

## Lesson from testing
Over MCP, an LLM wrote "I should check AL" and then sent `state: null`, three times. The
type hint `str | None` had produced a schema that offered null and didn't describe the
parameter. Generated schemas save typing, but the LLM sees only the schema, so read it.

## Safety choices worth copying
- The MCP server only reads. Nothing it offers can save or send.
- It doesn't receive your Groq key. A client passes a server only basic settings.
- The SDK normally sends a record of each run to OpenAI. `set_tracing_disabled(True)`
  turns that off.
- A remote agent can't approve an escalation, and sees no internal error details.
- The A2A server accepts connections from this computer only, because it has no login.

## Exercises
1. Run `mcp_client.py --list`. Add a tool to `mcp_server.py` and list again. Did the
   client need changing?
2. In `sdk_team.py`, ask for the most delayed AL order to be escalated. Reject it, then
   ask again and approve. Which object holds the paused run?
3. Ask the SDK team "What counts as a Critical delay?", then "How many late orders does
   SP have?" Watch the name in front of each answer.
4. Start the A2A server and open http://127.0.0.1:9999/.well-known/agent-card.json in a
   browser. What does it reveal about the team, and what does it hide?
5. Harder: connect an AI app you already use to `mcp_server.py`. It needs the full path
   to `venv\Scripts\python.exe` as the command, and to `mcp_server.py` as the argument.

## Limits for now
- Groq's free tier allowed 100 requests a day per model when this was written. An A2A
  question costs the most: the calling agent and the whole team both use requests.
- `a2a_server.py` keeps chats in memory and forgets them when it stops.
- Cancelling an A2A task doesn't stop a question already being answered.
- Before offering either server beyond this computer, add logins and encryption.
