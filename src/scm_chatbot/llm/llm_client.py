"""Which LLM to use."""

import os

DEFAULT_MODEL = "openai/gpt-oss-120b"


def get_model_name() -> str:
    """Groq model ID, overridable with GROQ_MODEL (providers retire models)."""
    return os.getenv("GROQ_MODEL") or DEFAULT_MODEL
