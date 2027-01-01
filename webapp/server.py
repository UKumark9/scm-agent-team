"""
The web app: chat with the supply chain team in a browser.

    python webapp/server.py        then open http://127.0.0.1:8000

http://127.0.0.1:8000/docs lists every address below, and lets you try each one.
"""

import argparse
import asyncio
import json
import logging
import os
import sys
import webbrowser
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine import PROJECT_ROOT, Busy, Engine  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.trustedhost import TrustedHostMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, StrictBool, StringConstraints  # noqa: E402

MAX_QUESTION = 4000  # characters


# What the page may send. FastAPI checks each request against these before our code runs.


class Question(BaseModel):
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION),
    ]


class Decision(BaseModel):
    order_id: str
    approved: StrictBool  # a real true or false: the word "true" must not approve
    comment: Annotated[str, StringConstraints(max_length=500)] = ""


SAME_SITE = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
# FastAPI's documentation page loads its own script and styles from a public site.
DOCS = (
    "default-src 'self'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; frame-ancestors 'none'"
)


class OnlyOurPage:
    """
    Any website you visit can try to send requests to this computer. Without this
    check, one could approve an escalation for you. Browsers always say which site a
    request comes from, and only our own page is allowed to change anything.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            origin = headers.get("origin")
            if origin is not None:
                ours = urlsplit(origin).netloc == headers.get("host")
            else:
                # Not from a page. Other programs must send this header.
                ours = headers.get("x-requested-with") == "scm-chat"
            if scope["method"] not in ("GET", "HEAD") and not ours:
                reply = JSONResponse({"error": "Not allowed"}, 403)
                return await reply(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                policy = DOCS if scope["path"] == "/docs" else SAME_SITE
                message["headers"] = [
                    *message["headers"],
                    (b"content-security-policy", policy.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"cache-control", b"no-cache"),
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)


def build_app(engine, hosts=("127.0.0.1", "localhost")):
    app = FastAPI(title="Supply chain team", redoc_url=None)
    app.add_middleware(OnlyOurPage)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))

    # ── Errors: every one reaches the page as {"error": "..."} ───────────────

    def reply_with(status, message=str):
        return lambda request, error: JSONResponse({"error": message(error)}, status)

    def what_is_wrong(error):
        first = error.errors()[0]
        return f"{first['loc'][-1]}: {first['msg']}"

    app.add_exception_handler(Busy, reply_with(409))
    app.add_exception_handler(ValueError, reply_with(400))
    app.add_exception_handler(KeyError, reply_with(404, lambda error: "Not found"))
    app.add_exception_handler(RequestValidationError, reply_with(400, what_is_wrong))

    # ── Chats ────────────────────────────────────────────────────────────────
    # These are plain functions, not async, so FastAPI runs each in its own thread
    # and a slow one doesn't hold up the rest.

    @app.get("/api/chats")
    def list_chats():
        return {"chats": engine.chats()}

    @app.post("/api/chats")
    def start_chat(question: Question):
        """Start a new chat with its first question."""
        return {"id": engine.send(question.text)}

    @app.get("/api/chats/{chat_id}")
    def read_chat(chat_id: str):
        return engine.chat(chat_id)

    @app.delete("/api/chats/{chat_id}")
    def delete_chat(chat_id: str):
        engine.delete(chat_id)
        return {}

    @app.post("/api/chats/{chat_id}/messages")
    def ask_question(chat_id: str, question: Question):
        return {"id": engine.send(question.text, chat_id)}

    @app.post("/api/chats/{chat_id}/decision")
    def decide(chat_id: str, decision: Decision):
        """Approve or reject the escalation that is waiting."""
        engine.decide(chat_id, decision.order_id, decision.approved, decision.comment)
        return {}

    @app.post("/api/chats/{chat_id}/resume")
    def resume(chat_id: str):
        """Continue a question that failed partway."""
        engine.resume(chat_id)
        return {}

    @app.get("/api/chats/{chat_id}/context")
    def read_context(chat_id: str):
        return {"text": engine.context_report(chat_id)}

    @app.get("/api/chats/{chat_id}/events")
    async def follow_progress(chat_id: str):
        """Live progress. Sends each step as it happens, then "done"."""
        run = engine.runs.get(chat_id)

        async def stream():
            sent = 0
            while run:
                done = run.done  # read first, so no step is missed at the end
                for step in run.steps[sent:]:
                    sent += 1
                    yield f"event: step\ndata: {json.dumps(step)}\n\n"
                if done:
                    break
                await asyncio.sleep(0.2)
            yield "event: done\ndata: {}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream")

    # ── Memory and escalations ───────────────────────────────────────────────

    @app.get("/api/memory")
    def read_memory():
        facts = engine.memory.facts()
        return {"facts": [{"id": key, "text": text} for key, text in facts.items()]}

    @app.delete("/api/memory/{fact_id}")
    def forget(fact_id: str):
        return engine.memory.forget(fact_id)

    @app.get("/api/escalations")
    def list_escalations():
        return {"tickets": engine.tools.escalations()}

    # The page itself. Last, because "/" would otherwise catch everything above.
    page = StaticFiles(directory=Path(__file__).parent / "static", html=True)
    app.mount("/", page)
    return app


def main():
    parser = argparse.ArgumentParser(description="Supply chain team web app")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="leave this alone outside Docker: there is no login",
    )
    parser.add_argument(
        "--memory-dir", type=Path, default=PROJECT_ROOT / "data" / "agent_memory"
    )
    args = parser.parse_args()
    logging.disable(logging.WARNING)

    import uvicorn
    from dotenv import load_dotenv
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.store.sqlite import SqliteStore
    from team import groq_llm, make_llms
    from team_tools import TeamTools

    from skill_library import SkillLibrary

    load_dotenv(PROJECT_ROOT / ".env")
    if not os.getenv("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is not set. Add it to .env.")

    print("Loading the data...")
    folder = args.memory_dir.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    small = os.getenv("GROQ_SPECIALIST_MODEL") or "openai/gpt-oss-20b"
    with (
        SqliteSaver.from_conn_string(str(folder / "web_chats.db")) as checkpointer,
        SqliteStore.from_conn_string(str(folder / "facts.db")) as store,
    ):
        store.setup()
        engine = Engine(
            make_llms([SkillLibrary().schema()]),
            TeamTools(folder / "escalations.jsonl"),
            groq_llm([], small),
            checkpointer,
            store,
        )
        url = f"http://127.0.0.1:{args.port}"
        print(f"Open {url}   (Ctrl+C here to stop)")

        class Server(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets)
                if self.started and not args.no_browser:
                    webbrowser.open(url)

        # By default, only this computer can connect.
        config = uvicorn.Config(
            build_app(engine), host=args.host, port=args.port, log_level="error"
        )
        Server(config).run()


if __name__ == "__main__":
    main()
