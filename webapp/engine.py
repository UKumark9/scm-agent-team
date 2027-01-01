"""
The chat engine: the Stage 4 team, ready for a web page. Nothing here knows about HTTP.

Each question runs in a background thread and writes its progress into a Run. The page
follows the Run, so closing or refreshing the page never interrupts an answer.
"""

import contextvars
import sys
import threading
import time
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
for stage in ("stage1_agent_loop", "stage3_multi_agent", "stage4_context"):
    sys.path.insert(0, str(PROJECT_ROOT / "labs" / stage))

from team import ask, build_team  # noqa: E402  (Stage 3)

from context import Context  # noqa: E402  (Stage 4)
from memory import UserMemory  # noqa: E402  (Stage 2)
from skill_library import SkillLibrary  # noqa: E402  (Stage 4)
from smart_team import context_report  # noqa: E402  (Stage 4)

CHATS = ("web", "chats")  # where the list of chats is kept in the store

# Which Run the current thread is working for. LangGraph copies this to the threads it
# starts, so specialists working in parallel still report to the right chat.
current_run = contextvars.ContextVar("current_run", default=None)


class Busy(Exception):
    """The chat can't do that right now. The message is safe to show."""


class Run:
    def __init__(self):
        self.steps, self.error, self.done = [], None, False


def log(text):
    run = current_run.get()
    if run:
        run.steps += [line for line in text.splitlines() if line.strip()]


def friendly(error):
    """What the page may show. Raw errors can contain account details."""
    text = str(error)
    if "per day" in text:
        return "Groq's daily limit for this model is used up. Try again later."
    if "429" in text or "rate limit" in text.lower():
        return "Groq is limiting requests. Wait a minute, then try again."
    if "401" in text or "invalid_api_key" in text:
        return "Groq rejected the API key. Check GROQ_API_KEY in .env."
    return "Something went wrong. The details are in the server window."


class Engine:
    def __init__(self, llms, tools, summarise, checkpointer, store, user="me"):
        self.tools, self.store, self.checkpointer = tools, store, checkpointer
        self.memory = UserMemory(store, user)
        self.skills = SkillLibrary()
        self.context = Context(summarise, log=log)
        tools.functions.update(
            remember=self.memory.remember,
            forget=self.memory.forget,
            load_skill=self.skills.load_skill,
        )
        self.team = build_team(
            llms,
            tools,
            self.memory.as_prompt,
            checkpointer,
            log,
            self.context,
            self.skills,
        )
        self.runs = {}
        self.lock = threading.Lock()

    # ── Reading ──────────────────────────────────────────────────────────────

    def _snapshot(self, chat_id):
        if self.store.get(CHATS, chat_id) is None:
            raise KeyError(chat_id)
        return self.team.get_state({"configurable": {"thread_id": chat_id}})

    def chats(self):
        items = self.store.search(CHATS, limit=200)
        items = sorted(items, key=lambda item: item.value["updated"], reverse=True)
        return [{"id": item.key, "title": item.value["title"]} for item in items]

    def chat(self, chat_id):
        snapshot = self._snapshot(chat_id)
        run = self.runs.get(chat_id)
        running = bool(run and not run.done)
        waiting = snapshot.interrupts
        return {
            "id": chat_id,
            "title": self.store.get(CHATS, chat_id).value["title"],
            # Only what was said. Tool calls and results stay behind the scenes.
            "messages": [
                {"role": m["role"], "text": m["content"]}
                for m in snapshot.values.get("messages", [])
                if m["role"] in ("user", "assistant") and not m.get("tool_calls")
            ],
            "running": running,
            "ticket": waiting[0].value if waiting and not running else None,
            # The last question failed partway and can be continued.
            "unfinished": bool(snapshot.next and not waiting and not running),
            "steps": run.steps if run else [],
            "error": run.error if run else None,
        }

    def context_report(self, chat_id):
        state = self._snapshot(chat_id).values
        return context_report(state, self.context, self.skills, self.memory.as_prompt())

    # ── Doing ────────────────────────────────────────────────────────────────

    def _start(self, chat_id, question=None, decide=lambda ticket: None):
        run = Run()
        with self.lock:
            previous = self.runs.get(chat_id)
            if previous and not previous.done:
                raise Busy("The team is still working on your last message.")
            self.runs[chat_id] = run

        def work():
            current_run.set(run)
            try:
                ask(self.team, chat_id, question, decide, log)
            except Exception as error:
                print(
                    f"[chat {chat_id}] {type(error).__name__}: {error}", file=sys.stderr
                )
                run.error = friendly(error)
            finally:
                run.done = True

        threading.Thread(target=work, daemon=True).start()
        return run

    def send(self, text, chat_id=None):
        """Ask a question. Starts a new chat if there is no chat_id."""
        if chat_id is None:
            chat_id = uuid.uuid4().hex
            title = " ".join(text.split())
            title = title if len(title) <= 60 else title[:57].rstrip() + "..."
        else:
            if self._snapshot(chat_id).interrupts:
                raise Busy("Approve or reject the escalation first.")
            title = self.store.get(CHATS, chat_id).value["title"]
        self._start(chat_id, text)
        self.store.put(CHATS, chat_id, {"title": title, "updated": time.time()})
        return chat_id

    def resume(self, chat_id):
        if not self.chat(chat_id)["unfinished"]:
            raise Busy("There is nothing to continue.")
        self._start(chat_id)

    def decide(self, chat_id, order_id, approved, comment=""):
        """Pass on a person's decision about one ticket, and about that ticket only."""
        ticket = self.chat(chat_id)["ticket"]
        if not ticket or ticket["order_id"] != order_id:
            raise Busy("That escalation is no longer waiting. Reload the page.")
        decisions = [{"approved": approved is True, "comment": comment}]

        def once(waiting):
            # If the team proposes another ticket, a person must decide that one too.
            if decisions and waiting == ticket:
                return decisions.pop()
            return None

        self._start(chat_id, decide=once)

    def delete(self, chat_id):
        if self.chat(chat_id)["running"]:
            raise Busy("The team is still working in this chat.")
        self.checkpointer.delete_thread(chat_id)
        self.store.delete(CHATS, chat_id)
        self.runs.pop(chat_id, None)
