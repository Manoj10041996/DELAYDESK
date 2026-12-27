"""The officer sign-off of Claims Handbook section 8: the A1 to A4 approval matrix and the pause that waits for the officer.

Code evaluates the matrix from the claim and the validated decision. The model can add a reason to pause, by quoting the claimant or
the law word for word, but it can never remove one. If the matrix can't be evaluated, the claim goes to an officer."""
from __future__ import annotations

import math

from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain.agents.middleware.human_in_the_loop import _EDITED_TOOL_CALLS_KEY  # where the installed version keeps an officer's edit
from langchain_core.messages import ToolMessage

from corvia.schema import Decision
from starter.case import plain
from starter.mentions import a4_mentions
from starter.policy import sections
from starter.recorder import now
from starter.sources import load_attachment, load_claim

A1_EUR = 600


def _is_quoted(quote, texts: list[str]) -> bool:
    words = plain(quote) if isinstance(quote, str) else ""
    return len(words) >= 5 and any(f" {words} " in f" {plain(text)} " for text in texts)


def _claimant_texts(claim: dict) -> list[str]:
    files = [load_attachment(str(name)) for name in claim.get("attachments") or []]
    return [claim.get("message") or "", claim.get("stated_issue") or "", *(f.get("text") or "" for f in files)]


def cited_section(quote, kind: str | None = None) -> str | None:
    """Where the quote stands, word for word. The Commission's guidelines are a summary, not law, so they don't count."""
    if not isinstance(quote, str) or len(plain(quote).split()) < 5:
        return None
    return next((f"{s['document']}, {s['section']}" for s in sections()
                 if kind in (None, s["kind"]) and "not law" not in s["document"] and _is_quoted(quote, [s["text"]])), None)


def _law_conflict(conflict: dict) -> tuple[str | None, str | None]:
    """(what to show the officer, or None; why it was ignored, or None). Handbook section 1: the law wins and an officer decides."""
    handbook, law = cited_section(conflict.get("handbook_quote"), "handbook"), cited_section(conflict.get("law_quote"), "regulation")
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


# ------------------------------------------------------------------ the officer's answer
NEED_INFO_REASONS = {"MISSING_POA", "BOOKING_NOT_FOUND", "INVALID_BANK_DETAILS"}  # section 2
EDITABLE = ("outcome", "reason", "passengers_compensated", "compensation_eur", "care_eur")


def _pays(reason: str) -> bool:
    return reason.startswith(("ELIGIBLE_", "REDUCED_", "NOT_EXTRAORDINARY_"))


def check_edit(args: dict, proposal: dict, passengers: int) -> tuple[dict | None, str | None]:
    """(the officer's decision, None), or (None, what doesn't fit together). Section 8: the officer may change the amount or reason."""
    if args.get("claim_id") != proposal["claim_id"]:
        return None, "The claim can't be changed"
    try:
        edited = Decision(**{**proposal, **{k: args[k] for k in EDITABLE if k in args}}).model_dump()
    except ValueError as e:
        return None, "; ".join(f"{'.'.join(map(str, p['loc']))}: {p['msg']}" for p in e.errors())
    outcome, reason, compensation, care = (edited[k] for k in ("outcome", "reason", "compensation_eur", "care_eur"))
    if not all(math.isfinite(a) and round(a, 2) == a for a in (compensation, care)):
        return None, "Amounts must be in euros and cents"
    if compensation < 0 or care < 0:
        return None, "Amounts can't be negative"
    if (outcome == "PAY") != (compensation > 0):
        return None, "PAY needs compensation above 0, and any other outcome needs compensation 0"
    if (outcome == "CARE_ONLY" and not care) or (outcome in ("DENY", "NEED_INFO") and care):
        return None, "CARE_ONLY needs a care amount, and DENY and NEED_INFO pay nothing"
    if (outcome == "PAY") != _pays(reason) or (outcome == "NEED_INFO") != (reason in NEED_INFO_REASONS):
        return None, f"The reason {reason} doesn't belong to the outcome {outcome} (section 10)"
    if not compensation:
        edited["passengers_compensated"] = 0
    elif not 1 <= edited["passengers_compensated"] <= passengers:
        return None, f"The number of compensated passengers must be between 1 and {passengers}"
    return edited, None


def needs_signoff(request) -> bool:
    """True pauses for a Claims Officer before submit_decision runs. Reads only saved state, so the answer is the same after a restart."""
    validated = request.state.get("validated") or {}
    return validated.get("status") == "decided" and not validated.get("recorded") and not request.state.get("held") and validated.get("must_sign", True)


def _describe(tool_call, state, runtime) -> str:
    """What the officer reads."""
    v = state["validated"]
    lines = [f"Claim {v['claim_id']} needs a Claims Officer (Claims Handbook section 8)."]
    if problem := state.get("edit_problem"):
        lines.append(f"Your last edit was not accepted: {problem}. Please answer again.")
    if v.get("rejections"):
        lines.append("You rejected the first proposal. This is the only revision: rejecting it again puts the claim on hold.")
    lines += [f"{t['rule']}{'' if t['certain'] else ' (uncertain)'}: {t['detail']}" for t in v["matrix"]["triggers"] + v["matrix"]["flags"]]
    if note := v.get("agent_note"):
        lines.append(f"The agent's note: {note}")
    lines += [f"Fact: {fact}" for fact in v["decision"]["evidence"]]
    return "\n".join(lines)


class OfficerGate(HumanInTheLoopMiddleware):
    """Pause submit_decision when section 8 asks for it, and save the officer's answer in the same step that receives it.

    LangChain's middleware leaves no mark on an approved call, so without this a crash would lose the approval. The saved answer names
    the revision it belongs to: it can't authorize any other proposal."""

    def __init__(self):
        super().__init__(interrupt_on={"submit_decision": {"allowed_decisions": ["approve", "edit", "reject"], "when": lambda r: needs_signoff(r),
                                                           "description": _describe}})

    def after_model(self, state, runtime) -> dict | None:
        call = next((c for c in getattr(state["messages"][-1], "tool_calls", []) if c["name"] == "submit_decision"), None)
        problem = None
        while True:  # an edit that contradicts itself is asked again, in a new pause
            result = super().after_model({**state, "edit_problem": problem}, runtime)
            if call is None:
                return result
            if not result or "messages" not in result:
                return {**(result or {}), "signoff": None}  # no pause, so nobody signed
            validated = state["validated"]
            proposal, signoff = validated["decision"], {"revision": validated["revision"], "note": None, "at": now()}
            if edit := result[_EDITED_TOOL_CALLS_KEY].get(call["id"]):
                edited, problem = check_edit(edit["args"], proposal, len(load_claim(validated["claim_id"]).get("passengers") or []))
                if problem:
                    continue
                note = edit["args"].get("officer_note")
                return {**result, "signoff": {**signoff, "action": "edit", "decision": edited, "note": str(note) if note else None}}
            refusal = next((m for m in result["messages"] if isinstance(m, ToolMessage) and m.tool_call_id == call["id"]), None)
            if refusal is None:
                return {**result, "signoff": {**signoff, "action": "approve", "decision": proposal}}
            return {**result, **self._reject(refusal, state)}

    @staticmethod
    def _reject(refusal: ToolMessage, state) -> dict:
        reason, rejections = refusal.content.partition("with reason: ")[2] or "no reason given", (state.get("rejections") or 0) + 1
        update = {"signoff": None, "rejections": rejections}
        if rejections > 1:
            refusal.content = f"The officer rejected the revision too: {reason}. The claim is on hold for a person. Stop here."
            return {**update, "held": f"The officer rejected the decision twice. Last reason: {reason}"}
        refusal.content = (f"The officer rejected this decision: {reason}. You have one revision. Check again for evidence you overlooked or a mistake "
                           "in your reasoning, then call submit_decision once more and say in note what you checked. The officer will review it again.")
        return update
