"""Search the rules in force: Claims Handbook v5 and the EU261 texts."""
from __future__ import annotations

import math
import os
import re
from collections import Counter
from functools import lru_cache

from langchain.tools import tool

from starter.sources import DATA

# An explicit list, so a new or superseded document (Handbook v4.2) is never searched by accident.
POLICY_FILES = {
    "claims_handbook_v5.md": os.path.join(DATA, "docs", "company", "claims_handbook_v5.md"),
    "eu261_regulation.md": os.path.join(DATA, "docs", "regulation", "eu261_regulation.md"),
    "cjeu_case_digest.md": os.path.join(DATA, "docs", "regulation", "cjeu_case_digest.md"),
    "commission_guidelines_2024.md": os.path.join(DATA, "docs", "regulation", "commission_guidelines_2024.md"),
}
HANDBOOK = "claims_handbook_v5.md"
_HEADING = re.compile(r"^#{2,3} +(.+)$", re.MULTILINE)
_SECTION_NUMBER = re.compile(r"(?:section|§)\s*(\d+(?:\.\d+)?)", re.IGNORECASE)


def _words(text: str) -> list[str]:
    """Lower-case words without a plural "s", so "meals" finds "meal"."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[^\W_]+", text.lower())]


@lru_cache(maxsize=1)
def _sections() -> list[dict]:
    sections = []
    for source, path in POLICY_FILES.items():
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        heads = list(_HEADING.finditer(text))
        for head, following in zip(heads, [*heads[1:], None]):
            body = text[head.end():following.start() if following else len(text)].strip()
            if body:
                sections.append({"source": source, "section": head[1].strip(), "text": body,
                                 "heading_words": set(_words(head[1])), "words": Counter(_words(body))})
    return sections


def _score(section: dict, query_words: set[str], number: str | None) -> float:
    if number and section["source"] == HANDBOOK and re.match(rf"{re.escape(number)}[. ]", section["section"] + " "):
        return math.inf
    total = len(_sections())
    score = 0.0
    for word in query_words:
        containing = sum(1 for s in _sections() if word in s["words"] or word in s["heading_words"])
        if containing:
            count = section["words"][word] + 3 * (word in section["heading_words"])
            score += math.log(1 + total / containing) * count / (count + 1.5)  # rare words count more; repeats count less
    return score


@tool
def search_policy(query: str) -> dict:
    """Search the rules: Claims Handbook v5 ("handbook") and the EU261 text, case law and Commission guidelines ("regulation").

    Use a few key words, such as "hotel cap", or a handbook section number, such as "section 4.3". The handbook decides;
    if the law contradicts it, ask an officer. found is false when nothing matches."""
    number = _SECTION_NUMBER.search(query)
    words = set(_words(query))
    scored = [(_score(s, words, number[1] if number else None), s) for s in _sections()]
    ranked = [s for score, s in sorted(scored, key=lambda pair: -pair[0]) if score > 0]
    hits = [{k: s[k] for k in ("source", "section", "text")} for s in ranked]
    handbook = [h for h in hits if h["source"] == HANDBOOK][:2]
    regulation = [h for h in hits if h["source"] != HANDBOOK][:2]
    return {"query": query, "found": bool(handbook or regulation), "handbook": handbook, "regulation": regulation}
