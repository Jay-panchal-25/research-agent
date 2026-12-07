import re
from functools import lru_cache
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


@lru_cache(maxsize=None)
def _load(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def render(name: str, **variables) -> str:
    """Load a Markdown prompt template and fill ``{{placeholders}}`` in one pass.

    Args:
        name: Template filename stem under ``app/utils/prompts/``.
        **variables: Placeholder names and values to substitute.

    Returns:
        Rendered prompt string.
    """
    return re.sub(r"\{\{(\w+)\}\}", lambda match: str(variables.get(match.group(1), match.group(0))), _load(name))
