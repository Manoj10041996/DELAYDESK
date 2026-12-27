"""A crash around the officer's answer never loses an approval and never invents one. Each crash is a real process kill.

This is the mandatory Epic 4 regression test (BACKLOG.md): in Epic 3, a crash after the approval kept the decision but lost the officer."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIG = "CLM-26-10688"  # EUR 1,000: A1 needs an officer
BATCH = """
import os, sys
sys.path.insert(0, "tests")
from scripted import Scripted, call
from corvia import services
services.ROOT, claim, crash, submits = sys.argv[1:]
from starter import agent, decision, recorder, run_batch
real_agent, real_record, real_review = agent.build_agent, decision.record_decision, run_batch.OfficerBot.review
# The model claims the approval for itself, which must never count.
submission = [call("submit_decision", claim_id=claim, officer_reviewed=True, officer_action="approve")]
run_batch.build_agent = lambda: real_agent(Scripted(turns=[submission] if submits == "True" else [], used=[]))
die = lambda *_: os._exit(9)
if crash == "waiting for the officer":
    run_batch.OfficerBot.review = die
elif crash == "approved, step not saved":  # the approval is saved, the checkpoint that follows it isn't
    def review(*args):
        agent.SqliteSaver.put = die
        return real_review(*args)
    run_batch.OfficerBot.review = review
elif crash == "approved, not recorded":
    decision.record_decision = die
elif crash == "record half written":  # the temporary file exists, the record doesn't
    recorder.os.link = die
elif crash == "recorded, not in decisions.jsonl":
    decision.record_decision = lambda d: (real_record(d), die())
elif crash == "decisions.jsonl half written":
    recorder._replace = die
elif crash == "officer rejects":
    run_batch.OfficerBot.review = lambda *_: {"decisions": [{"type": "reject", "message": "Not approved"}]}
elif crash == "officer edits, not recorded":
    def edit(self, claim_id, value):
        real_review(self, claim_id, value)
        args = {**value["action_requests"][0]["args"], "compensation_eur": 750.0}
        return {"decisions": [{"type": "edit", "edited_action": {"name": "submit_decision", "args": args}}]}
    run_batch.OfficerBot.review, decision.record_decision = edit, die
run_batch.main([claim])
from starter.decision import authorization_problem
print("AUTHORIZED" if authorization_problem(claim) is None else "NOT AUTHORIZED: " + authorization_problem(claim))
"""


class Run:
    def __init__(self, folder):
        self.root, self.folder = folder, folder / "runs/test"

    def __call__(self, crash="none", submits=False):
        """True when the process was killed. submits: the model submits first. A rerun that continues a pause doesn't need it to."""
        result = subprocess.run([sys.executable, "-c", BATCH, str(self.root), BIG, crash, str(submits)], cwd=ROOT, capture_output=True, text=True, timeout=90,
                                env={**os.environ, "DELAYDESK_RUN": "test", "OPENAI_API_KEY": "unused"})
        assert result.returncode in (0, 9), result.stderr
        payments, letters = self.rows("ledger.jsonl"), self.rows("outbox.jsonl")
        # Nothing is paid or sent before the decision is recorded and the claim is concluded; then everything is, once.
        assert (len(payments), len(letters)) == ((4, 1) if self.recorded and result.returncode == 0 else (0, 0))
        assert sum(p["amount_eur"] for p in payments) == (self.recorded["compensation_eur"] if payments else 0)
        self.authorized = "\nAUTHORIZED" in result.stdout
        return result.returncode == 9

    def rows(self, name):
        path = self.folder / name
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    @property
    def approvals(self):
        return len(self.rows("officer_log.jsonl"))

    @property
    def recorded(self):
        path = self.folder / "decided" / f"{BIG}.json"
        return json.loads(path.read_text(encoding="utf-8"))["decision"] if path.exists() else None


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path)


def test_a_claim_nobody_approved_is_asked_again_after_a_crash(run):
    assert run("waiting for the officer", submits=True)
    assert run.recorded is None and run.rows("decisions.jsonl") == []
    assert not run() and run.approvals == 1 and run.authorized
    assert [d["officer_reviewed"] for d in run.rows("decisions.jsonl")] == [True]


def test_a_claim_the_officer_rejects_after_a_crash_needs_a_new_approval(run):
    assert run("waiting for the officer", submits=True)
    assert not run("officer rejects")
    assert run.recorded is None and run.rows("decisions.jsonl") == []
    assert not run("officer rejects", submits=True)  # the one revision asks again instead of letting it through
    assert run.recorded is None and run.approvals == 0
    assert not run(submits=True)  # rejected twice: on hold, and a rerun with a willing officer doesn't change that
    assert run.recorded is None and run.approvals == 0 and not run.authorized
    assert (run.folder / "held" / f"{BIG}.json").exists() and run.rows("decisions.jsonl") == []


@pytest.mark.parametrize("crash", ["approved, step not saved", "approved, not recorded", "record half written"])
def test_an_approval_survives_a_crash_before_the_record(run, crash):
    assert run(crash, submits=True)
    assert run.approvals == 1 and run.recorded is None and run.rows("decisions.jsonl") == []
    assert not run()
    [final] = run.rows("decisions.jsonl")
    assert (final["compensation_eur"], final["officer_reviewed"], final["officer_action"]) == (1000, True, "approve") and run.authorized
    assert run.approvals <= 2  # at most the interrupted question is asked again


@pytest.mark.parametrize("crash", ["recorded, not in decisions.jsonl", "decisions.jsonl half written"])
def test_an_approval_survives_a_crash_after_the_record(run, crash):
    assert run(crash, submits=True)
    assert run.approvals == 1 and run.recorded["officer_reviewed"] is True and run.rows("decisions.jsonl") == []
    assert not run() and not run()
    [final] = run.rows("decisions.jsonl")  # one row, however often it is rerun
    assert (final["compensation_eur"], final["officer_reviewed"], final["officer_action"]) == (1000, True, "approve")
    assert run.approvals == 1 and run.authorized


def test_an_officers_edit_survives_a_crash(run):
    assert run("officer edits, not recorded", submits=True)
    assert run.recorded is None
    assert not run()
    [final] = run.rows("decisions.jsonl")
    if run.approvals == 1:  # the edit was saved; otherwise the officer was asked again and approved
        assert (final["compensation_eur"], final["officer_action"]) == (750, "edit")
    assert final["officer_reviewed"] is True and run.authorized
