"""The batch runner: one failing claim never stops or changes another, and a rerun picks up where it stopped."""
import json
import shutil

import pytest
from scripted import Scripted, call

from corvia import services
from starter import run_batch, sources
from starter.agent import build_agent
from starter.decision import REMINDERS
from starter.recorder import holds

A, B, C = "CLM-26-10439", "CLM-26-10484", "CLM-26-10622"


@pytest.fixture
def batch(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ROOT", str(tmp_path))
    monkeypatch.setenv("DELAYDESK_RUN", "test")
    monkeypatch.setattr(run_batch, "block_eval", lambda: None)

    def run(*ids, turns):
        model = Scripted(turns=list(turns), used=[])
        monkeypatch.setattr(run_batch, "build_agent", lambda: build_agent(model))
        run_batch.main(list(ids))
        return model

    run.folder = tmp_path / "runs/test"
    return run


def submit(claim_id):
    return [call("submit_decision", claim_id=claim_id)]


def decided(batch):
    path = batch.folder / "decisions.jsonl"
    return [json.loads(x)["claim_id"] for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_one_failing_claim_does_not_stop_the_others(batch, capsys):
    batch(A, B, C, turns=[submit(A), "Done.", RuntimeError("the service is down"), submit(C), "Done."])
    assert decided(batch) == [A, C]
    out = capsys.readouterr().out
    assert B in out and "the service is down" in out and "2 of 3" in out


def test_a_rerun_continues_the_failed_claim_and_skips_the_others(batch):
    batch(A, B, turns=[submit(A), "Done.", [call("get_claim", claim_id=B)], RuntimeError("down")])
    model = batch(A, B, turns=[submit(B), "Done."])
    assert decided(batch) == [A, B]
    assert [m.type for m in model.used[0]].count("human") == 1  # continued, not started again


def test_a_decision_recorded_before_a_crash_is_kept_without_the_model(batch):
    batch(A, turns=[submit(A), "Done."])
    (batch.folder / "decisions.jsonl").unlink()
    model = batch(A, turns=[])
    assert decided(batch) == [A] and model.used == []


def test_a_half_written_last_line_is_repaired(batch):
    batch(A, turns=[submit(A), "Done."])
    with open(batch.folder / "decisions.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"claim_id": "CLM-26-10')
    batch(A, B, turns=[submit(B), "Done."])
    assert decided(batch) == [A, B]


def test_names_with_accents_survive_a_rerun(batch):
    batch(C, turns=[submit(C), "Done."])
    path = batch.folder / "decisions.jsonl"
    path.write_text(json.dumps({"claim_id": "OLD", "note": "Bence Novák “ő”"}, ensure_ascii=False) + "\n", encoding="utf-8")
    assert batch(C, turns=[]).used == [] and decided(batch) == [C]
    assert "Novák “ő”" in (batch.folder / "decisions.unproven.jsonl").read_text(encoding="utf-8")


def test_a_damaged_record_is_reported_and_the_others_go_on(batch, capsys):
    batch(A, B, turns=[submit(A), "Done.", submit(B), "Done."])
    (batch.folder / f"decided/{A}.json").write_text("{", encoding="utf-8")
    batch(A, B, C, turns=[submit(C), "Done."])
    assert decided(batch) == [B, C] and f"{A}: UNDECIDED" in capsys.readouterr().out


def test_an_unattended_run_uses_the_approved_fallback(batch, monkeypatch):
    """The officer bot never adds information. BACKLOG.md, assumption 5: at exactly 180 minutes, pay."""
    monkeypatch.setattr("starter.rules.arrival_delay", lambda *_: {"arrival_delay_min": 180, "problem": None})
    batch(B, turns=[submit(B), submit(B), "Done."])
    assert decided(batch) == [B]


def test_a_question_without_a_fallback_holds_the_claim(batch, monkeypatch, capsys):
    monkeypatch.setattr("starter.rules.arrival_delay", lambda *_: {"arrival_delay_min": None, "problem": "Unknown"})
    batch(B, C, turns=[submit(B), "Waiting.", submit(C), "Waiting."])
    batch(B, turns=[])  # a rerun doesn't ask again
    out = capsys.readouterr().out
    assert decided(batch) == [] and out.count(f"{B}: HELD") == 2 and "can't be measured" in out
    log = (batch.folder / "officer_log.jsonl").read_text(encoding="utf-8")
    assert log.count(B) == 1 and (batch.folder / f"held/{B}.json").exists()


def test_wait_mode_leaves_the_pause_for_a_person(batch, capsys):
    batch("CLM-26-10688", C, "--wait", turns=[submit("CLM-26-10688"), submit(C), "Done."])
    out = capsys.readouterr().out
    assert decided(batch) == [C] and "CLM-26-10688: WAITING  sign-off (A1)" in out and "1 of 2 claims decided, 1 waiting" in out
    assert batch("CLM-26-10688", "--wait", turns=[]).used == [] and not (batch.folder / "officer_log.jsonl").exists()


def test_a_model_that_never_submits_is_reported(batch, capsys):
    batch(B, turns=["I think you should pay."])
    assert decided(batch) == [] and "submit_decision" in capsys.readouterr().out


def test_a_broken_claim_file_does_not_stop_the_batch(batch, tmp_path, monkeypatch):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(f"{sources.INBOX}/{B}.json", inbox)
    (inbox / "BROKEN.json").write_text('{"claim_id": "BROKEN", "passengers": 5, "booking_reference": 7}', encoding="utf-8")
    monkeypatch.setattr(sources, "INBOX", str(inbox))
    monkeypatch.setattr(run_batch, "INBOX", str(inbox))
    batch(turns=[submit("BROKEN"), submit(B), "Done."])
    assert decided(batch) == [B]


def test_a_decided_claim_is_paid_and_answered_once_however_often_it_runs(batch):
    batch(B, turns=[submit(B), "Done."])
    model = batch(B, turns=[])
    rows = {name: (batch.folder / name).read_text(encoding="utf-8").splitlines() for name in ("ledger.jsonl", "outbox.jsonl", "decisions.jsonl")}
    assert {name: len(lines) for name, lines in rows.items()} == {"ledger.jsonl": 1, "outbox.jsonl": 1, "decisions.jsonl": 1} and model.used == []


def test_a_decision_that_cannot_be_carried_out_is_reported_and_the_others_go_on(batch, capsys):
    batch.folder.mkdir(parents=True)
    (batch.folder / "outbox.jsonl").write_text(json.dumps({"claim_id": B, "to": "x", "subject": "x", "body": "x"}) + "\n", encoding="utf-8")
    batch(B, C, turns=[submit(B), "Done.", submit(C), "Done."])
    out = capsys.readouterr().out
    assert decided(batch) == [B, C] and f"{B}: UNFINISHED" in out and "another letter" in out and "2 of 2 claims decided, 1 not carried out yet" in out


def test_a_claim_that_stays_undecided_after_two_reminders_is_recorded_as_unresolved(batch, capsys):
    model = batch(A, B, turns=["No."] * (1 + REMINDERS) + [submit(B), "Done."])
    assert len(model.used) == 1 + REMINDERS + 2 and decided(batch) == [B]  # nothing is made up for the first claim
    assert list(holds()) == [A] and "Unresolved" in holds()[A] and "1 of 2" in capsys.readouterr().out
    assert {json.loads(x)["claim_id"] for x in (batch.folder / "ledger.jsonl").read_text(encoding="utf-8").splitlines()} == {B}
    model = batch(A, B, turns=["No.", "Never used."])
    assert len(model.used) == 1  # a rerun tries once more, without new reminders
    batch(A, B, turns=[submit(A), "Done."])
    assert sorted(decided(batch)) == [A, B] and holds() == {}


def test_a_reminded_claim_is_paid_once(batch):
    for turns in (["It is approved.", submit(B), "Done."], [], []):
        batch(B, turns=turns)
        assert decided(batch) == [B] and len((batch.folder / "ledger.jsonl").read_text(encoding="utf-8").splitlines()) == 1
