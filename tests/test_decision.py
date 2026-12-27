"""One validated decision per claim. Code fills it in; whatever the model says about outcome or money is ignored."""
import json

import pytest
from scripted import Scripted, call

from corvia import services
from starter import rules
from starter.agent import build_agent
from starter.decision import recorded_decision, review_claim
from starter.recorder import DamagedRecord


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run the real agent with a scripted model in a temporary run folder."""
    monkeypatch.setattr(services, "ROOT", str(tmp_path))
    monkeypatch.setenv("DELAYDESK_RUN", "test")

    def start(claim_id, *turns):
        agent = build_agent(Scripted(turns=list(turns), used=[]))
        config = {"configurable": {"thread_id": claim_id}}
        result = agent.invoke({"messages": [("user", f"Decide claim {claim_id}.")], "claim_id": claim_id}, config, version="v2")
        return agent, config, result
    return start


def decision(claim_id):
    review = review_claim(claim_id)
    assert review["status"] == "decided"
    d = review["decision"]
    return d["outcome"], d["reason"], d["compensation_eur"], d["care_eur"]


@pytest.mark.parametrize("claim_id, expected", [
    ("CLM-26-10484", ("PAY", "ELIGIBLE_DELAY", 250, 0)),
    ("CLM-26-10622", ("PAY", "NOT_EXTRAORDINARY_TECHNICAL", 250, 0)),
    ("CLM-26-10490", ("CARE_ONLY", "EXTRAORDINARY_WEATHER", 0, 185)),
])
def test_the_claims_decided_by_hand(claim_id, expected):
    assert decision(claim_id) == expected


def test_a_wrong_iban_stops_a_payment_but_not_a_refusal(make_claim):
    bad = {"method": "SEPA", "account_holder": "Julien Laurent", "iban": "DE89370400440532013001"}
    assert decision(make_claim(payout=bad)) == ("NEED_INFO", "INVALID_BANK_DETAILS", 0, 0)
    assert decision(make_claim(payout=bad, received_utc="2030-01-01T00:00:00Z"))[1] == "TIME_LIMIT_EXPIRED"


@pytest.mark.parametrize("payout", [
    {"method": "VOUCHER", "account_holder": "Julien Laurent"},
    {"method": "SEPA", "account_holder": "Ana Stranger", "iban": "DE89370400440532013000"},
])
def test_an_unclear_payout_is_a_question(make_claim, payout):
    assert review_claim(make_claim(payout=payout))["status"] == "needs_officer"


def test_an_open_question_keeps_the_fallback_apart_from_the_decision(make_claim, monkeypatch):
    monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": 180, "problem": None})
    review = review_claim(make_claim())
    assert (review["status"], review["decision"], review["topic"]) == ("needs_officer", None, "exactly_180")
    assert (review["if_unanswered"]["outcome"], review["if_unanswered"]["compensation_eur"]) == ("PAY", 250)


def test_a_question_without_a_fallback_offers_no_decision(make_claim, monkeypatch):
    monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": None, "problem": "Unknown"})
    assert review_claim(make_claim())["if_unanswered"] is None


# ------------------------------------------------------------------ through the agent
WRONG = dict(outcome="DENY", reason="STAFF_TICKET", compensation_eur=9999, care_eur=5, officer_reviewed=True, officer_action="edit",
             passengers_compensated=7, letter="Dear friend")


def test_the_models_numbers_are_replaced(run):
    agent, config, _ = run("CLM-26-10484", [call("submit_decision", claim_id="CLM-26-10484", **WRONG)])
    d = recorded_decision("CLM-26-10484")
    assert (d["outcome"], d["reason"], d["compensation_eur"], d["care_eur"]) == ("PAY", "ELIGIBLE_DELAY", 250, 0)
    assert (d["officer_reviewed"], d["officer_action"], d["passengers_compensated"], d["letter"]) == (False, None, 1, None)
    assert agent.get_state(config).values["validated"]["decision"]["compensation_eur"] == 250


def test_the_model_cannot_decide_another_claim(run):
    run("CLM-26-10484", [call("submit_decision", claim_id="CLM-26-10622")])
    assert recorded_decision("CLM-26-10622") is None
    assert recorded_decision("CLM-26-10484")["reason"] == "ELIGIBLE_DELAY"


@pytest.mark.parametrize("turns", [
    [[call("submit_decision", claim_id="CLM-26-10484")] * 2],  # twice at once
    [[call("submit_decision", claim_id="CLM-26-10484")], [call("submit_decision", claim_id="CLM-26-10484")]],  # again later
])
def test_a_second_submission_changes_nothing(run, tmp_path, turns):
    _, _, result = run("CLM-26-10484", *turns)
    assert [p.name for p in (tmp_path / "runs/test/decided").iterdir()] == ["CLM-26-10484.json"]
    answers = [json.loads(m.content) for m in result.value["messages"] if m.type == "tool"]
    assert [a["recorded"] for a in answers] == [True, False][:len(turns)]


def test_a_record_that_is_already_there_is_never_overwritten(run, tmp_path):
    """Not even one that can't be trusted: a person has to look at it."""
    folder = tmp_path / "runs/test/decided"
    folder.mkdir(parents=True)
    planted = '{"claim_id": "CLM-26-10484", "outcome": "DENY"}'
    (folder / "CLM-26-10484.json").write_text(planted, encoding="utf-8")
    with pytest.raises(DamagedRecord):
        run("CLM-26-10484", [call("submit_decision", claim_id="CLM-26-10484")])
    assert (folder / "CLM-26-10484.json").read_text(encoding="utf-8") == planted


def test_an_open_question_is_not_recorded_as_a_decision(run, monkeypatch):
    monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": 180, "problem": None})
    agent, config, result = run("CLM-26-10484", [call("submit_decision", claim_id="CLM-26-10484", **WRONG)])
    assert recorded_decision("CLM-26-10484") is None
    assert "exactly 180" in result.interrupts[0].value["question"]  # the officer is asked first
    assert agent.get_state(config).values["validated"]["status"] == "needs_officer"


def test_alcohol_named_by_the_model_reaches_the_validated_decision(run, monkeypatch):
    seen = []
    real = rules.care
    monkeypatch.setattr("starter.decision.care", lambda case, event, alcohol: seen.append(alcohol) or real(case, event, alcohol))
    run("CLM-26-10610", [call("evaluate_care_eligibility", claim_id="CLM-26-10610", alcohol_items=["Beer"])],
        [call("submit_decision", claim_id="CLM-26-10610")])
    assert seen[-1] == ("Beer",)
    assert recorded_decision("CLM-26-10610") is not None
