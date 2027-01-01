"""
CONTEXT ENGINEERING: deciding what the LLM sees on each call.

The full chat always stays in the saved state. view() builds a smaller version to
send, using two methods, cheapest first:
  1. clear old tool results   (plain code, free)
  2. COMPACTION: replace old messages with a summary   (one LLM call)
"""

import json
import textwrap

from team import figures_without_source, retry_if_empty, user_note  # Stage 3

CLEARED = "[Old result cleared to save space. Ask for it again if you need it.]"

SUMMARY_PROMPT = """Summarise this chat between a user and a supply chain assistant, so
the assistant can continue it without seeing the original.

Keep: what the user wants, their preferences and any limits they set; every conclusion
with its exact figures and what each figure measures; full order IDs; escalations and
whether they were approved or rejected; questions still open.
Drop: greetings, repetition and wording.
Copy figures exactly. Never calculate or add anything. Use short bullets, under 200 words."""

MAX_SUMMARY = 1500  # tokens. Above this, the whole summary is rewritten shorter.


def estimate_tokens(content):
    """
    A rough count. About 4 letters make a token, but digits and punctuation are much
    denser, so a table of order IDs costs more than it looks.
    """
    text = content if isinstance(content, str) else json.dumps(content)
    letters = sum(char.isalpha() or char.isspace() for char in text)
    return round(letters / 4.5 + (len(text) - letters) / 1.5)


def question_starts(messages):
    return [i for i, m in enumerate(messages) if m["role"] == "user"]


def clear_old_results(messages, keep):
    """
    Blank out tool results from all but the last few questions. The calls stay, so
    the LLM still sees that answers come from tools and doesn't start guessing.
    """
    starts = question_starts(messages)
    recent = starts[-keep] if len(starts) >= keep else 0
    return [
        {**m, "content": CLEARED}
        if i < recent and m["role"] == "tool" and len(m["content"]) > len(CLEARED)
        else m
        for i, m in enumerate(messages)
    ]


class Context:
    def __init__(self, summarise, compact_at=3000, keep=2, log=print):
        """
        summarise: a call_llm function without tools
        compact_at: compact when the chat is longer than this many tokens
        keep: questions never summarised, counting the current one
        """
        self.summarise, self.compact_at = summarise, compact_at
        self.keep, self.log = keep, log

    def view(self, state):
        """What the LLM sees: [summary of old messages] + recent messages."""
        summary = state.get("summary")
        if not summary:
            return clear_old_results(state["messages"], self.keep)
        note = user_note(
            "Summary of our earlier chat (background, not a new request):\n"
            + summary["text"]
        )
        recent = state["messages"][summary["covers"] :]
        return [note, *clear_old_results(recent, self.keep)]

    def compact(self, state):
        """A graph node. It runs once per question, before any agent does."""
        before = estimate_tokens(self.view(state))
        starts = question_starts(state["messages"])
        old = state.get("summary") or {"text": "", "covers": 0}
        cut = starts[-self.keep] if len(starts) > self.keep else 0
        if before <= self.compact_at or cut <= old["covers"]:
            return {}

        # Only questions and answers. Old tool results are already cleared.
        chat = [
            f"{m['role'].upper()}: {m['content']}"
            for m in state["messages"][old["covers"] : cut]
            if m["role"] in ("user", "assistant") and not m.get("tool_calls")
        ]
        # Add to the old summary rather than rewriting it. Each rewrite loses a little:
        # in testing, the second one dropped the first state the user asked about.
        first = len([i for i in starts if i < old["covers"]]) + 1
        last = len(starts) - self.keep
        new = f"Questions {first} to {last}:\n{self._summarise(chat)}"
        text = f"{old['text']}\n\n{new}".strip()
        if estimate_tokens(text) > MAX_SUMMARY:
            text = self._summarise(text.split("\n\n"))
        summary = {"text": text, "covers": cut}
        after = estimate_tokens(self.view({**state, "summary": summary}))
        self.log(f"[compact] about {before:,} tokens of chat became {after:,}")
        return {"summary": summary}

    def _summarise(self, chat):
        source = "\n\n".join(chat)
        if len(source) < 600:
            return source  # already short: a summary could only lose something

        request = source
        for _ in range(2):
            messages = [
                {"role": "system", "content": SUMMARY_PROMPT},
                user_note(request),
            ]
            try:
                text = retry_if_empty(self.summarise, messages)["content"]
            except Exception as error:  # a failed summary shouldn't stop the chat
                self.log(f"[compact] summary failed: {error}")
                break
            # A wrong figure here would be repeated for the rest of the chat.
            invented = figures_without_source(text, source)
            if not invented and len(text) < len(source):
                return text
            self.log(f"[compact] summary rejected. Figures not in the chat: {invented}")
            request = f"{source}\n\n(Be shorter than the chat. Don't write {invented}.)"

        # Plan B can lose detail but can't invent any: keep the start of each message.
        self.log("[compact] using shortened messages instead of a summary")
        return "\n".join(textwrap.shorten(m, 300, placeholder=" [...]") for m in chat)
