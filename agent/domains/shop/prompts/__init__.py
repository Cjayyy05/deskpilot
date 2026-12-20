"""The shop agent's instructions, rendered for one "today".

The text is in `instructions.md`. Its first line carries the prompt version, so the text and
the version change together: bump `prompt_version` there whenever the wording changes. Every
`TicketResult` records the version it was produced with.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from agent.domains.shop.catalog import SHOP_NAME
from agent.domains.shop.content import KnowledgeBaseEntry, load_knowledge_base

PROMPTS_DIR = Path(__file__).resolve().parent
INSTRUCTIONS_PATH = PROMPTS_DIR / "instructions.md"

_VERSION_LINE = re.compile(r"^<!--\s*prompt_version:\s*([0-9A-Za-z.\-]+)\s*-->\s*$")

# The draft a human sees when the pipeline itself had to stop (step limit, tool failure,
# unusable model output), so there is no draft from the model.
FALLBACK_DRAFT = (
    "Thank you for contacting Larkspoke Goods. A member of our support team will look into "
    "your message and reply within 1 business day."
)


def _read_template() -> tuple[str, str]:
    raw = INSTRUCTIONS_PATH.read_text(encoding="utf-8")
    first, _, rest = raw.partition("\n")
    match = _VERSION_LINE.match(first)
    if not match:
        raise ValueError(f"{INSTRUCTIONS_PATH} must start with <!-- prompt_version: ... -->")
    return match.group(1), rest


PROMPT_VERSION, _TEMPLATE = _read_template()


def format_long_date(day: date) -> str:
    """'Thursday 5 November 2026'."""
    return f"{day:%A} {day.day} {day:%B %Y}"


def render_knowledge_base(entries: list[KnowledgeBaseEntry]) -> str:
    return "\n\n".join(f"## {e.title} [{e.entry_id}]\n\n{e.body}" for e in entries)


def build_instructions(today: date, entries: list[KnowledgeBaseEntry] | None = None) -> str:
    """The instructions with the shop name, today's date and the whole knowledge base."""
    kb = entries if entries is not None else load_knowledge_base()
    text = (
        _TEMPLATE.replace("{{shop_name}}", SHOP_NAME)
        .replace("{{today_long}}", format_long_date(today))
        .replace("{{today_iso}}", today.isoformat())
    )
    leftover = [p for p in re.findall(r"\{\{[a-z_]+\}\}", text) if p != "{{knowledge_base}}"]
    if leftover:
        raise ValueError(f"unfilled placeholders in instructions: {leftover}")
    # The knowledge base goes in last, so its own text is never treated as a placeholder.
    return text.replace("{{knowledge_base}}", render_knowledge_base(kb)).strip() + "\n"
