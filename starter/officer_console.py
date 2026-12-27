"""You are the Claims Officer. Review paused claims in the terminal: approve, edit or reject, or answer the agent's question.

    python -m starter.officer_console                 # list claims waiting for an officer
    python -m starter.officer_console CLM-26-10583    # review one

Because the checkpointer is SQLite, this works in a NEW process, hours after the agent paused
(Class 17 at 06:21 and 24:43: the restart and the two redeploys).
"""
from __future__ import annotations

import sys

from langgraph.types import Command

from starter.agent import RECURSION_LIMIT, build_agent
from starter.approval import EDITABLE, check_edit, cited_section
from starter.decision import conclude
from starter.recorder import holds, log_officer
from starter.sources import load_claim


def _config(claim_id: str) -> dict:
    return {"configurable": {"thread_id": claim_id}, "recursion_limit": RECURSION_LIMIT}


def pending(agent) -> list[str]:
    seen = []
    for cp in agent.checkpointer.list(None):
        tid = cp.config["configurable"]["thread_id"]
        if tid not in seen:
            seen.append(tid)
    return sorted(t for t in seen if agent.get_state(_config(t)).interrupts)


def _choose(prompt: str, choices: str) -> str:
    """One of the letters. An empty or unknown answer is asked again: silence is never an approval."""
    while (answer := input(prompt).strip().lower()[:1]) not in tuple(choices):
        print(f"Please type one of: {', '.join(choices)}")
    return answer


def _edited(request: dict) -> dict:
    args = dict(request["args"])
    passengers = len(load_claim(args["claim_id"]).get("passengers") or [])
    while True:
        changed = dict(args)
        for field in EDITABLE:
            if typed := input(f"  {field} [{args[field]}]: ").strip():
                changed[field] = typed
        _, problem = check_edit(changed, args, passengers)
        if not problem:
            return {**changed, "officer_note": input("  why? ").strip()}
        print(f"  Not accepted: {problem}. Please start again.")


def _sign_off(claim_id: str, requests: list[dict]) -> dict:
    decisions = []
    for request in requests:
        print(request["description"])
        print("Proposed: " + ", ".join(f"{k} {request['args'][k]}" for k in EDITABLE))
        choice = _choose("\n[a]pprove, [e]dit, [r]eject? ", "aer")
        if choice == "a":
            decisions.append({"type": "approve"})
        elif choice == "e":
            decisions.append({"type": "edit", "edited_action": {"name": request["name"], "args": _edited(request)}})
        else:
            decisions.append({"type": "reject", "message": input("  why? ").strip() or "no reason given"})
        log_officer(claim_id, decisions[-1]["type"])
    return {"decisions": decisions}


def _answer(claim_id: str, question: dict) -> dict:
    print(question["question"] + (" (yes or no)" if question.get("yes_no") else ""))
    options, rule = question.get("options") or {}, ""
    for name, meaning in options.items():
        print(f"  {name}: {meaning}")
    answer = input("Your answer: ").strip()
    while options and answer.upper() not in options:
        if _choose("That is none of the answers a rule covers, so the claim goes on hold. Go on? [y]es, [n]o: ", "yn") == "y":
            break
        answer = input("Your answer: ").strip()
    while question.get("needs_rule") and answer.upper() in options:
        rule = input("Copy the words of the rule from the handbook or the regulation (empty puts the claim on hold): ").strip()
        if not rule or cited_section(rule):
            break
        print("Those words aren't in the approved documents.")
    log_officer(claim_id, "answer")
    return {"type": "answer", "approved": True, "answer": answer, "rule": rule}


def review(agent, claim_id: str) -> tuple[str, dict | str]:
    """Take the claim through every pause it still has, then say how it stands."""
    config = _config(claim_id)
    interrupts = agent.get_state(config).interrupts
    if not interrupts:
        print("Nothing is waiting for an officer on this claim.")
    while interrupts:
        resume = {it.id: _sign_off(claim_id, it.value["action_requests"]) if "action_requests" in it.value else _answer(claim_id, it.value) for it in interrupts}
        interrupts = agent.invoke(Command(resume=resume), config, version="v2").interrupts
    status, detail = conclude(agent, config, claim_id)
    if status == "decided":
        detail = f"{detail['outcome']} {detail['reason']} EUR {detail['compensation_eur'] + detail['care_eur']:.2f}, officer: {detail['officer_action'] or 'not needed'}"
    print(f"{claim_id}: {status.upper()}  {detail}")
    return status, detail


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    a = build_agent()
    if len(sys.argv) > 1:
        review(a, sys.argv[1])
    else:
        waiting = [f"\n  {c}: {conclude(a, _config(c), c)[1]}" for c in pending(a)]
        print("Waiting for an officer:", *(waiting or ["none"]))
        for claim, why in holds().items():
            print(f"On hold: {claim}: {why}")
