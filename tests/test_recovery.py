"""MK-26: a paused claim survives a killed process. Every step is a real process running the real commands, with a scripted model.

This is the automated restart proof. submission/restart.md, the written one, belongs to Epic 6."""
import json
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIG, SMALL = "CLM-26-10688", "CLM-26-10484"
PROGRAM = """
import os, runpy, sys
sys.path.insert(0, "tests")
from scripted import Scripted, call
from corvia import services
services.ROOT, module, delay, submits, die, *args = sys.argv[1:]
if die == "pid":
    print("PID", os.getpid())  # on Windows the test only knows the launcher that venv puts in front of Python
from starter import agent, case, decision, rules
if delay == "not boarded":
    init = case.Case.__init__
    case.Case.__init__ = lambda self, *a: (init(self, *a), self.booking["boarding"][0].update(boarded="N"))[0]
    delay = "-"
if delay != "-":
    rules.arrival_delay = lambda *_: {"arrival_delay_min": int(delay), "problem": None}
if die == "die":  # killed as soon as the claim is paused
    decision.conclude = lambda *_: os._exit(9)
real, claim = agent.build_agent, next((a for a in args if a.startswith("CLM")), "")
agent.build_agent = lambda: real(Scripted(turns=[[call("submit_decision", claim_id=claim)]] * int(submits), used=[]))
sys.argv = [module, *args]
runpy.run_module(module, run_name="__main__")
"""


class Desk:
    def __init__(self, root):
        self.root, self.folder = root, root / "runs/test"
        self.env = {**os.environ, "DELAYDESK_RUN": "test", "OPENAI_API_KEY": "unused", "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}

    def command(self, module, *args, delay="-", submits=0, die="live"):
        return [sys.executable, "-c", PROGRAM, str(self.root), f"starter.{module}", str(delay), str(submits), die, *args]

    def run(self, module, *args, typed="", **options):
        result = subprocess.run(self.command(module, *args, **options), cwd=ROOT, input=typed, capture_output=True, text=True, encoding="utf-8", timeout=90, env=self.env)
        assert result.returncode == (9 if options.get("die") == "die" else 0), result.stderr
        # Whatever happened, only a recorded decision moves money, never more than it says, and no claim gets a second letter.
        decisions, letters = {d["claim_id"]: d for d in self.rows("decisions.jsonl")}, [r["claim_id"] for r in self.rows("outbox.jsonl")]
        payments = self.rows("ledger.jsonl")
        assert {p["claim_id"] for p in payments} | set(letters) <= set(decisions) and len(letters) == len(set(letters))
        assert len({p["idempotency_key"] for p in payments}) == len(payments)
        for claim_id, d in decisions.items():
            assert sum(p["amount_eur"] for p in payments if p["claim_id"] == claim_id) in (0, d["compensation_eur"] + d["care_eur"])
        return result.stdout

    def pause(self, claim_id=BIG, **options):
        """The batch pauses the claim for a person, and its process is killed."""
        self.run("run_batch", claim_id, "--wait", submits=1, die="die", **options)
        assert self.rows("decisions.jsonl") == [] and not (self.folder / "decided").exists()
        assert self.rows("ledger.jsonl") == [] and self.rows("outbox.jsonl") == []

    def rows(self, name):
        path = self.folder / name
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


@pytest.fixture
def desk(tmp_path):
    return Desk(tmp_path)


def test_approve_after_a_restart(desk):
    desk.pause()
    listing = desk.run("officer_console")
    assert BIG in listing and "A1" in listing
    out = desk.run("officer_console", BIG, typed="a\n")
    assert "EUR 1000.00" in out and "DECIDED" in out
    [row] = desk.rows("decisions.jsonl")
    assert (row["compensation_eur"], row["officer_reviewed"], row["officer_action"]) == (1000, True, "approve")
    assert [(r["action"], r["officer"]) for r in desk.rows("officer_log.jsonl")] == [("approve", "console")]
    assert [p["amount_eur"] for p in desk.rows("ledger.jsonl")] == [250] * 4 and len(desk.rows("outbox.jsonl")) == 1  # paid once, after the approval
    assert "1 of 1 claims decided" in desk.run("run_batch", BIG) and len(desk.rows("decisions.jsonl")) == 1  # a later batch adds nothing
    assert len(desk.rows("ledger.jsonl")) == 4 and len(desk.rows("outbox.jsonl")) == 1
    assert "none" in desk.run("officer_console")


def test_edit_after_a_restart_with_a_mistake_first(desk):
    """Silence and unknown letters are never an approval, and an impossible amount is refused before anything is saved."""
    desk.pause()
    typed = "\nx\ne\n" + "\n\n\n-5\n\n" + "\n\n3\n750\n\n" + "One passenger did not travel\n"
    out = desk.run("officer_console", BIG, typed=typed)
    assert out.count("Please type one of") == 2 and "Not accepted" in out
    [row] = desk.rows("decisions.jsonl")
    assert (row["compensation_eur"], row["passengers_compensated"], row["officer_action"]) == (750, 3, "edit")
    assert "UNFINISHED" in out and "not which ones" in out and desk.rows("ledger.jsonl") == []  # nobody said which passenger gets nothing
    assert "not which ones" in desk.run("officer_console")  # and the console keeps showing it


def test_reject_after_a_restart_then_the_revision_after_another(desk):
    desk.pause()
    console = subprocess.Popen(desk.command("officer_console", BIG, submits=1, die="pid"), cwd=ROOT, env=desk.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    console.stdin.write("r\nCheck the names\n")
    console.stdin.flush()
    watchdog = threading.Timer(60, console.kill)
    watchdog.start()
    pid = int(console.stdout.readline().split()[1])
    on_screen = any("only revision" in line for line in console.stdout)  # the revision waits for the officer's answer
    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))  # on Windows, SIGTERM ends the process at once too
    console.wait(30)
    watchdog.cancel()
    assert on_screen
    assert desk.rows("decisions.jsonl") == []
    assert "only revision" in desk.run("officer_console", BIG, typed="a\n")
    assert [r["officer_action"] for r in desk.rows("decisions.jsonl")] == ["approve"]
    assert [r["action"] for r in desk.rows("officer_log.jsonl")] == ["reject", "approve"]


def test_two_rejections_hold_the_claim_for_every_later_process(desk):
    desk.pause()
    assert "HELD" in desk.run("officer_console", BIG, typed="r\nNo\nr\nStill no\n", submits=1)
    assert "On hold" in desk.run("officer_console") and "HELD" in desk.run("run_batch", BIG, submits=1)
    assert desk.rows("decisions.jsonl") == []


def test_answer_a_question_after_a_restart(desk):
    desk.pause(SMALL, delay=180)
    assert "exactly 180" in desk.run("officer_console", delay=180)
    out = desk.run("officer_console", SMALL, typed="yes\n", delay=180, submits=1)
    assert "exactly 180" in out and [r["compensation_eur"] for r in desk.rows("decisions.jsonl")] == [250]


@pytest.mark.parametrize("typed, status, reasons", [
    ("ill\nn\ninvoluntary\n", "DECIDED", ["ELIGIBLE_DENIED_BOARDING"]),  # a slip is shown before it puts the claim on hold
    ("Nobody knows\ny\n", "HELD", []),
])
def test_an_open_handbook_case_after_a_restart(desk, typed, status, reasons):
    desk.pause(SMALL, delay="not boarded")
    assert "doesn't say why" in desk.run("officer_console", delay="not boarded")
    out = desk.run("officer_console", SMALL, typed=typed, delay="not boarded", submits=1)
    assert "INVOLUNTARY" in out and f"{SMALL}: {status}" in out
    assert [r["reason"] for r in desk.rows("decisions.jsonl")] == reasons
    again = desk.run("run_batch", SMALL, delay="not boarded", submits=1)  # a later batch asks nobody
    assert status in again or reasons
    assert len(desk.rows("officer_log.jsonl")) == 1


def test_the_officer_bot_can_finish_what_a_killed_process_left(desk):
    desk.pause()
    assert "1 of 1 claims decided" in desk.run("run_batch", BIG)
    assert [r["officer_action"] for r in desk.rows("decisions.jsonl")] == ["approve"]
