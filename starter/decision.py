"""The validated decision: worked out in code, saved with the claim's checkpoint, recorded once.

The model starts the submission; it doesn't write it. ValidatedDecision runs the rules when the model calls submit_decision and
replaces the call's arguments before the officer gate sees them. The gate, the console and the recorded file all show that decision."""
from __future__ import annotations

import json
import os
import threading
from typing import Any, NotRequired, Optional

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage

from corvia.schema import Decision, Outcome, Reason
from corvia.services import run_dir
from starter.case import Case, Unresolved, full_name, plain, same_person
from starter.finance import validate_payout_details
from starter.rules import care, compensation

VALIDATED_FIELDS = ("claim_id", "outcome", "reason", "passengers_compensated", "compensation_eur", "care_eur")


# ------------------------------------------------------------------ deciding
def _check_payout(case: Case) -> str | None:
    """Step 11, only for claims that pay. The problem with the bank details, or None."""
    payout = validate_payout_details.invoke({"claim_id": case.claim["claim_id"]})
    if payout["valid"] is None:
        case.ask("payout", f"{'; '.join(payout['problems'])}. How should this claim be paid?")
    if not payout["valid"]:
        return "; ".join(payout["problems"])
    holder = plain(payout.get("account_holder")).split()
    own = bool(holder) and any(same_person(holder[0], holder[-1], c.get("first_name"), plain(c.get("last_name")).split()[-1]) for c in case.claimants)
    agency = plain((case.agency or {}).get("name"))
    if not own and not (agency and " ".join(holder) == agency):
        question = (f"The account belongs to {payout.get('account_holder')!r}, not to {', '.join(map(full_name, case.claimants))}"
                    f"{' or ' + case.agency['name'] if case.agency else ''}. May it be paid?")
        if not case.ask("account_holder", question, yes_no=True):
            case.hold("account_holder", question)  # no rule says what follows when it may not
    return None


def _decide(case: Case, alcohol: tuple[str, ...]) -> tuple[Decision, bool]:
    result = compensation(case)
    care_eur = care(case, result["care_event"], alcohol)["care_eur"]
    outcome, reason, compensation_eur, passengers = (result[k] for k in ("outcome", "reason", "compensation_eur", "passengers_compensated"))
    if compensation_eur or care_eur:
        outcome = "PAY" if compensation_eur else "CARE_ONLY"
        if problem := _check_payout(case):
            case.note(f"Would be payable, but: {problem}")
            outcome, reason, compensation_eur, care_eur, passengers = "NEED_INFO", "INVALID_BANK_DETAILS", 0, 0.0, 0
    return Decision(claim_id=case.claim["claim_id"], outcome=outcome, reason=reason, passengers_compensated=passengers,
                    compensation_eur=compensation_eur, care_eur=care_eur, evidence=case.facts), result["extraordinary"]


def review_claim(claim_id: str, alcohol: tuple[str, ...] = (), answers: dict[str, bool | None] | None = None) -> dict:
    """Decide a claim from the records, and from what an officer answered to earlier questions.

    status "decided": decision is the proposal; extraordinary says whether section 6 refused or reduced any passenger's compensation.
    status "needs_officer": decision is null, question says what to ask, and if_unanswered is the decision the handbook or BACKLOG.md
    supports when the officer has nothing to add. status "held": the officer was asked, and no rule or fallback settles the claim."""
    answers = answers or {}
    case = Case(claim_id, answers)
    if case.error:
        return {"claim_id": claim_id, "status": "error", "error": case.error, "decision": None}
    base = {"claim_id": case.claim["claim_id"]}
    try:
        decision, extraordinary = _decide(case, alcohol)
        return {**base, "status": "decided", "decision": decision.model_dump(), "extraordinary": extraordinary}
    except Unresolved as doubt:
        asked = doubt.question in answers
        fallback = review_claim(claim_id, alcohol, {**answers, doubt.question: None})["decision"] if doubt.has_fallback and not asked else None
        return {**base, "status": "held" if asked else "needs_officer", "decision": None, "topic": doubt.topic, "question": doubt.question,
                "yes_no": doubt.yes_no, "if_unanswered": fallback, "facts": case.facts}


# ------------------------------------------------------------------ recording
_recording = threading.Lock()


def _path(claim_id: str) -> str:
    return os.path.join(run_dir(), "decided", f"{claim_id}.json")


def recorded_decision(claim_id: str) -> dict | None:
    if not os.path.exists(_path(claim_id)):
        return None
    with open(_path(claim_id), encoding="utf-8") as fh:
        return json.load(fh)


def record_decision(decision: Decision) -> bool:
    """Write the decision once. False when the claim already has one. The file appears complete or not at all."""
    path = _path(decision.claim_id)
    with _recording:
        if os.path.exists(path):
            return False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(f"{path}.tmp", "w", encoding="utf-8") as fh:
            json.dump(decision.model_dump(), fh, ensure_ascii=False, indent=2)
        os.replace(f"{path}.tmp", path)
        return True


# ------------------------------------------------------------------ submitting
class Submission(Decision):
    """What the model may send. Only claim_id matters: the other fields are filled in from the validated decision."""
    outcome: Optional[Outcome] = None
    reason: Optional[Reason] = None


@tool(args_schema=Submission)
def submit_decision(runtime: ToolRuntime, **decision) -> dict:
    """Record the final decision for this claim. Call it exactly once, after the rule checks, with only the claim_id.
    The outcome, reason and amounts are filled in from the rules; anything you write there is ignored. A Claims Officer may have to
    sign off first (Claims Handbook section 8). needs_officer true means the claim can't be decided yet: stop and don't try again."""
    review = runtime.state.get("validated") or {}
    claim_id = decision["claim_id"]
    if review.get("claim_id") != claim_id or review["status"] == "error":
        return {"recorded": False, "error": review.get("error") or f"{claim_id} has no validated decision"}
    if done := recorded_decision(claim_id):
        return {"recorded": False, "already_recorded": True, "claim_id": claim_id, "outcome": done["outcome"]}
    if review["status"] == "needs_officer":
        return {"recorded": False, "needs_officer": True, "claim_id": claim_id, "question": review["question"]}
    final = Decision(**decision)
    # Only an officer's edit may differ: ValidatedDecision has already replaced everything the model wrote.
    if final.officer_action != "edit" and any(getattr(final, f) != review["decision"][f] for f in VALIDATED_FIELDS):
        return {"recorded": False, "error": "This isn't the validated decision"}
    if not record_decision(final):
        return {"recorded": False, "already_recorded": True, "claim_id": claim_id}
    return {"recorded": True, "claim_id": claim_id, "outcome": final.outcome, "reason": final.reason,
            "compensation_eur": final.compensation_eur, "care_eur": final.care_eur}


class ClaimState(AgentState):
    claim_id: NotRequired[str]  # the claim this thread is about, set by the batch runner
    validated: NotRequired[dict]  # the latest review_claim() result


class ValidatedDecision(AgentMiddleware):
    """Work out the decision when the model submits. List it after the officer gate: after_model hooks run last to first."""
    state_schema = ClaimState

    def after_model(self, state: ClaimState, runtime: Any) -> dict | None:
        last = state["messages"][-1]
        submissions = [c for c in getattr(last, "tool_calls", []) if c["name"] == "submit_decision"]
        if not submissions:
            return None
        claim_id = state.get("claim_id") or str(submissions[0]["args"].get("claim_id"))
        named = [str(item) for m in state["messages"] if isinstance(m, AIMessage) for c in m.tool_calls
                 if c["name"] == "evaluate_care_eligibility" and c["args"].get("claim_id") == claim_id
                 for item in c["args"].get("alcohol_items") or []]
        review = review_claim(claim_id, tuple(dict.fromkeys(named)))
        call = {**submissions[0], "args": review["decision"] or {"claim_id": claim_id}}
        others = [c for c in last.tool_calls if c["name"] != "submit_decision"]
        return {"validated": review, "messages": [last.model_copy(update={"tool_calls": [*others, call]})]}
