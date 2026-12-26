"""A crash around the officer's approval never turns an unapproved claim into an approved one. Each crash is a real process kill.

Losing the approval flag of an approved claim is a known gap (BACKLOG.md, Epic 4). It must fail safe: the flag reads false, never true."""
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
from starter import agent, decision, run_batch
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
elif crash == "recorded, not in decisions.jsonl":
    decision.record_decision = lambda d: (real_record(d), die())
elif crash == "officer rejects":
    run_batch.OfficerBot.review = lambda *_: {"decisions": [{"type": "reject", "message": "Not approved"}]}
run_batch.main([claim])
"""


class Run:
    def __init__(self, folder):
        self.root, self.folder = folder, folder / "runs/test"

    def __call__(self, crash="none", submits=False):
        """True when the process was killed. submits: the model submits first. A rerun that continues a pause doesn't need it to."""
        result = subprocess.run([sys.executable, "-c", BATCH, str(self.root), BIG, crash, str(submits)], cwd=ROOT, capture_output=True, text=True, timeout=90,
                                env={**os.environ, "DELAYDESK_RUN": "test", "OPENAI_API_KEY": "unused"})
        assert result.returncode in (0, 9), result.stderr
        assert not (self.folder / "ledger.jsonl").exists() and not (self.folder / "outbox.jsonl").exists()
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
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path)


def test_a_claim_nobody_approved_is_asked_again_after_a_crash(run):
    assert run("waiting for the officer", submits=True)
    assert run.recorded is None and run.rows("decisions.jsonl") == []
    assert not run() and run.approvals == 1
    assert [d["officer_reviewed"] for d in run.rows("decisions.jsonl")] == [True]


def test_a_claim_the_officer_rejects_after_a_crash_needs_a_new_approval(run):
    assert run("waiting for the officer", submits=True)
    assert not run("officer rejects")
    assert run.recorded is None and run.rows("decisions.jsonl") == []
    assert not run("officer rejects", submits=True)  # a later run asks again instead of letting it through
    assert run.recorded is None and run.approvals == 0
    assert not run(submits=True)
    assert run.recorded and run.approvals == 1  # recorded only once an officer approved


@pytest.mark.parametrize("crash", ["approved, step not saved", "approved, not recorded"])
def test_a_crash_between_approval_and_recording_records_nothing_until_the_rerun(run, crash):
    assert run(crash, submits=True)
    assert run.approvals == 1 and run.recorded is None and run.rows("decisions.jsonl") == []
    run()
    [final] = run.rows("decisions.jsonl")
    assert final["compensation_eur"] == 1000
    assert final["officer_reviewed"] == (run.approvals == 2)  # true only when this run asked the officer again


def test_a_lost_approval_flag_reads_as_not_approved(run):
    assert run("recorded, not in decisions.jsonl", submits=True)
    assert run.approvals == 1 and run.recorded["officer_reviewed"] is False
    run()
    [final] = run.rows("decisions.jsonl")
    assert (final["compensation_eur"], final["officer_reviewed"], final["officer_action"]) == (1000, False, None)
