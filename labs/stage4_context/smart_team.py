"""
Stage 4: the Stage 3 team with skills and a managed context.

    python labs/stage4_context/smart_team.py
    python labs/stage4_context/smart_team.py --compact-at 400    # compacts early

Type /context to see what fills the LLM's context. Start reading at context.py.
"""

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "labs" / "stage3_multi_agent"))

from team import SUPERVISOR_TOOLS, groq_llm, main, supervisor_prompt  # noqa: E402

from context import Context, estimate_tokens  # noqa: E402
from skill_library import SkillLibrary  # noqa: E402


def context_report(state, context, skills, facts):
    """What the supervisor would be sent now, piece by piece."""
    messages = state.get("messages", [])
    summary = (state.get("summary") or {}).get("text", "")
    view = context.view(state) if messages else []
    parts = {
        "instructions": supervisor_prompt(),
        "tool menu": json.dumps([*SUPERVISOR_TOOLS, skills.schema()]),
        "skill descriptions": skills.catalogue(),
        "facts about you": facts,
        "summary of old chat": summary,
        "recent chat": view[1:] if summary else view,
    }
    sizes = {name: estimate_tokens(part) if part else 0 for name, part in parts.items()}
    lines = [f"  {name:<22}{size:>7,}" for name, size in sizes.items()]
    all_skills = estimate_tokens(
        "".join(s["instructions"] for s in skills.skills.values())
    )
    return "\n".join(
        [
            "Tokens sent to the supervisor on each call (estimates):",
            *lines,
            f"  {'TOTAL':<22}{sum(sizes.values()):>7,}",
            f"The whole chat is {estimate_tokens(messages) if messages else 0:,}; "
            f"it is compacted above {context.compact_at:,}.",
            f"Skill instructions not loaded until needed: {all_skills:,}",
        ]
    )


def extend(args, tools, memory):
    small = os.getenv("GROQ_SPECIALIST_MODEL") or "openai/gpt-oss-20b"
    context = Context(groq_llm([], small), args.compact_at)
    skills = SkillLibrary()
    tools.functions["load_skill"] = skills.load_skill
    commands = {
        "/context": lambda s: context_report(s, context, skills, memory.as_prompt()),
        "/skills": lambda s: skills.catalogue().split("\n", 1)[1],
        "/summary": lambda s: (s.get("summary") or {}).get("text", "No summary yet."),
    }
    return {"context": context, "skills": skills}, [skills.schema()], commands


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage 4: skills and managed context")
    parser.add_argument(
        "--compact-at",
        type=int,
        default=3000,
        help="chat size, in tokens, to compact at",
    )
    main(parser, "smart_team_chats.db", extend)
