# Web app

Chat with the supply chain team in a browser. This is the Stage 4 team from `labs/`, with
a page in front of it.

## Run it
From the project folder, with [Node.js](https://nodejs.org/) 26 installed:

```powershell
venv\Scripts\python -m pip install -r requirements.txt -c constraints.txt
npm --prefix webapp\frontend ci
npm --prefix webapp\frontend run build
venv\Scripts\python webapp\server.py
```

In Git Bash, use `/` instead of `\`. Your browser opens http://127.0.0.1:8000. It needs
`GROQ_API_KEY` in `.env`. Press Ctrl+C in the terminal to stop. Use `--port 8001` if the
port is taken.

To work on the page, leave `server.py` running and use `npm --prefix webapp\frontend run dev`
in a second terminal. Open the address it prints: the page updates as you edit it.

## What it does
- Lets each person register and sign in, with their own chats and memory.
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
| `accounts.py` | Users, passwords and sessions |
| `engine.py` | Runs the team, and knows nothing about the web |
| `server.py` | Web addresses (FastAPI), and safety checks on each request |
| `frontend/src/App.jsx` | The React page: shows sign-in or the chat |
| `frontend/src/AuthPage.jsx` | Signing in and registering |
| `frontend/src/ChatPage.jsx` | The chat, and following the team's progress |
| `frontend/src/Markdown.jsx` | Shows an answer's tables and lists, never running code in it |

http://127.0.0.1:8000/docs lists every address and lets you try it. That page needs an
internet connection. Requests you send there are real: Approve really approves.

Chats are saved in `data/agent_memory/web_chats.db`. Accounts are in `users.db` beside
it. Escalations are one list, shared by every account and with the `labs/` programs.

## Accounts
- Passwords are stored only as salted scrypt hashes, and session tokens only as hashes.
- The session cookie can't be read by scripts, and lasts 14 days.
- After 5 wrong passwords, an account can't be signed in to from that address for 15 minutes.
- Someone else's chat looks the same as one that doesn't exist.

## Limits
- One computer. There is no HTTPS, so the server refuses connections from other machines.
  Put it behind HTTPS before changing that.
- Anyone who can open the page can register. Email addresses are not verified.
- A forgotten password can't be reset, because the app can't send email.
- An answer appears all at once, because the reviewer checks it first.
- There is no Stop button.
- The steps behind an answer are kept only until your next question or a restart.

## Tests
```powershell
venv\Scripts\python -m pytest tests\test_webapp.py
npm --prefix webapp\frontend test
```
