"""The validated decision: worked out in code, saved with the claim's checkpoint, signed if section 8 asks for it, recorded once.

The model starts the submission; it doesn't write it. ValidatedDecision runs the rules when the model calls submit_decision and
replaces the call's arguments before the officer gate sees them. submit_decision then records only what is in the saved state, and
only when it is authorized: by an approval matrix without a trigger, or by an officer's answer to exactly this revision."""
from __future__ import annotations

import json
from typing import Annotated, Any, NotRequired, Optional

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from corvia.schema import Decision
from starter.approval import approval_matrix
from starter.case import Case, Unresolved, full_name, plain, same_person
from starter.finance import validate_payout_details
from starter.recorder import digest, hold, load_record, now, record_decision, recorded_decision, sync_decisions
from starter.rules import care, compensation
from starter.sources import load_claim


# ------------------------------------------------------------------ deciding
def payout_problem(case: Case) -> str | None:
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


def _decide(case: Case, alcohol: tuple[str, ...]) -> tuple[Decision, dict]:
    result = compensation(case)
    care_eur = care(case, result["care_event"], alcohol)["care_eur"]
    outcome, reason, compensation_eur, passengers = (result[k] for k in ("outcome", "reason", "compensation_eur", "passengers_compensated"))
    if compensation_eur or care_eur:
        outcome = "PAY" if compensation_eur else "CARE_ONLY"
        if problem := payout_problem(case):
            case.note(f"Would be payable, but: {problem}")
            outcome, reason, compensation_eur, care_eur, passengers = "NEED_INFO", "INVALID_BANK_DETAILS", 0, 0.0, 0
    return Decision(claim_id=case.claim["claim_id"], outcome=outcome, reason=reason, passengers_compensated=passengers,
                    compensation_eur=compensation_eur, care_eur=care_eur, evidence=case.facts), result


def review_claim(claim_id: str, alcohol: tuple[str, ...] = (), answers: dict[str, bool | str | None] | None = None) -> dict:
    """Decide a claim from the records, and from what an officer answered to earlier questions.

    status "decided": decision is the proposal; extraordinary says whether section 6 refused or reduced any passenger's compensation;
    passengers says what each one is owed (empty when a check before step 7 decided the whole claim).
    status "needs_officer": decision is null, question says what to ask, and if_unanswered is the decision the handbook or BACKLOG.md
    supports when the officer has nothing to add. status "held": the officer was asked, and no rule or fallback settles the claim."""
    answers = answers or {}
    case = Case(claim_id, answers)
    if case.error:
        return {"claim_id": claim_id, "status": "error", "error": case.error, "decision": None}
    base = {"claim_id": case.claim["claim_id"]}
    try:
        decision, result = _decide(case, alcohol)
        return {**base, "status": "decided", "decision": decision.model_dump(), "extraordinary": result["extraordinary"], "passengers": result["passengers"]}
    except Unresolved as doubt:
        asked = doubt.question in answers
        fallback = review_claim(claim_id, alcohol, {**answers, doubt.question: None})["decision"] if doubt.has_fallback and not asked else None
        return {**base, "status": "held" if asked else "needs_officer", "decision": None, "topic": doubt.topic, "question": doubt.question,
                "yes_no": doubt.yes_no, "options": doubt.options, "if_unanswered": fallback, "facts": case.facts}


# ------------------------------------------------------------------ proposals and their authorization
def _revision(validated: dict) -> str:
    """Names this exact proposal: the decision, the approval rules, what they were based on and how often it was rejected."""
    return digest({k: validated[k] for k in ("claim_id", "decision", "matrix", "inputs", "rejections")})


def validate(claim_id: str, inputs: dict, rejections: int = 0) -> dict:
    """review_claim() plus, for a decided claim, who must sign and the revision an officer's answer will belong to.

    inputs: what didn't come from the records: alcohol (drinks the model named), quotes and conflict (for the approval rules) and
    answers (what an officer said)."""
    review = review_claim(claim_id, tuple(inputs["alcohol"]), {q: a["value"] for q, a in inputs["answers"].items()})
    if review["status"] != "decided":
        return {**review, "inputs": inputs, "rejections": rejections}
    matrix = approval_matrix(load_claim(claim_id), review, inputs["quotes"], inputs["conflict"])
    validated = {**review, "inputs": inputs, "rejections": rejections, "matrix": matrix}
    return {**validated, "must_sign": matrix["pause"] or rejections > 0, "revision": _revision(validated)}


def _core(decision: dict) -> dict:
    return {k: v for k, v in decision.items() if k not in ("officer_reviewed", "officer_action")}


def _signoff_problem(validated: dict, signoff: dict | None, decision: dict) -> str | None:
    """Why this decision isn't authorized, or None. Every doubt counts as not authorized."""
    if validated["revision"] != _revision(validated):
        return "the record doesn't match its own revision"
    if signoff is None:
        if validated["matrix"]["evaluated"] is not True or validated["matrix"]["pause"] or validated["matrix"]["triggers"] or validated["rejections"]:
            return "a Claims Officer has to sign this decision, and nobody has"
        if decision["officer_reviewed"] or decision["officer_action"] or _core(decision) != _core(validated["decision"]):
            return "the decision differs from the validated one"
        return None
    if signoff["action"] not in ("approve", "edit") or signoff["revision"] != validated["revision"]:
        return "the officer's answer belongs to another proposal"
    if not decision["officer_reviewed"] or decision["officer_action"] != signoff["action"] or _core(decision) != _core(signoff["decision"]):
        return "the decision differs from what the officer signed"
    if signoff["action"] == "approve" and _core(decision) != _core(validated["decision"]):
        return "the decision differs from the validated one"
    return None


def authorization_problem(claim_id: str) -> str | None:
    """Why the recorded decision may not be acted on, or None when it may. Missing, damaged and outdated records may not."""
    try:
        record = load_record(claim_id)
        if record is None:
            return "there is no recorded decision"
        a = record["authorization"]
        validated = {"claim_id": claim_id, "decision": a["proposal"], **{k: a[k] for k in ("matrix", "inputs", "rejections", "revision")}}
        if problem := _signoff_problem(validated, a["officer"], record["decision"]):
            return problem
        if validate(claim_id, a["inputs"], a["rejections"]).get("revision") != a["revision"]:
            return "the records or the rules have changed since this decision was authorized"
        return None
    except Exception as e:  # anything unexpected means not authorized
        return f"the record can't be checked ({type(e).__name__}: {e})"


def is_authorized(claim_id: str) -> bool:
    """May this claim's recorded decision be carried out? Ask this before any payment or letter."""
    return authorization_problem(claim_id) is None


def _inputs(state: dict, claim_id: str, args: dict | None = None) -> dict:
    """What the model may add. Earlier quotes stay, so a revision can't talk its way out of a review."""
    args = args or {}
    before = (state.get("validated") or {}).get("inputs") or {"quotes": [], "conflict": None}
    named = [str(item) for m in state["messages"] if isinstance(m, AIMessage) for c in m.tool_calls
             if c["name"] == "evaluate_care_eligibility" and c["args"].get("claim_id") == claim_id
             for item in c["args"].get("alcohol_items") or []]
    quotes = [q for q in args.get("a4_quotes") or [] if isinstance(q, str)] if isinstance(args.get("a4_quotes"), list) else []
    conflict = args.get("law_conflict")
    conflict = {k: str(conflict.get(k) or "") for k in LawConflict.model_fields} if isinstance(conflict, dict) else None
    return {"alcohol": list(dict.fromkeys(named)), "quotes": list(dict.fromkeys([*before["quotes"], *quotes])),
            "conflict": before["conflict"] or conflict, "answers": dict(state.get("answers") or {})}


# ------------------------------------------------------------------ asking the officer
def yes_or_no(answer) -> bool | None:
    """True or False for a plain yes or no. Anything longer needs a person to interpret it, so it settles nothing."""
    word = answer.strip(" .!").casefold() if isinstance(answer, str) else None
    return {"yes": True, "y": True, "no": False, "n": False}.get(word)


def _saved_answer(review: dict, reply) -> dict:
    """The officer's words, and what they settle: a plain yes or no, or one of the options, if the question offers it. value None
    settles nothing."""
    said, value = reply.get("answer") if isinstance(reply, dict) else reply, None  # the bot's "approved" is about proposals, not about the question
    if review["yes_no"]:
        value = yes_or_no(said)
    elif review["options"] and isinstance(said, str) and said.strip().upper() in review["options"]:
        value = said.strip().upper()
    return {"answer": said if isinstance(said, str) else str(said), "value": value, "at": now()}


@tool
def ask_officer(claim_id: str, runtime: ToolRuntime) -> Any:
    """Ask the Claims Officer the question that a rule check left open (needs_officer true). The question is taken from the rules, so
    send only the claim_id. The claim pauses until the officer answers; the rule checks then use the answer. Afterwards call
    submit_decision. Nothing is asked when no question is open or it was asked before. held true means: stop, a person takes over."""
    state = runtime.state
    claim_id = state.get("claim_id") or claim_id
    inputs = _inputs(state, claim_id)
    review = validate(claim_id, inputs, state.get("rejections") or 0)
    if review["status"] == "needs_officer":
        # Nothing before this line has a side effect: after the pause this function starts again from the top.
        reply = interrupt({"type": "question", "claim_id": claim_id, "topic": review["topic"], "question": review["question"],
                           "yes_no": review["yes_no"], "options": review["options"], "facts": review["facts"]})
        answers = {review["question"]: _saved_answer(review, reply)}
        review = validate(claim_id, {**inputs, "answers": {**inputs["answers"], **answers}}, state.get("rejections") or 0)
        result = {"officer": answers, **_next_step(review)}
        return Command(update={"answers": answers, "validated": {**review, "recorded": False, "agent_note": None},
                               "messages": [ToolMessage(json.dumps(result, ensure_ascii=False), name="ask_officer", tool_call_id=runtime.tool_call_id)]})
    return {"question": None, **_next_step(review)}


def _next_step(review: dict) -> dict:
    if review["status"] == "decided":
        return {"next": "No question is open. Call submit_decision"}
    if review["status"] == "needs_officer":
        return {"next": "Another question is open. Call ask_officer again"}
    return {"held": True, "next": f"The claim is on hold for a person: {review.get('question') or review.get('error')}. Stop here"}


# ------------------------------------------------------------------ submitting
class LawConflict(BaseModel):
    handbook_quote: str = Field(description="The handbook's words, copied exactly from a search_policy result")
    law_quote: str = Field(description="The regulation's or judgment's words, copied exactly from a search_policy result")
    explanation: str = Field(description="One sentence: why both can't be right for this claim")


class Submission(BaseModel):
    """What the model may send. It has no say in the outcome, the reason or the amounts."""
    claim_id: str
    a4_quotes: list[str] = Field(default_factory=list, description="Only if the claimant mentions legal action, a lawyer, a court, a regulator or the "
                                                                   "media: their words, copied exactly. Asking for compensation under EU rules is not such a mention.")
    law_conflict: Optional[LawConflict] = Field(None, description="Only if the handbook contradicts the law on a point that decides this claim. Almost always empty.")
    note: Optional[str] = Field(None, description="After a rejection: what you checked again")


@tool(args_schema=Submission)
def submit_decision(claim_id: str, runtime: ToolRuntime, **_) -> dict:
    """Record the final decision for this claim. Call it after the rule checks, with the claim_id.
    The outcome, reason and amounts are filled in from the rules. A Claims Officer may have to sign off first (Claims Handbook
    section 8). If they reject it, you get one revision. needs_officer or held true means the claim can't be decided: stop."""
    state = runtime.state
    validated, signoff = state.get("validated") or {}, state.get("signoff")
    if validated.get("claim_id") != claim_id or validated["status"] == "error":
        return {"recorded": False, "error": validated.get("error") or f"{claim_id} has no validated decision"}
    if done := recorded_decision(claim_id):
        return {"recorded": False, "already_recorded": True, "claim_id": claim_id, "outcome": done["outcome"]}
    if state.get("held"):
        return {"recorded": False, "held": True, "claim_id": claim_id, "reason": state["held"]}
    if validated["status"] != "decided":
        return {"recorded": False, "needs_officer": True, "claim_id": claim_id, "question": validated["question"]}
    officer = {"officer_reviewed": True, "officer_action": signoff["action"]} if signoff else {}
    final = Decision(**{**(signoff or validated)["decision"], **officer}).model_dump()
    if problem := _signoff_problem(validated, signoff, final):
        return {"recorded": False, "error": f"Not recorded: {problem}"}
    if validate(claim_id, validated["inputs"], validated["rejections"]).get("revision") != validated["revision"]:
        return {"recorded": False, "error": "The records changed after this decision was proposed. Call submit_decision again"}
    recorded = record_decision({"claim_id": claim_id, "decision": final, "authorization": {
        "proposal": validated["decision"], "officer": signoff, **{k: validated[k] for k in ("matrix", "inputs", "rejections", "revision")}}})
    if not recorded:
        return {"recorded": False, "already_recorded": True, "claim_id": claim_id}
    return {"recorded": True, "claim_id": claim_id, **{k: final[k] for k in ("outcome", "reason", "compensation_eur", "care_eur", "officer_action")}}


class ClaimState(AgentState):
    claim_id: NotRequired[str]  # the claim this thread is about, set by the batch runner
    validated: NotRequired[dict]  # the latest validate() result
    signoff: NotRequired[Optional[dict]]  # the officer's approve or edit, and the revision it belongs to
    answers: NotRequired[Annotated[dict, lambda old, new: {**(old or {}), **(new or {})}]]  # what the officer said, by question
    rejections: NotRequired[int]
    held: NotRequired[Optional[str]]  # why a person must take over; the agent can't decide this claim any more


REMINDERS = 2  # for the whole claim: they are counted in its saved messages, so a rerun doesn't allow more
REMINDER = ("This claim is not decided yet: only submit_decision records a decision, and refusals and missing information need one too. "
            "Finish the steps that are left, then call submit_decision.")


def _reminders(values: dict) -> int:
    return sum(m.content == REMINDER for m in values.get("messages") or [])


class ValidatedDecision(AgentMiddleware):
    """Work out the decision when the model submits. List it after the officer gate: after_model hooks run last to first."""
    state_schema = ClaimState

    @hook_config(can_jump_to=["model"])
    def after_model(self, state: ClaimState, runtime: Any) -> dict | None:
        last = state["messages"][-1]
        calls = getattr(last, "tool_calls", [])
        if not calls:  # the model wants to stop. Without a decision it is only reminded: nothing is ever submitted for it
            claim_id = state.get("claim_id")
            if not claim_id or recorded_decision(claim_id) or hold_reason(state) or _reminders(state) >= REMINDERS:
                return None
            return {"messages": [HumanMessage(REMINDER)], "jump_to": "model"}
        submissions = [c for c in calls if c["name"] == "submit_decision"]
        questions = [c for c in calls if c["name"] == "ask_officer"]
        if not submissions:  # two questions at once would pause twice for the same thing
            kept = [c for c in calls if c not in questions[1:]]
            return {"messages": [last.model_copy(update={"tool_calls": kept})]} if len(questions) > 1 else None
        claim_id = state.get("claim_id") or str(submissions[0]["args"].get("claim_id"))
        validated = validate(claim_id, _inputs(state, claim_id, submissions[0]["args"]), state.get("rejections") or 0)
        note = submissions[0]["args"].get("note")
        validated |= {"recorded": recorded_decision(claim_id) is not None, "agent_note": note if isinstance(note, str) else None}
        call = {**submissions[0], "args": validated["decision"] or {"claim_id": claim_id}}
        if validated["status"] == "needs_officer" and not validated["recorded"]:
            call["name"] = "ask_officer"  # the open question comes first, even when the model forgets it
        others = [c for c in calls if c["name"] not in ("submit_decision", "ask_officer")]
        return {"validated": validated, "messages": [last.model_copy(update={"tool_calls": [*others, call]})]}


# ------------------------------------------------------------------ how a claim stands
def hold_reason(values: dict) -> str | None:
    """Why the agent can't decide this claim any more, from its saved state, or None."""
    if values.get("held"):
        return values["held"]
    validated = values.get("validated") or {}
    if validated.get("status") != "held":
        return None
    said = validated["inputs"]["answers"][validated["question"]]["answer"]
    return f"No rule settles this question: {validated['question']} The officer answered: {said}"


def conclude(agent, config: dict, claim_id: str) -> tuple[str, dict | str]:
    """Bring the run's files up to date with this claim's saved state. The batch runner and the console both finish with this.

    ("decided", decision), ("waiting", what the officer must do), ("held", why) or ("undecided", why)."""
    if decision := recorded_decision(claim_id):
        sync_decisions()
        return "decided", decision
    state = agent.get_state(config)
    if state.interrupts:
        request = state.interrupts[0].value
        if "action_requests" not in request:
            return "waiting", request["question"]
        return "waiting", f"sign-off ({', '.join(t['rule'] for t in state.values['validated']['matrix']['triggers']) or 'revision'})"
    if reason := hold_reason(state.values):
        hold(claim_id, reason)
        return "held", reason
    if _reminders(state.values) >= REMINDERS:
        reason = f"Unresolved: the agent never completed submit_decision, also after {REMINDERS} reminders"
        hold(claim_id, reason)
        return "held", reason
    validated = state.values.get("validated") or {}
    return "undecided", validated.get("question") or validated.get("error") or "the agent never completed submit_decision"
