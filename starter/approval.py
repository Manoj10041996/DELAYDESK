"""The officer sign-off of Claims Handbook section 8: the A1 to A4 approval matrix.

Code evaluates the matrix from the claim and the validated decision. The model can add a reason to pause, by quoting the claimant or
the law word for word, but it can never remove one. If the matrix can't be evaluated, the claim goes to an officer."""
from __future__ import annotations

from starter.case import plain
from starter.mentions import a4_mentions
from starter.policy import sections
from starter.sources import load_attachment

A1_EUR = 600


def _is_quoted(quote, texts: list[str]) -> bool:
    words = plain(quote) if isinstance(quote, str) else ""
    return len(words) >= 5 and any(f" {words} " in f" {plain(text)} " for text in texts)


def _claimant_texts(claim: dict) -> list[str]:
    files = [load_attachment(str(name)) for name in claim.get("attachments") or []]
    return [claim.get("message") or "", claim.get("stated_issue") or "", *(f.get("text") or "" for f in files)]


def _cited_section(quote, kind: str) -> str | None:
    """Where the quote stands, word for word. The Commission's guidelines are a summary, not law, so they don't count."""
    if not isinstance(quote, str) or len(plain(quote).split()) < 5:
        return None
    return next((f"{s['document']}, {s['section']}" for s in sections()
                 if s["kind"] == kind and "not law" not in s["document"] and _is_quoted(quote, [s["text"]])), None)


def _law_conflict(conflict: dict) -> tuple[str | None, str | None]:
    """(what to show the officer, or None; why it was ignored, or None). Handbook section 1: the law wins and an officer decides."""
    handbook, law = _cited_section(conflict.get("handbook_quote"), "handbook"), _cited_section(conflict.get("law_quote"), "regulation")
    if not handbook or not law:
        missing = " and ".join(name for name, where in (("handbook", handbook), ("law", law)) if not where)
        return None, f"The agent reported a conflict between law and handbook, but its {missing} quote isn't in the approved documents"
    return (f"The agent sees a conflict: {handbook} says \"{conflict['handbook_quote']}\", but {law} says \"{conflict['law_quote']}\". "
            f"{conflict.get('explanation') or ''}").strip(), None


def approval_matrix(claim: dict, review: dict, quotes=(), conflict: dict | None = None) -> dict:
    """Who must sign off. pause true means an officer must.

    triggers: the rules that make it pause. flags: rules that apply but don't pause a NEED_INFO by themselves, because nothing is paid
    or refused yet (BACKLOG.md, assumptions 2 and 8). ignored: things the agent reported that couldn't be verified."""
    try:
        decision, triggers, flags, ignored = review["decision"], [], [], []
        need_info = decision["outcome"] == "NEED_INFO"

        def add(rule: str, detail: str, certain: bool = True, always: bool = False) -> None:
            (flags if need_info and not always else triggers).append({"rule": rule, "detail": detail, "certain": certain})

        total = round(decision["compensation_eur"] + decision["care_eur"], 2)
        if total >= A1_EUR:
            add("A1", f"The total payout is EUR {total:.2f}")
        if review["extraordinary"]:
            add("A2", "Compensation is refused or reduced because of extraordinary circumstances")
        if claim.get("agency"):
            add("A3", f"Submitted by an intermediary: {(claim['agency'] or {}).get('name') or 'unnamed'}", always=True)
        mentions = a4_mentions(claim)
        texts = _claimant_texts(claim) if quotes else []
        mentions += [{"text": q, "certain": False} for q in quotes or () if _is_quoted(q, texts)]
        if mentions:
            certain = [m["text"] for m in mentions if m["certain"]]
            words = ", ".join(dict.fromkeys(certain or [m["text"] for m in mentions]))
            add("A4", f"The claimant {'mentions' if certain else 'may be referring to'} legal action, a regulator or the media: {words}", bool(certain))
        if conflict:
            shown, problem = _law_conflict(conflict)
            if shown:
                add("LAW", shown, certain=False, always=True)
            else:
                ignored.append(problem)
        return {"evaluated": True, "pause": bool(triggers), "triggers": triggers, "flags": flags, "ignored": ignored}
    except Exception as e:  # never authorize a claim that couldn't be checked
        detail = f"The approval rules could not be evaluated ({type(e).__name__})"
        return {"evaluated": False, "pause": True, "triggers": [{"rule": "UNKNOWN", "detail": detail, "certain": False}], "flags": [], "ignored": []}
