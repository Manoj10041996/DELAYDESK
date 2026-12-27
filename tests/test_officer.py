"""MK-25: what the officer decides is final, belongs to one exact proposal, and is saved with the decision."""
import json

import pytest
from langgraph.types import Command
from scripted import Scripted, call

from corvia import services
from starter import decision as decision_module
from starter import recorder
from starter.agent import build_agent
from starter.approval import check_edit
from starter.decision import authorization_problem, is_authorized, recorded_decision

BIG, SMALL, FOG = "CLM-26-10688", "CLM-26-10484", "CLM-26-10490"  # EUR 1,000 (A1), EUR 250 (nothing), fog and care (A2)
APPROVE = {"type": "approve"}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ROOT", str(tmp_path))
    monkeypatch.setenv("DELAYDESK_RUN", "test")
    return tmp_path / "runs/test"


class Session:
    def __init__(self, claim_id, *turns):
        self.model = Scripted(turns=list(turns) or [submit(claim_id)], used=[])
        self.agent, self.config = build_agent(self.model), {"configurable": {"thread_id": claim_id}, "recursion_limit": 260}
        self.result = self.agent.invoke({"messages": [("user", "Decide")], "claim_id": claim_id}, self.config, version="v2")

    @property
    def request(self):
        return self.result.interrupts[0].value["action_requests"][0]

    def officer(self, answer):
        self.result = self.agent.invoke(Command(resume={"decisions": [answer]}), self.config, version="v2")
        return self

    def edit(self, **changes):
        return self.officer({"type": "edit", "edited_action": {"name": "submit_decision", "args": {**self.request["args"], **changes}}})

    @property
    def values(self):
        return self.agent.get_state(self.config).values


def submit(claim_id, **args):
    return [call("submit_decision", claim_id=claim_id, **args)]


def reject(reason="Look at the receipts again"):
    return {"type": "reject", "message": reason}


def record_file(folder, claim_id):
    return folder / "decided" / f"{claim_id}.json"


# ------------------------------------------------------------------ who has to sign
def test_a_claim_outside_the_matrix_is_authorized_without_an_officer(folder):
    assert not Session(SMALL).result.interrupts
    d = recorded_decision(SMALL)
    assert (d["compensation_eur"], d["officer_reviewed"], d["officer_action"]) == (250, False, None) and is_authorized(SMALL)


@pytest.mark.parametrize("claim_id, rule", [(BIG, "A1"), (FOG, "A2"), ("CLM-26-10571", "A3"), ("CLM-26-10439", "A4")])
def test_each_rule_pauses_and_tells_the_officer_why(folder, claim_id, rule):
    session = Session(claim_id)
    assert rule in session.request["description"] and recorded_decision(claim_id) is None and not is_authorized(claim_id)


# ------------------------------------------------------------------ approve, edit, reject
def test_approve_authorizes_the_exact_proposal(folder):
    session = Session(BIG)
    proposed = session.request["args"]
    session.officer(APPROVE)
    d = recorded_decision(BIG)
    assert (d["officer_reviewed"], d["officer_action"]) == (True, "approve") and is_authorized(BIG)
    assert {k: d[k] for k in ("outcome", "reason", "compensation_eur", "care_eur")} == {k: proposed[k] for k in ("outcome", "reason", "compensation_eur", "care_eur")}


def test_the_officers_edit_is_final(folder):
    Session(BIG).edit(compensation_eur=750.0, passengers_compensated=3, officer_note="One passenger was not on board")
    d = recorded_decision(BIG)
    assert (d["compensation_eur"], d["passengers_compensated"], d["officer_reviewed"], d["officer_action"]) == (750, 3, True, "edit")
    record = json.loads(record_file(folder, BIG).read_text(encoding="utf-8"))["authorization"]
    assert record["officer"]["note"] == "One passenger was not on board" and record["proposal"]["compensation_eur"] == 1000
    assert is_authorized(BIG)


def test_an_invalid_edit_is_asked_again_and_never_recorded(folder):
    session = Session(BIG).edit(compensation_eur=-5)
    assert session.result.interrupts and "negative" in session.request["description"] and recorded_decision(BIG) is None
    session.officer(APPROVE)
    assert recorded_decision(BIG)["officer_action"] == "approve"


PAID = dict(claim_id="X", outcome="PAY", reason="ELIGIBLE_DELAY", passengers_compensated=2, compensation_eur=500.0, care_eur=0.0)


@pytest.mark.parametrize("change", [
    {"claim_id": "Y"}, {"outcome": "MAYBE"}, {"reason": "BECAUSE"}, {"compensation_eur": -1}, {"compensation_eur": float("nan")}, {"compensation_eur": "a lot"},
    {"compensation_eur": 0}, {"compensation_eur": 100.001}, {"passengers_compensated": 0}, {"passengers_compensated": 3}, {"reason": "DELAY_UNDER_3H"},
    {"outcome": "DENY"}, {"outcome": "DENY", "reason": "DELAY_UNDER_3H"}, {"outcome": "CARE_ONLY", "reason": "EXTRAORDINARY_WEATHER", "compensation_eur": 0},
    {"outcome": "NEED_INFO", "reason": "ELIGIBLE_DELAY", "compensation_eur": 0}, {"outcome": "DENY", "reason": "MISSING_POA", "compensation_eur": 0},
])
def test_edits_that_contradict_themselves(change):
    edited, problem = check_edit({**PAID, **change}, PAID, passengers=2)
    assert edited is None and problem


@pytest.mark.parametrize("change", [
    {"compensation_eur": 250, "passengers_compensated": 1}, {"care_eur": 12.5}, {"reason": "NOT_EXTRAORDINARY_TECHNICAL"},
    {"outcome": "DENY", "reason": "EXTRAORDINARY_WEATHER", "compensation_eur": 0}, {"outcome": "NEED_INFO", "reason": "MISSING_POA", "compensation_eur": 0},
    {"outcome": "CARE_ONLY", "reason": "EXTRAORDINARY_WEATHER", "compensation_eur": 0, "care_eur": 20},
])
def test_edits_that_fit_together(change):
    edited, problem = check_edit({**PAID, **change}, PAID, passengers=2)
    assert problem is None and edited["passengers_compensated"] == (0 if not edited["compensation_eur"] else change.get("passengers_compensated", 2))


def test_a_rejected_decision_gets_one_revision_that_always_returns_to_the_officer(folder):
    """The revision may rest on overlooked evidence or better reasoning, so the same amounts are allowed."""
    session = Session(FOG, submit(FOG), [call("get_metar", flight_no="CVR 181", dep_date_local="2026-12-01")], submit(FOG, note="I re-read the fog reports"))
    session.officer(reject("Is the fog proven?"))
    assert session.result.interrupts and recorded_decision(FOG) is None and not is_authorized(FOG)
    told = [m.content for m in session.values["messages"] if m.type == "tool"][0]
    assert "Is the fog proven?" in told and "one revision" in told
    assert "I re-read the fog reports" in session.request["description"] and "rejected" in session.request["description"]
    session.officer(APPROVE)
    assert recorded_decision(FOG)["officer_action"] == "approve" and is_authorized(FOG)


def test_a_revision_returns_to_the_officer_even_when_no_rule_applies_any_more(folder, monkeypatch):
    session = Session(BIG, submit(BIG), submit(BIG))
    monkeypatch.setattr(decision_module, "approval_matrix", lambda *a, **k: {"evaluated": True, "pause": False, "triggers": [], "flags": [], "ignored": []})
    assert session.officer(reject()).result.interrupts and recorded_decision(BIG) is None


def test_a_second_rejection_holds_the_claim(folder):
    session = Session(BIG, submit(BIG), submit(BIG), submit(BIG), submit(BIG))
    session.officer(reject()).officer(reject("Still wrong"))
    assert not session.result.interrupts and recorded_decision(BIG) is None and not is_authorized(BIG)
    assert session.values["rejections"] == 2 and "Still wrong" in session.values["held"]


def test_a_second_submission_after_recording_does_not_disturb_the_officer(folder):
    session = Session(BIG, submit(BIG), submit(BIG)).officer(APPROVE)
    assert not session.result.interrupts and recorded_decision(BIG)["officer_action"] == "approve"


def test_the_model_cannot_sign(folder):
    session = Session(BIG, submit(BIG, officer_reviewed=True, officer_action="approve", signoff={"action": "approve"}))
    assert session.result.interrupts and recorded_decision(BIG) is None


# ------------------------------------------------------------------ an approval belongs to one revision
def test_an_approval_does_not_carry_over_to_changed_records(folder, monkeypatch):
    """The records change between the proposal and the recording: nothing is recorded, and the new proposal goes to the officer."""
    session = Session(BIG, submit(BIG), submit(BIG))
    real = decision_module.review_claim

    def changed(*args, **kwargs):
        review = real(*args, **kwargs)
        return {**review, "decision": {**review["decision"], "compensation_eur": 800.0}}
    monkeypatch.setattr(decision_module, "review_claim", changed)
    session.officer(APPROVE)
    assert recorded_decision(BIG) is None and session.result.interrupts and session.request["args"]["compensation_eur"] == 800
    session.officer(APPROVE)
    assert recorded_decision(BIG)["compensation_eur"] == 800 and is_authorized(BIG)


def test_an_old_signature_is_dropped_when_the_next_proposal_needs_none(folder, monkeypatch):
    """The officer signs, but the records change before it is recorded. The new proposal needs nobody and must not carry that signature."""
    session, nobody = Session(BIG, submit(BIG), submit(BIG)), {"evaluated": True, "pause": False, "triggers": [], "flags": [], "ignored": []}
    monkeypatch.setattr(decision_module, "approval_matrix", lambda *a, **k: nobody)
    session.officer(APPROVE)
    d = recorded_decision(BIG)
    assert (d["officer_reviewed"], d["officer_action"]) == (False, None) and session.values["signoff"] is None and is_authorized(BIG)


def rewrite(folder, claim_id, change, seal=True):
    path = record_file(folder, claim_id)
    record = json.loads(path.read_text(encoding="utf-8"))
    change(record)
    path.write_text(json.dumps(recorder.sealed(record) if seal else record), encoding="utf-8")


@pytest.mark.parametrize("change", [
    lambda r: r["authorization"].update(officer=None),
    lambda r: r["authorization"]["officer"].update(action="reject"),
    lambda r: r["authorization"]["officer"].update(revision="another"),
    lambda r: r["decision"].update(compensation_eur=5000.0),
    lambda r: r["decision"].update(officer_reviewed=False),
    lambda r: r["authorization"].update(matrix={"evaluated": False, "pause": False, "triggers": [], "flags": [], "ignored": []}, officer=None),
    lambda r: r["authorization"].update(matrix={"evaluated": True, "pause": False, "triggers": [], "flags": [], "ignored": []}, officer=None),
    lambda r: r["authorization"].pop("matrix"),
    lambda r: r["authorization"]["proposal"].update(compensation_eur=5000.0),
])
def test_a_record_that_does_not_add_up_is_not_authorized_even_when_resealed(folder, change):
    Session(BIG).officer(APPROVE)
    assert is_authorized(BIG)
    rewrite(folder, BIG, change)
    assert not is_authorized(BIG) and authorization_problem(BIG)


def test_an_edited_amount_changed_after_the_signature_is_not_authorized(folder):
    Session(BIG).edit(compensation_eur=750.0)
    assert is_authorized(BIG)
    rewrite(folder, BIG, lambda r: r["decision"].update(compensation_eur=950.0))
    assert "differs from what the officer signed" in authorization_problem(BIG)


def test_automatic_authorization_needs_an_evaluated_matrix(folder):
    Session(SMALL)
    assert is_authorized(SMALL)
    rewrite(folder, SMALL, lambda r: r["authorization"]["matrix"].update(evaluated=False))
    assert not is_authorized(SMALL)


def test_a_missing_damaged_or_old_record_is_not_authorized(folder):
    assert not is_authorized(SMALL)
    Session(SMALL)
    good = record_file(folder, SMALL).read_text(encoding="utf-8")
    old_format = json.dumps(json.loads(good)["decision"])
    for bad in (good.replace("250.0", "950.0"), good[:-40], "", "[]", old_format):
        assert bad != good
        record_file(folder, SMALL).write_text(bad, encoding="utf-8")
        assert not is_authorized(SMALL)
    record_file(folder, SMALL).write_text(good, encoding="utf-8")
    assert is_authorized(SMALL)


def test_a_record_copied_to_another_claim_is_not_authorized(folder):
    Session(SMALL)
    record_file(folder, "CLM-26-10622").write_text(record_file(folder, SMALL).read_text(encoding="utf-8"), encoding="utf-8")
    assert not is_authorized("CLM-26-10622")


def test_a_stale_record_is_not_authorized(folder, monkeypatch):
    """The rules or the records now give another result than the one that was authorized."""
    Session(SMALL)
    monkeypatch.setattr(decision_module, "approval_matrix", lambda *a, **k: {"evaluated": True, "pause": True, "triggers": [{"rule": "A4", "detail": "", "certain": True}], "flags": [], "ignored": []})
    assert not is_authorized(SMALL) and "changed" in authorization_problem(SMALL)


def test_nothing_can_be_recorded_without_the_sign_off(folder, monkeypatch):
    """Even if the gate were skipped, submit_decision refuses."""
    monkeypatch.setattr("starter.approval.needs_signoff", lambda request: False)
    session = Session(BIG)
    assert not session.result.interrupts and recorded_decision(BIG) is None
    assert "sign" in [m.content for m in session.values["messages"] if m.type == "tool"][-1]
