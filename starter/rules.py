"""The decision rules of Claims Handbook v5, in code. The model can call them, but it can't change what they return.

Each tool takes a claim id and reads every fact itself, so a wrong number from the model has nowhere to go."""
from __future__ import annotations

import re

from langchain.tools import tool

from starter.case import Case, Unresolved, full_name, plain, same_person
from starter.sources import load_attachment


def _answer(claim_id: str, rule) -> dict:
    """Run one rule for the model: its result, a question for the officer, or an error."""
    case = Case(claim_id)
    if case.error:
        return {"error": case.error}
    try:
        return {"claim_id": case.claim["claim_id"], **rule(case), "facts": case.facts}
    except Unresolved as doubt:
        return {"claim_id": case.claim["claim_id"], "needs_officer": True, "question": doubt.question, "facts": case.facts}


# ------------------------------------------------------------------ steps 2 and 3: who is claiming
def power_of_attorney_problem(case: Case) -> str | None:
    """Step 2. What is missing, or None when the power of attorney covers this claim."""
    if not case.agency:
        return None
    agency, problems, unclear = case.agency.get("name") or "", [], []
    for name in case.claim.get("attachments") or []:
        document = load_attachment(name)
        if document.get("found") and not document["readable"]:
            unclear.append(f"{name}: {document['error']}")
            continue
        text = document.get("text", "")
        if not re.search(r"power of attorney|vollmacht", text, re.IGNORECASE):
            continue
        words = f" {plain(text)} "
        missing = [full_name(p) for p in case.claimants if f" {plain(full_name(p))} " not in words]
        if not plain(agency) or f" {plain(agency)} " not in words:
            missing.append(f"the intermediary {agency}")
        if f" {plain(case.claim.get('booking_reference'))} " not in words:
            missing.append("the booking reference")
        if missing:
            problems.append(f"{name} doesn't name {', '.join(missing)}")
        elif not re.search(r"^\W*(?:signed|signature|unterschrieben|unterschrift)\b", text, re.IGNORECASE | re.MULTILINE):
            unclear.append(f"{name}: no signature found")
        else:
            case.note(f"{name} authorises {agency}")
            return None
    if unclear:
        case.ask("power_of_attorney", f"Is there a valid power of attorney for {agency}? It can't be confirmed from {'; '.join(unclear)}")
    return "; ".join(problems) or f"{agency} sent no power of attorney"


def match_claimants(case: Case) -> tuple[list[dict], str | None]:
    """Step 3. The booked passenger behind each claimant, or the problem. One stranger stops the claim (BACKLOG.md, assumption 6)."""
    if not case.booking["found"]:
        return [], f"Booking {case.claim.get('booking_reference')!r} doesn't exist"
    if not case.claimants:
        return [], "The claim names no passenger"
    free, matched = list(case.booking["passengers"]), []
    exact_first = sorted(case.claimants, key=lambda c: plain(full_name(c)) not in [plain(full_name(p)) for p in free])
    for claimant in exact_first:
        found = [p for p in free if plain(full_name(p)) == plain(full_name(claimant))][:1] or [
            p for p in free if same_person(claimant.get("first_name"), claimant.get("last_name"), p["first_name"], p["last_name"])]
        if not found:
            return [], f"{full_name(claimant)} isn't on booking {case.booking['booking']['pnr']}"
        if len(found) > 1:
            case.ask("which_passenger", f"Which passenger is {full_name(claimant)}: {' or '.join(full_name(p) for p in found)}?")
        free.remove(found[0])
        matched.append(found[0])
    return matched, None


def authorization(case: Case) -> dict:
    if problem := power_of_attorney_problem(case):
        return {"authorized": False, "outcome": "NEED_INFO", "reason": "MISSING_POA", "why": problem}
    passengers, problem = match_claimants(case)
    if problem:
        return {"authorized": False, "outcome": "NEED_INFO", "reason": "BOOKING_NOT_FOUND", "why": problem}
    return {"authorized": True, "outcome": None, "reason": None, "why": None, "pax_no": sorted(p["pax_no"] for p in passengers)}


@tool
def validate_claimant_authorization(claim_id: str) -> dict:
    """Rule check: may this person or company claim (Claims Handbook section 2, steps 2 and 3)?

    Checks an intermediary's power of attorney, then matches every claimant to a passenger on the booking.
    authorized false gives the outcome and reason to use. needs_officer true means the records don't settle it."""
    return _answer(claim_id, authorization)
