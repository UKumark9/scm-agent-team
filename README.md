# Supply chain agent team

Ask questions about a Brazilian online store's deliveries, sales and policies, and a team
of AI agents works out the answer.

```
you --> supervisor --tasks--> delivery | sales | forecast | policy   (in parallel)
            |                              |
            |<---------- reports ----------+
            +--> reviewer --> answer
            +--> approval: you approve or reject each escalation
```

- **Figures come from code.** Agents get them from tools, and each answer's numbers are
  checked against the tool results before you see it.
- **You stay in control.** Nothing is saved without your approval, and nothing is sent.
- **It remembers.** Chats survive a restart. You can see and delete what it knows about you.

## Run it
You need Python 3.14, [Node.js](https://nodejs.org/) 26 and a free [Groq API key](https://console.groq.com/). In PowerShell:

```powershell
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt -c constraints.txt
powershell -ExecutionPolicy Bypass -File scripts\fetch_data.ps1
copy .env.example .env      # then put your key in .env
npm --prefix webapp\frontend ci
npm --prefix webapp\frontend run build
venv\Scripts\python webapp\server.py
```

Your browser opens http://127.0.0.1:8000. Create an account there to start.

With Docker, after the download and `.env` steps: `docker compose up --build`. It needs no
Node.js.

## What's inside

| Folder | Contents |
|---|---|
| [webapp/](webapp/README.md) | The web app: accounts, FastAPI and a React page |
| [labs/](labs/) | The agents, built up in five stages. Each has a `NOTES.md` with exercises |
| `src/scm_chatbot/` | Data loading and forecasting |
| [data/](data/README.md) | Where the data comes from, its licence, and reference figures |
| `tests/` | No API key needed |

| Stage | Topics |
|---|---|
| [1](labs/stage1_agent_loop/NOTES.md) | Tool calling, the agent loop, ReAct, stop conditions |
| [2](labs/stage2_langgraph/NOTES.md) | LangGraph, checkpoints, short- and long-term memory |
| [3](labs/stage3_multi_agent/NOTES.md) | Planning, orchestrator-worker, handoffs, reflection, human in the loop |
| [4](labs/stage4_context/NOTES.md) | Context engineering, compaction, agent skills |
| [5](labs/stage5_protocols/NOTES.md) | MCP, the OpenAI Agents SDK, A2A |

The web app runs the Stage 4 team.

## Tests
```powershell
venv\Scripts\python -m pip install -r requirements-dev.txt -c constraints.txt
venv\Scripts\python -m pytest
venv\Scripts\python -m ruff check .
npm --prefix webapp\frontend test
```

## Limits
- For one computer. People who share it can each have an account, but without HTTPS the
  app should not be opened to a network.
- Answers can be wrong. The checks catch invented figures, not every mistake in reasoning.
- Revenue forecasts are refused, because the engine is too inaccurate for them.
- The policies in `data/sample_docs/` are invented for this demo.

## Licence
The code is under the [MIT licence](LICENSE). The dataset is not included, and has its own
licence, which allows **non-commercial use only**. See [data/README.md](data/README.md).
