"""
The chat engine: the Stage 4 team, ready for a web page. Nothing here knows about HTTP.

Each question runs in a background thread and writes its progress into a Run. The page
follows the Run, so closing or refreshing the page never interrupts an answer.

Every chat and remembered fact belongs to one user. Asking for someone else's chat gives
the same KeyError as asking for one that doesn't exist.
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


def chats_of(user):
    """Where a user's list of chats is kept in the store."""
    return ("web", "chats", user)


# Which Run the current thread is working for. LangGraph copies this to the threads it
# starts, so specialists working in parallel still report to the right chat.
current_run = contextvars.ContextVar("current_run", default=None)
# Whose question it is, so that the team reads and writes the right person's memory.
current_user = contextvars.ContextVar("current_user")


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
    def __init__(self, llms, tools, summarise, checkpointer, store):
        self.tools, self.store, self.checkpointer = tools, store, checkpointer
        self.skills = SkillLibrary()
        self.context = Context(summarise, log=log)
        tools.functions.update(
            remember=lambda fact: self.memory(current_user.get()).remember(fact),
            forget=lambda fact_id: self.memory(current_user.get()).forget(fact_id),
            load_skill=self.skills.load_skill,
        )
        self.team = build_team(
            llms,
            tools,
            lambda: self.memory(current_user.get()).as_prompt(),
            checkpointer,
            log,
            self.context,
            self.skills,
        )
        self.runs = {}
        self.lock = threading.Lock()

    # ── Reading ──────────────────────────────────────────────────────────────

    def memory(self, user):
        return UserMemory(self.store, user)

    def _entry(self, user, chat_id):
        """The chat's title and date. Every use of a chat must pass through here."""
        item = self.store.get(chats_of(user), chat_id)
        if item is None:
            raise KeyError(chat_id)
        return item.value

    def run(self, user, chat_id):
        self._entry(user, chat_id)
        return self.runs.get(chat_id)

    def _snapshot(self, user, chat_id):
        self._entry(user, chat_id)
        return self.team.get_state({"configurable": {"thread_id": chat_id}})

    def chats(self, user):
        items = self.store.search(chats_of(user), limit=200)
        items = sorted(items, key=lambda item: item.value["updated"], reverse=True)
        return [{"id": item.key, "title": item.value["title"]} for item in items]

    def chat(self, user, chat_id):
        snapshot = self._snapshot(user, chat_id)
        run = self.runs.get(chat_id)
        running = bool(run and not run.done)
        waiting = snapshot.interrupts
        return {
            "id": chat_id,
            "title": self._entry(user, chat_id)["title"],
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

    def context_report(self, user, chat_id):
        state = self._snapshot(user, chat_id).values
        facts = self.memory(user).as_prompt()
        return context_report(state, self.context, self.skills, facts)

    # ── Doing ────────────────────────────────────────────────────────────────

    def _start(self, user, chat_id, question=None, decide=lambda ticket: None):
        run = Run()
        with self.lock:
            previous = self.runs.get(chat_id)
            if previous and not previous.done:
                raise Busy("The team is still working on your last message.")
            self.runs[chat_id] = run

        def work():
            current_run.set(run)
            current_user.set(user)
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

    def send(self, user, text, chat_id=None):
        """Ask a question. Starts a new chat if there is no chat_id."""
        if chat_id is None:
            chat_id = uuid.uuid4().hex
            title = " ".join(text.split())
            title = title if len(title) <= 60 else title[:57].rstrip() + "..."
        else:
            if self._snapshot(user, chat_id).interrupts:
                raise Busy("Approve or reject the escalation first.")
            title = self._entry(user, chat_id)["title"]
        self._start(user, chat_id, text)
        entry = {"title": title, "updated": time.time()}
        self.store.put(chats_of(user), chat_id, entry)
        return chat_id

    def resume(self, user, chat_id):
        if not self.chat(user, chat_id)["unfinished"]:
            raise Busy("There is nothing to continue.")
        self._start(user, chat_id)

    def decide(self, user, chat_id, order_id, approved, comment=""):
        """Pass on a person's decision about one ticket, and about that ticket only."""
        ticket = self.chat(user, chat_id)["ticket"]
        if not ticket or ticket["order_id"] != order_id:
            raise Busy("That escalation is no longer waiting. Reload the page.")
        decisions = [{"approved": approved is True, "comment": comment}]

        def once(waiting):
            # If the team proposes another ticket, a person must decide that one too.
            if decisions and waiting == ticket:
                return decisions.pop()
            return None

        self._start(user, chat_id, decide=once)

    def delete(self, user, chat_id):
        if self.chat(user, chat_id)["running"]:
            raise Busy("The team is still working in this chat.")
        self.checkpointer.delete_thread(chat_id)
        self.store.delete(chats_of(user), chat_id)
        self.runs.pop(chat_id, None)
