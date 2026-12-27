"""MK-25: one record per claim, one recorder for batch and console, and decisions.jsonl rebuilt from the records."""
import json
import threading

import pytest

from corvia import services
from corvia.schema import Decision
from starter import recorder


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ROOT", str(tmp_path))
    monkeypatch.setenv("DELAYDESK_RUN", "test")
    return tmp_path / "runs/test"


def entry(claim_id, amount=250.0):
    d = Decision(claim_id=claim_id, outcome="PAY", reason="ELIGIBLE_DELAY", passengers_compensated=1, compensation_eur=amount, evidence=["Novák “ő”"])
    return {"claim_id": claim_id, "decision": d.model_dump(), "authorization": {}}


def rows(folder):
    return [json.loads(line) for line in (folder / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]


def test_a_claim_is_recorded_once(folder):
    assert recorder.record_decision(entry("A")) is True
    assert recorder.record_decision(entry("A", 999.0)) is False
    assert recorder.recorded_decision("A")["compensation_eur"] == 250
    assert [p.name for p in (folder / "decided").iterdir()] == ["A.json"]  # no temporary file is left


def test_only_one_of_many_simultaneous_writers_wins(folder):
    results, start = [], threading.Barrier(8)

    def write(n):
        start.wait()
        results.append((recorder.record_decision(entry("A", 100.0 + n)), 100.0 + n))
    threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
    [t.start() for t in threads], [t.join() for t in threads]
    winners = [amount for won, amount in results if won]
    assert len(winners) == 1 and recorder.recorded_decision("A")["compensation_eur"] == winners[0]


def test_decisions_jsonl_has_one_row_per_record_however_often_it_is_written(folder):
    for claim_id in ("B", "A"):
        recorder.record_decision(entry(claim_id))
        recorder.sync_decisions()
    recorder.sync_decisions()
    assert [r["claim_id"] for r in rows(folder)] == ["A", "B"]
    assert all(Decision(**r) and set(r) == set(Decision.model_fields) for r in rows(folder))


@pytest.mark.parametrize("damage", ["", '{"claim_id": "A', '{"claim_id": "A"}\n{"claim_id": "A"}\n', "not json\n"])
def test_a_damaged_decisions_file_is_rebuilt(folder, damage):
    recorder.record_decision(entry("A"))
    (folder / "decisions.jsonl").write_text(damage, encoding="utf-8")
    recorder.sync_decisions()
    assert [(r["claim_id"], r["compensation_eur"]) for r in rows(folder)] == [("A", 250)]


def test_rows_without_a_valid_record_leave_the_file_but_are_kept_aside(folder):
    recorder.record_decision(entry("A"))
    (folder / "decisions.jsonl").write_text('{"claim_id": "OLD", "outcome": "PAY"}\n', encoding="utf-8")
    recorder.sync_decisions()
    assert [r["claim_id"] for r in rows(folder)] == ["A"]
    assert "OLD" in (folder / "decisions.unproven.jsonl").read_text(encoding="utf-8")


def test_a_damaged_record_is_reported_and_hides_no_other(folder):
    for claim_id in ("A", "B"):
        recorder.record_decision(entry(claim_id))
    path = folder / "decided/A.json"
    path.write_text(path.read_text(encoding="utf-8").replace("250.0", "900.0"), encoding="utf-8")
    assert recorder.sync_decisions() == ["B"] and [r["claim_id"] for r in rows(folder)] == ["B"]
    with pytest.raises(recorder.DamagedRecord, match="A"):
        recorder.recorded_decision("A")
    assert recorder.record_decision(entry("A")) is False  # never overwritten


def test_two_processes_writing_the_file_lose_no_row(folder):
    claims = [f"C{n:02}" for n in range(24)]

    def work(mine):
        for claim_id in mine:
            recorder.record_decision(entry(claim_id))
            recorder.sync_decisions()
    threads = [threading.Thread(target=work, args=(claims[n::3],)) for n in range(3)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert [r["claim_id"] for r in rows(folder)] == claims


def test_holds_are_kept_apart_and_end_with_the_decision(folder):
    recorder.hold("A", "rejected twice")
    recorder.hold("A", "rejected twice: again")
    assert recorder.holds() == {"A": "rejected twice: again"} and not (folder / "decisions.jsonl").exists()
    recorder.record_decision(entry("A"))
    assert recorder.holds() == {}


def test_the_officer_log_has_the_format_the_scorer_reads(folder):
    recorder.log_officer("A", "edit", "Jane")
    [row] = [json.loads(line) for line in (folder / "officer_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert (row["claim_id"], row["action"], row["officer"]) == ("A", "edit", "Jane") and row["at"]
