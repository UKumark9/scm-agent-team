# Stage 4: context engineering, compaction and skills

The Stage 3 team, with control over what the LLM sees on each call.

## Run it
From the project folder:

```powershell
venv\Scripts\python labs\stage4_context\smart_team.py
venv\Scripts\python labs\stage4_context\smart_team.py --compact-at 400   # compacts early
venv\Scripts\python -m pytest tests\test_stage4_context.py
```

In Git Bash, use `/` instead of `\`. New commands: `/context`, `/summary`, `/skills`.

## What happens to each question

```
question -> compact? --> supervisor --> (load_skill) --> specialists, as in Stage 3
              |              ^
      saved chat (full)      | view(): summary + recent messages
              +--------------+
```

The saved chat is never shortened. Only the view sent to the LLM is.

## The three ideas

| Idea | In one line | Where |
|---|---|---|
| Context engineering | Choose what the LLM sees on each call | `Context.view`, `/context` |
| Compaction | Replace old messages with a summary | `Context.compact` |
| Agent skills | Procedures loaded only when needed | `skill_library.py`, `skills/` |

## Four ways to manage context

| Method | Where this project does it |
|---|---|
| Write it down elsewhere | Long-term memory (Stage 2), the saved chat |
| Select only what's needed | Skills; each specialist's own short tool menu |
| Compress | Clearing old tool results, compaction |
| Isolate | Specialists work in private and return only a report (Stage 3) |

## Tool, skill or specialist?

| | Gives the agent | Example |
|---|---|---|
| Tool | An ability | `get_kpis` |
| Skill | A way of doing a job | `state-health-check` |
| Specialist | A separate worker with its own context | delivery |

## Lessons from testing

| What went wrong | What fixed it |
|---|---|
| The second summary rewrote the first and dropped SP, so the agent said "we looked at RJ first" | New summaries are added to the old one, labelled with question numbers |
| A summary was longer than the short chat it replaced | Short chats are copied word for word, with no LLM call |
| "4 characters per token" counted only half the tokens in data full of IDs | Digits and punctuation count for more |

The first one matters most. Every figure in the wrong answer was real, so the figure
check passed. Code can spot an invented figure, but not a missing fact.

## Exercises
1. Type `/context`, ask "Do a health check on SP", then type it again. What grew?
2. Start with `--compact-at 400`. Ask about four states, then "which did we look at
   first?" Look at `/summary`.
3. Ask for one late rate in RJ. Is a skill loaded? It shouldn't be. Why?
4. Write your own skill: copy a folder in `skills/`, rename it, and edit SKILL.md. No
   Python needed. Then make its description vague and see whether it is still chosen.
5. Harder: add a `search_chat` tool that looks things up in the full saved chat.

## Limits for now
- A summary can leave something out. Above 1,500 tokens the whole summary is rewritten
  shorter, which loses detail.
- Compaction runs between questions, not in the middle of one.
- Token counts are estimates. They were within about 15% for text and data in one check,
  but about double for the tool menu.
- Real skills can also include scripts and extra files. These have only SKILL.md.
- Groq's free tier allowed 100 requests a day per model when this was written. A skill
  adds one request to a question.
