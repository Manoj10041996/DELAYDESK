"""Epic 5, durable completion: wherever the process dies, a rerun finishes the claim and nobody is paid or written to twice."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from corvia import services
from starter import actions
from starter.actions import complete_claim, is_complete
from starter.recorder import holds, load_actions

ROOT = Path(__file__).resolve().parents[1]
FOUR, TWO, ONE = "CLM-26-10688", "CLM-26-10508", "CLM-26-10484"  # 4 x EUR 250, 2 x EUR 600, 1 x EUR 250


def rows(folder, name):
    path = folder / name
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


# ------------------------------------------------------------------ every single step, before and after
class Killed(BaseException):
    """Stands for the end of the process: no handler for ordinary errors catches it."""


STEPS = ["actions saved", "payment 1", "payment 1 confirmed", "payment 2", "payment 2 confirmed", "letter announced", "letter", "letter confirmed", "completed"]
UNKNOWN = {("letter announced", "after"), ("letter", "before")}  # announced, and not in the outbox


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize("step", STEPS)
def test_a_stop_at_any_step_never_repeats_anything(decided, run_folder, monkeypatch, step, moment):
    decided(TWO)
    count = [0]

    def deadly(real):
        def run(*args, **kwargs):
            count[0] += 1
            now = STEPS[count[0] - 1]
            if (now, moment) == (step, "before"):
                raise Killed
            result = real(*args, **kwargs)
            if (now, moment) == (step, "after"):
                raise Killed
            return result
        return run
    with monkeypatch.context() as patch:
        patch.setattr(actions, "save_actions", deadly(actions.save_actions))
        patch.setattr(services, "send_payment", deadly(services.send_payment))
        patch.setattr(services, "send_letter", deadly(services.send_letter))
        with pytest.raises(Killed):
            complete_claim(TWO)
    for _ in range(2):
        problem = complete_claim(TWO)
        assert [p["amount_eur"] for p in rows(run_folder, "ledger.jsonl")] == [600, 600]
        if (step, moment) in UNKNOWN:  # nobody can tell whether it went out, so it isn't sent again
            assert "Check whether it went out" in problem and rows(run_folder, "outbox.jsonl") == [] and not is_complete(TWO) and TWO in holds()
        else:
            assert problem is None and len(rows(run_folder, "outbox.jsonl")) == 1 and is_complete(TWO) and holds() == {}


def test_records_that_change_after_a_partial_payment_stop_the_rest(decided, run_folder, make_claim, monkeypatch):
    form = json.loads((ROOT / f"data/claims/inbox/{TWO}.json").read_text(encoding="utf-8"))
    two = {"pnr": form["booking_reference"], "names": [(p["first_name"], p["last_name"]) for p in form["passengers"]]}
    claim_id, real = decided(make_claim(**two)), services.send_payment
    monkeypatch.setattr(services, "send_payment", lambda *args, **kwargs: (real(*args, **kwargs), 1 / 0))
    assert "ZeroDivisionError" in complete_claim(claim_id) and len(rows(run_folder, "ledger.jsonl")) == 1
    monkeypatch.setattr(services, "send_payment", real)
    make_claim(**two, received_utc="2026-12-12T09:00:00Z")  # not what the officer signed
    assert "Not authorized" in complete_claim(claim_id) and claim_id in holds()
    assert len(rows(run_folder, "ledger.jsonl")) == 1 and rows(run_folder, "outbox.jsonl") == []
    make_claim(**two)  # the signed record is back: only the second passenger is still to be paid
    assert complete_claim(claim_id) is None and [p["passenger"] for p in rows(run_folder, "ledger.jsonl")] == ["Ryan Clarke", "Emily Clarke"]


# ------------------------------------------------------------------ real processes, really killed
BATCH = """
import os, sys
sys.path.insert(0, "tests")
from scripted import Scripted, call
from corvia import services
services.ROOT, claim, crash, submits = sys.argv[1:]
from starter import actions, agent, run_batch
real_agent = agent.build_agent
run_batch.build_agent = lambda: real_agent(Scripted(turns=[[call("submit_decision", claim_id=claim)]] if submits == "True" else [], used=[]))
die = lambda *_, **__: os._exit(9)
pay, send, save, sent = services.send_payment, services.send_letter, actions.save_actions, []
def pay_and_die(number):
    def run(*args, **kwargs):
        sent.append(pay(*args, **kwargs))
        return die() if len(sent) == number else sent[-1]
    return run
if crash == "before the actions are saved":
    actions.save_actions = die
elif crash == "after the actions are saved":
    actions.save_actions = lambda a: (save(a), die())
elif crash == "after payment 1 of 4":
    services.send_payment = pay_and_die(1)
elif crash == "after payment 4 of 4":
    services.send_payment = pay_and_die(4)
elif crash == "after the letter":
    services.send_letter = lambda *args: (send(*args), die())
run_batch.main([claim])
"""


def batch(folder, crash="none", submits=False):
    result = subprocess.run([sys.executable, "-c", BATCH, str(folder.parents[1]), FOUR, crash, str(submits)], cwd=ROOT, capture_output=True, text=True, timeout=90,
                            env={**os.environ, "DELAYDESK_RUN": "test", "OPENAI_API_KEY": "unused"})
    assert result.returncode == (0 if crash == "none" else 9), result.stderr
    return result.stdout


@pytest.mark.parametrize("crash, paid, letters", [
    ("before the actions are saved", 0, 0), ("after the actions are saved", 0, 0), ("after payment 1 of 4", 1, 0), ("after payment 4 of 4", 4, 0),
    ("after the letter", 4, 1)])
def test_a_killed_batch_is_finished_by_the_next_one(tmp_path, crash, paid, letters):
    folder = tmp_path / "runs/test"
    batch(folder, crash, submits=True)
    assert (len(rows(folder, "ledger.jsonl")), len(rows(folder, "outbox.jsonl"))) == (paid, letters)
    first = [p["payment_id"] for p in rows(folder, "ledger.jsonl")]
    for _ in range(2):  # the model has nothing left to say: a rerun only finishes the work
        assert "1 of 1 claims decided" in batch(folder)
        payments = rows(folder, "ledger.jsonl")
        assert [p["amount_eur"] for p in payments] == [250] * 4 and len({p["idempotency_key"] for p in payments}) == 4
        assert [p["payment_id"] for p in payments][:paid] == first and len(rows(folder, "outbox.jsonl")) == 1
    [decision], officer = rows(folder, "decisions.jsonl"), rows(folder, "officer_log.jsonl")
    assert decision["officer_action"] == "approve" and decision["letter"] and len(officer) == 1


# ------------------------------------------------------------------ several processes at once
WORKER = """
import os, sys, time
from corvia import services
services.ROOT, start, *claims = sys.argv[1:]
from starter.actions import complete_claim
append = services._append
services._append = lambda *args: (time.sleep(0.15), append(*args))  # keep the gap between looking and paying open
print("ready", flush=True)
while not os.path.exists(start):
    time.sleep(0.01)
print([complete_claim(c) for c in claims])
"""


def test_processes_that_run_at_the_same_time_pay_once(decided, run_folder, tmp_path):
    """The run folder has several names here. The lock must still be the same one, because the ledger is."""
    decided(FOUR), decided(ONE)
    start, orders, names = tmp_path / "start", ([FOUR, ONE], [ONE, FOUR]), ("test", "./test", "../runs/test", "test")
    workers = [subprocess.Popen([sys.executable, "-c", WORKER, str(tmp_path), str(start), *orders[n % 2]], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env={**os.environ, "DELAYDESK_RUN": name}) for n, name in enumerate(names)]
    assert [w.stdout.readline().strip() for w in workers] == ["ready"] * 4
    start.touch()
    for worker in workers:
        out, err = worker.communicate(timeout=90)
        assert out.strip() == "[None, None]", out + err
    payments, letters = rows(run_folder, "ledger.jsonl"), rows(run_folder, "outbox.jsonl")
    assert len(payments) == len({p["idempotency_key"] for p in payments}) == 5 and sorted(r["claim_id"] for r in letters) == [ONE, FOUR]


HOLDER = """
import os, sys, time
from corvia import services
services.ROOT = sys.argv[1]
from starter import actions
with actions._exclusive():
    print("locked", flush=True)
    sys.stdin.readline()
    os._exit(9)  # dies without giving the lock back
"""


def test_a_process_that_dies_leaves_no_lock_behind(decided, run_folder, tmp_path, monkeypatch):
    decided(ONE)
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(tmp_path)], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "DELAYDESK_RUN": "test"})
    assert holder.stdout.readline().strip() == "locked"
    monkeypatch.setattr(actions, "LOCK_WAIT_SECONDS", 0.2)
    assert "another process" in complete_claim(ONE) and rows(run_folder, "ledger.jsonl") == []
    holder.stdin.write("\n")
    holder.stdin.flush()
    assert holder.wait(30) == 9
    monkeypatch.setattr(actions, "LOCK_WAIT_SECONDS", 20)
    began = time.monotonic()
    assert complete_claim(ONE) is None and time.monotonic() - began < 20 and load_actions(ONE)["completed_at"]
