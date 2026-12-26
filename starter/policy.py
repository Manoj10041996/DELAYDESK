"""Search the rules: Claims Handbook v5 first, then the regulation texts behind it.

A plain keyword search (BM25) over whole sections. No embeddings: the corpus is small, results are repeatable and it costs
nothing to run."""
from __future__ import annotations

import math
import os
import re
from collections import Counter
from functools import cache

from langchain.tools import tool

from starter.sources import DATA

# Only these files are ever opened. The superseded handbook v4.2 is left out on purpose.
DOCUMENTS = {
    "company/claims_handbook_v5.md": ("handbook", "Claims Handbook v5"),
    "regulation/eu261_regulation.md": ("regulation", "Regulation (EC) No 261/2004"),
    "regulation/cjeu_case_digest.md": ("regulation", "Court of Justice case digest"),
    "regulation/commission_guidelines_2024.md": ("regulation", "Commission Guidelines 2024 (summary, not law)"),
}
LIMITS = {"handbook": 3, "regulation": 2}
STOP_WORDS = frozenset("a an and are as at be been but by can did do does for from had has have how i if in into is it its may must my no not "
                       "of on or our should that the their then there these they this to was we were what when where which who why will with "
                       "would you your section article".split())


def read_document(path: str) -> str:
    with open(os.path.join(DATA, "docs", *path.split("/")), encoding="utf-8") as fh:
        return fh.read()


def words(text: str) -> list[str]:
    """Search terms: lower case, common words dropped, cut to six letters so "cancelled" also finds "cancellation"."""
    return [w[:6] for w in re.findall(r"[a-z0-9]+", text.casefold()) if w not in STOP_WORDS]


@cache
def sections() -> list[dict]:
    """Every headed section of the approved documents. The table before the first heading is skipped."""
    found = []
    for path, (kind, name) in DOCUMENTS.items():
        for part in re.split(r"^(?=#{2,3} )", read_document(path), flags=re.MULTILINE)[1:]:
            heading, _, body = part.partition("\n")
            body = re.sub(r"\n---\s*$", "", body.strip()).strip()
            if body and body != "---":
                title = heading.lstrip("# ").strip()
                found.append({"kind": kind, "document": name, "section": title, "text": body,
                              "terms": Counter(words(title) * 3 + words(body))})  # a match in the title counts three times
    return found


def named_sections(query: str, kind: str) -> list[dict]:
    """Sections the query names outright: "section 4.3" or "§7" of the handbook, "Article 7(2)", or a case such as C-452/13."""
    if kind == "handbook":
        numbers = re.findall(r"(?:\bsections?|§)\s*(\d+(?:\.\d+)?)", query, re.IGNORECASE)
        patterns = [rf"{re.escape(n)}[. ]" for n in numbers]  # "4" also matches 4.1 to 4.4
    else:
        patterns = [rf"Article {n}:" for n in re.findall(r"\b(?:Article|Art\.?)\s*(\d+)", query, re.IGNORECASE)]
        patterns += [rf".*\b{re.escape(c)}\b" for c in re.findall(r"\bC-\d+/\d+", query.upper())]
    return [s for p in patterns for s in sections() if s["kind"] == kind and re.match(p, s["section"])]


def ranked_sections(query: str, kind: str) -> list[dict]:
    """Sections sharing a term with the query, best first (BM25: rare terms count more, long sections don't win by length)."""
    pool = [s for s in sections() if s["kind"] == kind]
    average = sum(s["terms"].total() for s in pool) / len(pool)
    scores = []
    for position, s in enumerate(pool):
        score = 0.0
        for term in set(words(query)):
            if count := s["terms"][term]:
                containing = sum(term in other["terms"] for other in pool)
                rarity = math.log(1 + (len(pool) - containing + 0.5) / (containing + 0.5))
                score += rarity * count * 2.5 / (count + 1.5 * (0.25 + 0.75 * s["terms"].total() / average))
        if score:
            scores.append((-score, position))
    return [pool[position] for _, position in sorted(scores)]


@tool
def search_policy(query: str) -> dict:
    """Look up the rules: Claims Handbook v5 (in force), Regulation 261/2004, Court of Justice cases and Commission guidelines.

    Ask with a few key words ("late inbound aircraft", "meal cap"), a reason code, or a reference: "section 4.3" or "§7" of the
    handbook, "Article 7", "C-452/13". Whole sections come back, best match first. Decide by the handbook; the regulation
    results explain the law behind it. If they disagree, the law wins and an officer must decide.
    Returns {"found": false} when nothing matches: then say so, don't invent a rule."""
    results = {}
    for kind, limit in LIMITS.items():
        named = named_sections(query, kind)
        others = [s for s in ranked_sections(query, kind) if s not in named]
        chosen = named + others[:max(0, limit - len(named))]
        results[kind] = [{"document": s["document"], "section": s["section"], "text": s["text"]} for s in chosen]
    return {"found": any(results.values()), "query": query, **results}
