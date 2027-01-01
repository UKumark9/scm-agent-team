"""
AGENT SKILLS: written procedures the agent loads only when it needs them.

A skill is a folder with a SKILL.md file: a name and description at the top, then
the instructions. The agent always sees the descriptions, which are short. It reads
the instructions only after choosing a skill. This is called progressive disclosure.

A tool gives the agent an ability. A skill teaches it how to do a job well.
"""

from pathlib import Path

from team_tools import choice, tool_schema  # Stage 3

SKILLS_DIR = Path(__file__).parent / "skills"


def read_skill(path):
    """Split SKILL.md into its header fields and its instructions."""
    start, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    fields = dict(line.split(": ", 1) for line in header.splitlines() if line)
    if start or not fields.get("description") or fields.get("name") != path.parent.name:
        raise ValueError(f"{path} needs a description, and a name matching its folder")
    return {"description": fields["description"], "instructions": body.strip()}


class SkillLibrary:
    def __init__(self, folder=SKILLS_DIR):
        paths = sorted(Path(folder).glob("*/SKILL.md"))
        self.skills = {path.parent.name: read_skill(path) for path in paths}

    def catalogue(self):
        """The cheap part, sent with every request."""
        lines = [f"- {name}: {s['description']}" for name, s in self.skills.items()]
        return (
            "Skills are written procedures. If the request matches one, call load_skill "
            "before anything else, then follow it exactly. Otherwise don't load any.\n"
            + "\n".join(lines)
        )

    def load_skill(self, name):
        """The expensive part, sent only when asked for."""
        if name not in self.skills:
            raise ValueError(f"No skill {name!r}. Choose from {list(self.skills)}")
        return self.skills[name]["instructions"]

    def schema(self):
        return tool_schema(
            "load_skill",
            "Read a skill's full instructions.",
            required=["name"],
            name=choice(*self.skills),
        )
