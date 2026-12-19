"""Load the shop's text content: the policy and the knowledge base.

This only reads files. It has no model or agent logic, so the agent core (Phase 2) can be
given the results as plain data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

SHOP_DIR = Path(__file__).resolve().parent
POLICY_PATH = SHOP_DIR / "policy.md"
KNOWLEDGE_BASE_DIR = SHOP_DIR / "knowledge_base"
DATA_DIR = SHOP_DIR / "data"
DEFAULT_DB_PATH = DATA_DIR / "shop.sqlite"

_ID_COMMENT = re.compile(r"^<!--\s*id:\s*([A-Za-z0-9_-]+)\s*-->$")


@dataclass(frozen=True)
class KnowledgeBaseEntry:
    entry_id: str
    title: str
    body: str
    source: str  # file name inside knowledge_base/


def load_policy() -> str:
    """The full policy as markdown text."""
    return POLICY_PATH.read_text(encoding="utf-8")


def parse_entries(markdown: str, source: str) -> list[KnowledgeBaseEntry]:
    """Split a knowledge base file into entries.

    An entry is a ``## `` heading, followed on the next line by ``<!-- id: ... -->``,
    followed by the body text up to the next ``## `` heading.
    """
    entries: list[KnowledgeBaseEntry] = []
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.startswith("## "):
            i += 1
            continue
        title = line[3:].strip()
        id_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
        match = _ID_COMMENT.match(id_line)
        if not match:
            raise ValueError(f"{source}: heading {title!r} has no id comment on the next line")
        body_lines: list[str] = []
        i += 2
        while i < len(lines) and not lines[i].startswith("## "):
            body_lines.append(lines[i])
            i += 1
        entries.append(
            KnowledgeBaseEntry(
                entry_id=match.group(1),
                title=title,
                body="\n".join(body_lines).strip(),
                source=source,
            )
        )
    return entries


def load_knowledge_base(directory: Path = KNOWLEDGE_BASE_DIR) -> list[KnowledgeBaseEntry]:
    """Every entry in every markdown file of the knowledge base, in file-name order."""
    entries: list[KnowledgeBaseEntry] = []
    for path in sorted(directory.glob("*.md")):
        entries.extend(parse_entries(path.read_text(encoding="utf-8"), path.name))
    ids = [e.entry_id for e in entries]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"duplicate knowledge base ids: {duplicates}")
    return entries
