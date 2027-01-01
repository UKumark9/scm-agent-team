# Web app

Chat with the supply chain team in a browser. This is the Stage 4 team from `labs/`, with
a page in front of it.

## Run it
From the project folder:

```powershell
venv\Scripts\python -m pip install -r requirements.txt -c constraints.txt
venv\Scripts\python webapp\server.py
```

In Git Bash, use `/` instead of `\`. Your browser opens http://127.0.0.1:8000. It needs
`GROQ_API_KEY` in `.env`. Press Ctrl+C in the terminal to stop. Use `--port 8001` if the
port is taken.

## What it does
- Shows the team's steps as they happen. Refreshing the page doesn't interrupt them.
- Keeps every chat, and lets you reopen or delete them.
- Asks you to approve or reject each escalation. Approved ones are saved, never sent.
- Lets you see and delete what it remembers about you.
- Lets you continue a question that failed partway, for example at a Groq limit.

## How it works

```
browser page --question--> server.py --> engine.py --> the team (in its own thread)
             <--live steps--            <-- Run --
```

| File | Job |
|---|---|
| `engine.py` | Runs the team, and knows nothing about the web |
| `server.py` | Web addresses (FastAPI), and safety checks on each request |
| `static/app.js` | The page |
| `static/markdown.js` | Shows an answer's tables and lists, never running code in it |

http://127.0.0.1:8000/docs lists every address and lets you try it. That page needs an
internet connection. Requests you send there are real: Approve really approves.

Chats are saved in `data/agent_memory/web_chats.db`. Remembered facts and escalations are
shared with the `labs/` programs.

## Limits
- One person, one computer. There is no login, so the server refuses connections from
  other machines. Don't change that without adding one.
- An answer appears all at once, because the reviewer checks it first.
- There is no Stop button.
- The steps behind an answer are kept only until your next question or a restart.

## Tests
```powershell
venv\Scripts\python -m pytest tests\test_webapp.py
```
