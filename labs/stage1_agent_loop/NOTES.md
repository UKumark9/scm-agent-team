# Stage 1: the agent loop

An agent is an LLM in a loop with tools. The LLM decides, your code acts.

## Run it
From the project folder:

```powershell
# One-time setup
python -m venv venv
venv\Scripts\python -m pip install pandas groq python-dotenv pytest scikit-learn

# No API key needed: scripted decisions, real tools and figures
venv\Scripts\python labs\stage1_agent_loop\agent.py --demo

# A real LLM: needs GROQ_API_KEY in .env
venv\Scripts\python labs\stage1_agent_loop\agent.py "Which month had the most late orders?"

# Tests
venv\Scripts\python -m pytest tests\test_stage1_agent_loop.py
```

## The four ideas

| Idea | In one line | Where |
|---|---|---|
| Tool calling | The LLM asks for a function by name; your code runs it | `tools.py`: `TOOL_SCHEMAS`, `run_tool` |
| Agent loop | Call the LLM, run the tool, add the result, repeat | `agent.py`: `run_agent` |
| ReAct | Reason, act, observe, so each step uses the last result | `agent.py`: `SYSTEM_PROMPT` |
| Stop conditions | Rules that guarantee the loop ends | `agent.py`: every `stop(...)` |

## Remember
- **The LLM has no memory between calls.** The `messages` list is resent every time.
- **The LLM sees only the tool's description**, never its code.
- **Tool errors go back to the LLM as text**, so it can correct itself.
- **Workflow or agent?** If your code picks the next step, it's a workflow. If the
  LLM picks it, it's an agent.

## Stop conditions here

| Reason | When |
|---|---|
| `final_answer` | The LLM replies without asking for a tool |
| `max_steps` | 8 steps used |
| `timeout` | 60 seconds passed (checked between steps) |
| `repeated_call` | The same call is made a third time; the second gets a warning |
| `empty_reply` | The LLM returns nothing |

## Exercises
1. Run `--demo --max-steps 1`. What is lost, and how could the agent still give a
   partial answer?
2. With a real LLM, ask about the state "XX". Watch it read the error and recover.
3. Blank out the `get_kpis` description in `TOOL_SCHEMAS` and ask again. What changes?
4. Add an `avg_days_late` option to `sort_by`. You need to change both halves of the
   tool.

## Check yourself
- Why must a tool result carry `tool_call_id`?
- What would happen if we didn't append the LLM's reply to `messages`?
- Why are groups under 20 orders hidden from the LLM?

## A note on the late rate
This lab divides by **delivered** orders (6.77%). `SCMAnalytics` in `src/` divides by **all**
orders (6.57%). Both are valid, but they answer different questions.
