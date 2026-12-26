"""Evidence about what happened to a flight: duty logs and external feeds. Tools report facts; they don't judge causes."""
from __future__ import annotations

import os
import re

from langchain.tools import tool

from starter import sources

OCC_LOGS = os.path.join(sources.DATA, "docs", "ops", "occ_logs")


@tool
def search_occ_log(date: str, text: str = "") -> dict:
    """Search the Operations Control Centre (OCC) duty log of one day (YYYY-MM-DD, UTC).

    text is one term to look for, such as "CVR 181" or "LOWW"; leave it empty for the whole day.
    status is FOUND, NO_MATCHING_ENTRY (the log exists but doesn't mention the term) or NO_LOG_FOR_DATE."""
    path = sources.file_in(OCC_LOGS, f"occ_log_{date}.md")
    if path is None:
        return {"date": date, "status": "NO_LOG_FOR_DATE", "entries": [], "handover_notes": []}
    with open(path, encoding="utf-8") as fh:
        log, _, handover = fh.read().partition("## Handover notes")
    term = re.escape(sources.flight_number(text)) if text.strip() else ""
    wanted = re.compile(term + r"(?!\d)" if term else "", re.IGNORECASE)  # "CVR 18" must not find "CVR 181"

    def matching(part: str) -> list[str]:
        lines = [line[2:].replace("**", "") for line in part.splitlines() if line.startswith("- ")]
        return [line for line in lines if wanted.search(line)]

    entries, notes = matching(log), matching(handover)
    return {"date": date, "status": "FOUND" if entries or notes else "NO_MATCHING_ENTRY", "entries": entries, "handover_notes": notes}
