# Stage 3: a team of agents

Each specialist runs the Stage 1 loop. Memory and checkpoints come from Stage 2.

## Run it
From the project folder:

```powershell
venv\Scripts\python -m pip install -r requirements.txt -c constraints.txt
venv\Scripts\python labs\stage3_multi_agent\team.py
venv\Scripts\python -m pytest tests\test_stage3_multi_agent.py
```

In Git Bash, use `/` instead of `\`.

## The team

```
You -> supervisor --tasks--> delivery | sales | forecast | policy   (in parallel)
          ^   |                          |
          |   |                       collect
          |   +<------- reports ---------+
          |   |
          |   +-- escalation --> approval (waits for a person) --> supervisor
          |   +-- policy chat --> policy desk <--> you
          |   +-- draft --> reviewer --> you
          +--- problem found ---+
```

## The five ideas

| Idea | In one line | Where in `team.py` |
|---|---|---|
| Planning | The supervisor splits a question into tasks, and replans after each report | `supervisor` |
| Orchestrator-worker | Workers do isolated tasks and report back | `Send`, `specialist`, `collect` |
| Handoff | Another agent takes over the chat and talks to you directly | `policy_desk`, `active_agent` |
| Reflection | A draft is checked, and sent back if it is wrong | `reviewer` |
| Human in the loop | The graph stops and waits, even across restarts | `approval`, `interrupt` |

**Worker or handoff?** After a worker finishes, the supervisor answers you. After a
handoff, the new agent does, and keeps the chat until it gives it back.

## Lessons from testing with real LLMs
Each of these happened, and each is now handled in code.

| What went wrong | What fixed it |
|---|---|
| Policy desk invented a "30% discount" | Policies go in its prompt, and its figures are checked |
| A monthly limit was compared with an all-time rate, and the reviewer agreed | A tool applies the rule month by month |
| A specialist's summary changed the tool's conclusion | Code copies the tool's verdict to the supervisor |
| The revenue forecast was wrong by about 50,000% | The tool refuses to return it |
| An empty approval decision made the program ask forever | The decision is wrapped so it is never empty |

**The pattern:** a prompt is a request, code is a guarantee. Let LLMs choose what to do
and explain it. Let code do the sums, apply the rules and guard the actions.

## Exercises
1. Ask "Which state has the worst late rate, and how much revenue does it bring in?"
   Why are two rounds needed?
2. Ask "What counts as a Critical delay?", then "how many orders in SP were late?"
   Find the handoff and the hand-back in the output.
3. Ask it to escalate the AL order that was the most days late. Press Ctrl+C at the approval, start again,
   and see what is waiting.
4. In `reviewer`, set `unknown = []`. Which test fails, and why?
5. Add a specialist. You need an entry in `SPECIALISTS` and a tool, and nothing else.

## Limits for now
- Groq's free tier allowed 10 requests a minute and 100 a day per model when this was
  written. A question uses about 3 to 6 on the large model. If that runs out, set
  `GROQ_MODEL=openai/gpt-oss-20b` in `.env` to use the smaller one everywhere.
- The reviewer can miss mistakes. Code checks figures and order IDs, but not names or
  reasoning.
- "Approved" tickets are saved to `data/agent_memory/escalations.jsonl`. Nothing is sent,
  and anyone at the keyboard can approve.
- The limits in `SLA_LIMITS` are copied from POL-001. Change both together.
