"""Run DelayDesk over every claim in the inbox, with the scripted officer answering every pause.

    DELAYDESK_RUN=v1 python -m starter.run_batch            # all claims
    DELAYDESK_RUN=v1 python -m starter.run_batch CLM-26-10583   # one claim
    DELAYDESK_RUN=v1 python -m starter.run_batch --wait     # leave every pause for a person: python -m starter.officer_console

Writes runs/<run>/decisions.jsonl (scored by harness/score.py), pays and sends the letters. A claim that fails is reported and the batch
goes on. Re-running skips the claims that are complete and continues the others where they stopped: from their last checkpoint, or, once
decided, from the first payment or letter that is still missing. A crash in the middle loses nothing and pays nothing twice.
"""
from __future__ import annotations

import os
import sys

if __name__ == "__main__":  # before the imports below, because some of them read the settings
    from starter.config import load_config
    load_config()

from langgraph.types import Command

from harness.officer_bot import OfficerBot
from starter.actions import finish, is_complete
from starter.agent import RECURSION_LIMIT, build_agent
from starter.decision import hold_reason
from starter.isolation import block_eval
from starter.recorder import recorded_decision, sync_decisions
from starter.tools import INBOX


def decide(agent, bot: OfficerBot | None, claim_id: str) -> tuple[str, dict | str]:
    """Take one claim as far as it goes, and say how it stands (see finish). Without a bot, a pause stays for a person."""
    config = {"configurable": {"thread_id": claim_id}, "recursion_limit": RECURSION_LIMIT}
    if recorded_decision(claim_id):
        return finish(agent, config, claim_id)
    state = agent.get_state(config)
    if state.interrupts:  # an earlier run stopped while the claim was waiting for the officer
        interrupts = state.interrupts
    elif hold_reason(state.values):  # a person has to take over
        interrupts = ()
    else:
        task = {"messages": [{"role": "user", "content": f"Decide claim {claim_id}."}], "claim_id": claim_id}
        # None continues after a crash. Ask state.tasks, not state.next: next leaves out a step that finished just before the crash.
        interrupts = agent.invoke(None if state.tasks else task, config, version="v2").interrupts
    while interrupts and bot:  # the run is frozen until someone answers (Class 17, 41:12)
        if len(interrupts) == 1:
            resume = bot.review(claim_id, interrupts[0].value)
        else:  # several pauses at once: answer each one by its interrupt id
            resume = {it.id: bot.review(claim_id, it.value) for it in interrupts}
        interrupts = agent.invoke(Command(resume=resume), config, version="v2").interrupts
    return finish(agent, config, claim_id)


def main(args: list[str]):
    block_eval()  # before the inbox is listed
    agent = build_agent()
    bot = None if "--wait" in args else OfficerBot()
    ids = [a for a in args if a != "--wait"] or sorted(f[:-5] for f in os.listdir(INBOX) if f.endswith(".json"))
    done, count = {c for c in sync_decisions() if is_complete(c)}, {"decided": 0, "waiting": 0, "unfinished": 0}
    for cid in ids:
        if cid in done:
            count["decided"] += 1
            continue
        try:
            status, d = decide(agent, bot, cid)
        except Exception as e:  # one claim must never stop the others; its checkpoint is kept, so a rerun continues it
            status, d = "undecided", f"{type(e).__name__}: {e}"
        count[status] = count.get(status, 0) + 1
        if status == "decided":
            print(f"  {cid}: {d['outcome']:9} {d['reason']:28} EUR {d['compensation_eur'] + d['care_eur']:8.2f}  officer={d['officer_action'] or 'no'}")
        else:
            print(f"  {cid}: {status.upper()}  {d}")
    print(f"{count['decided'] + count['unfinished']} of {len(ids)} claims decided" + (f", {count['waiting']} waiting for an officer" if count["waiting"] else "")
          + (f", {count['unfinished']} not carried out yet" if count["unfinished"] else ""))


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # a Windows console can't print every letter
    main(sys.argv[1:])
