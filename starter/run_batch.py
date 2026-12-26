"""Run DelayDesk over every claim in the inbox, with the scripted officer answering every pause.

    DELAYDESK_RUN=v1 python -m starter.run_batch            # all claims
    DELAYDESK_RUN=v1 python -m starter.run_batch CLM-26-10583   # one claim

Writes runs/<run>/decisions.jsonl (scored by harness/score.py). A claim that fails is reported and the batch goes on. Re-running
skips claims already decided and continues the others from their last checkpoint, so a crash in the middle loses nothing.
"""
from __future__ import annotations

import json
import os
import sys

from langgraph.types import Command

from corvia.services import run_dir
from harness.officer_bot import OfficerBot
from starter.agent import RECURSION_LIMIT, build_agent
from starter.decision import recorded_decision
from starter.isolation import block_eval
from starter.tools import INBOX


def decide(agent, bot: OfficerBot, claim_id: str) -> tuple[dict | None, str | None]:
    """(decision, None), or (None, why there isn't one)."""
    if recorded := recorded_decision(claim_id):  # an earlier run stopped before writing it to decisions.jsonl
        return recorded, None
    config = {"configurable": {"thread_id": claim_id}, "recursion_limit": RECURSION_LIMIT}
    state = agent.get_state(config)
    if state.interrupts:  # an earlier run stopped while the claim was waiting for the officer
        interrupts = state.interrupts
    else:
        task = {"messages": [{"role": "user", "content": f"Decide claim {claim_id}."}], "claim_id": claim_id}
        # None continues after a crash. Ask state.tasks, not state.next: next leaves out a step that finished just before the crash.
        interrupts = agent.invoke(None if state.tasks else task, config, version="v2").interrupts
    action = None
    while interrupts:  # the run is frozen until someone answers (Class 17, 41:12)
        if len(interrupts) == 1:
            resume = bot.review(claim_id, interrupts[0].value)
        else:  # several pauses at once: answer each one by its interrupt id
            resume = {it.id: bot.review(claim_id, it.value) for it in interrupts}
        if any(isinstance(it.value, dict) and "action_requests" in it.value for it in interrupts):
            action = "approve"
        interrupts = agent.invoke(Command(resume=resume), config, version="v2").interrupts
    d = recorded_decision(claim_id)
    if d is None:
        review = agent.get_state(config).values.get("validated") or {}
        return None, review.get("question") or review.get("error") or "the agent never completed submit_decision"
    if action:
        d["officer_reviewed"], d["officer_action"] = True, d.get("officer_action") or action
    return d, None


def load_decisions(path: str) -> set[str]:
    """The claims already in decisions.jsonl. A crash can cut the last line short: that line is removed, and its claim runs again."""
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines, done = text.splitlines(), set()
    for n, line in enumerate(lines, 1):
        try:
            done.add(json.loads(line)["claim_id"])
        except ValueError:
            if n != len(lines):
                raise ValueError(f"{path}, line {n} is damaged. Repair it before running again.") from None
            lines.pop()
    if lines != text.splitlines() or (text and not text.endswith("\n")):
        with open(f"{path}.tmp", "w", encoding="utf-8") as fh:
            fh.writelines(line + "\n" for line in lines)
        os.replace(f"{path}.tmp", path)
    return done


def main(ids: list[str]):
    block_eval()  # before the inbox is listed
    agent = build_agent()
    bot = OfficerBot()
    out = os.path.join(run_dir(), "decisions.jsonl")
    done = load_decisions(out)
    ids = ids or sorted(f[:-5] for f in os.listdir(INBOX) if f.endswith(".json"))
    undecided = 0
    for cid in ids:
        if cid in done:
            continue
        try:
            d, problem = decide(agent, bot, cid)
        except Exception as e:  # one claim must never stop the others; its checkpoint is kept, so a rerun continues it
            d, problem = None, f"{type(e).__name__}: {e}"
        if d is None:
            undecided += 1
            print(f"  {cid}: UNDECIDED  {problem}")
            continue
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(d, ensure_ascii=False) + "\n")
        done.add(cid)
        print(f"  {cid}: {d['outcome']:9} {d['reason']:28} EUR {d['compensation_eur'] + d['care_eur']:8.2f}  officer={d['officer_reviewed']}")
    print(f"{len(ids) - undecided} of {len(ids)} claims decided")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # a Windows console can't print every letter
    main(sys.argv[1:])
