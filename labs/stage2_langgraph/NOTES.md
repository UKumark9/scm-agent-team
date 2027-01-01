# Stage 2: LangGraph, checkpoints and memory

Same LLM function and data tools as Stage 1. Only the loop and the memory are new.

## Run it
From the project folder:

```powershell
venv\Scripts\python -m pip install -r requirements.txt -c constraints.txt
venv\Scripts\python labs\stage2_langgraph\graph_agent.py
venv\Scripts\python -m pytest tests\test_stage2_langgraph.py
```

## The graph

```
START -> llm --(tool requested)--> tools --(steps left)--> llm
          |                          |
          (no tool)                  (out of steps)
          v                          v
         END <------------------- wrap_up
```

## Stage 1 to Stage 2

| Stage 1 | Stage 2 |
|---|---|
| `while`/`for` loop | Nodes joined by edges |
| `if not tool_calls: return` | Conditional edge `after_llm` |
| `messages` variable, lost on exit | `ChatState`, saved after every node |
| Out of steps: findings thrown away | `wrap_up` answers with what it has |
| Same call three times: stop | Same call again: refused; the step limit ends it |
| 60-second limit | 30-second limit per LLM request, plus the step limit |

## The ideas

| Idea | In one line | Where |
|---|---|---|
| State | The data passed between nodes; a reducer says how to merge changes | `ChatState` |
| Checkpoint | A saved copy of the state after each node | `graph.compile(checkpointer=...)` |
| Short-term memory | One chat's messages, found by `thread_id` | `ask()` |
| Long-term memory | Facts about a user, shared by all their chats | `memory.py` |

| | Short-term | Long-term |
|---|---|---|
| Holds | The whole conversation | A few chosen facts |
| Belongs to | One chat (`thread_id`) | One user |
| Saved by | The checkpointer, automatically | The LLM calling `remember` |
| File in `data/agent_memory/` | `chats.db` | `facts.db` |

## Exercises
1. Ask "Late rate in AL?", then "what about SP?". Type `/new` and ask "what about SP?"
   again. The second time it has to guess what you want to know about SP.
2. Say "I manage SP". Type `/new`, then ask about "my region". Try `/memory`.
3. Run with `--simulate-crash --ask "Late rate in RJ?"`, then start it normally.
4. Type `/steps` after a question. Match each line to a node in the graph.
5. Remove `operator.add` from `ChatState`. Which memory breaks, and why?

## Check yourself
- Why is the system prompt not stored in the state?
- Why does a resumed run not repeat the tool call?
- What would go wrong if `steps` used `operator.add`?

## Limits for now
- Groq's free tier allowed 10 requests a minute when this was written, and one question
  takes 2 to 4. If the agent pauses, it is probably waiting for that limit.
- Every message is resent each time, so long chats get slow and costly. Stage 4 adds
  compaction.
- `--user` is just a name you type, not a login.
- The memory files are not encrypted. Git ignores them.
