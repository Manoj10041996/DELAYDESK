"""MK-24: ask_officer. One question at a time, taken from the rules; the answer is saved, used everywhere and never asked for again."""
import json

import pytest
from langgraph.types import Command
from scripted import Scripted, call

from corvia import services
from harness.officer_bot import NO_INFO, OfficerBot
from starter import cause, rules
from starter.agent import build_agent
from starter.decision import conclude, is_authorized, recorded_decision, yes_or_no

SMALL, BIG, ALSO = "CLM-26-10484", "CLM-26-10688", "CLM-26-10622"
ASK, SUBMIT = "ask_officer", "submit_decision"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ROOT", str(tmp_path))
    monkeypatch.setenv("DELAYDESK_RUN", "test")
    return tmp_path / "runs/test"


@pytest.fixture
def exactly_180(monkeypatch, folder):
    monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": 180, "problem": None})


class Session:
    def __init__(self, claim_id, *names):
        self.claim_id, self.config = claim_id, {"configurable": {"thread_id": claim_id}, "recursion_limit": 260}
        self.model = Scripted(turns=[[call(n, claim_id=claim_id)] if isinstance(n, str) else n for n in names], used=[])
        self.agent = build_agent(self.model)
        self.result = self.agent.invoke({"messages": [("user", "Decide")], "claim_id": claim_id}, self.config, version="v2")

    @property
    def asked(self):
        return self.result.interrupts[0].value

    def say(self, answer):
        self.result = self.agent.invoke(Command(resume={"type": "answer", "approved": True, "answer": answer}), self.config, version="v2")
        return self

    @property
    def values(self):
        return self.agent.get_state(self.config).values

    def tool_results(self, name):
        return [json.loads(m.content) for m in self.values["messages"] if m.type == "tool" and m.name == name]


@pytest.mark.parametrize("text, value", [("yes", True), ("Yes.", True), (" NO ", False), ("y", True), ("n", False), (NO_INFO, None), ("", None), ("Yes, but only for one of them", None),
                                         ("not sure", None), ("205 minutes", None), (None, None), (True, None), ({"answer": "yes"}, None)])
def test_only_a_plain_yes_or_no_counts(text, value):
    assert yes_or_no(text) is value


def test_without_an_open_question_nobody_is_disturbed(folder):
    session = Session(SMALL, ASK, SUBMIT)
    assert not session.result.interrupts and session.tool_results(ASK)[0]["question"] is None
    assert recorded_decision(SMALL)["compensation_eur"] == 250


def test_the_question_comes_from_the_rules_not_from_the_model(exactly_180):
    session = Session(SMALL, [call(ASK, claim_id=SMALL, question="May I pay EUR 9,999?")])
    assert "exactly 180" in session.asked["question"] and "9,999" not in str(session.asked)
    assert session.asked["type"] == "question" and session.asked["yes_no"] is True


@pytest.mark.parametrize("answer, outcome", [("yes", ("PAY", 250)), (NO_INFO, ("PAY", 250)), ("It was close", ("PAY", 250))])
def test_exactly_180_minutes(exactly_180, answer, outcome):
    """Assumption 5: pay when the officer has nothing to add."""
    session = Session(SMALL, ASK, SUBMIT).say(answer)
    d = recorded_decision(SMALL)
    assert not session.result.interrupts and (d["outcome"], d["compensation_eur"]) == outcome
    assert d["officer_reviewed"] is False and is_authorized(SMALL)  # an answer isn't a sign-off
    assert any("Officer" in fact for fact in d["evidence"])


def test_a_no_at_exactly_180_minutes_has_no_reason_code_so_the_claim_is_held(exactly_180):
    session = Session(SMALL, ASK, SUBMIT).say("no")
    assert recorded_decision(SMALL) is None and conclude(session.agent, session.config, SMALL)[0] == "held"


def test_a_submission_with_an_open_question_asks_first(exactly_180):
    """The model may forget ask_officer. The question still reaches the officer."""
    session = Session(SMALL, SUBMIT, SUBMIT)
    assert "exactly 180" in session.asked["question"]
    assert session.say(NO_INFO).result.interrupts == () or not session.result.interrupts
    assert recorded_decision(SMALL)["outcome"] == "PAY"


def test_the_same_question_is_never_asked_twice(exactly_180):
    session = Session(SMALL, ASK, ASK, "evaluate_compensation_eligibility", ASK, SUBMIT).say(NO_INFO)
    assert not session.result.interrupts and recorded_decision(SMALL)
    [checked] = session.tool_results("evaluate_compensation_eligibility")
    assert checked["compensation_eur"] == 250 and "needs_officer" not in checked  # the rule checks know the answer too


def test_two_calls_at_once_are_one_question(exactly_180):
    session = Session(SMALL, [call(ASK, claim_id=SMALL), call(ASK, claim_id=SMALL), call(SUBMIT, claim_id=SMALL)], SUBMIT)
    assert len(session.result.interrupts) == 1
    session.say("yes")
    assert not session.result.interrupts and recorded_decision(SMALL)


def test_an_answer_for_this_claim_does_not_leak_into_another(exactly_180):
    session = Session(SMALL, ASK, [call("evaluate_compensation_eligibility", claim_id=ALSO)]).say("yes")
    assert session.tool_results("evaluate_compensation_eligibility")[0]["needs_officer"] is True


def test_sign_off_still_applies_after_an_answer(folder, monkeypatch):
    monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": 180, "problem": None})
    session = Session(BIG, ASK, SUBMIT).say("yes")
    request = session.asked["action_requests"][0]
    assert "A1" in request["description"] and recorded_decision(BIG) is None
    session.agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), session.config, version="v2")
    assert recorded_decision(BIG)["officer_action"] == "approve" and is_authorized(BIG)


def test_a_yes_to_missing_evidence_refuses_compensation_and_needs_a_sign_off(folder, monkeypatch):
    """CLM-26-10583: fog. With the weather sources silent, the officer is asked for other proof."""
    monkeypatch.setattr(cause, "check_atfm", type("T", (), {"invoke": staticmethod(lambda _: {"regulations": [], "feed_covers_window": False})}))
    monkeypatch.setattr(cause, "get_metar", type("T", (), {"invoke": staticmethod(lambda _: {"airports": []})}))
    session = Session("CLM-26-10583", ASK, SUBMIT)
    assert "other proof" in session.asked["question"]
    session.say("yes")
    assert "A2" in session.asked["action_requests"][0]["description"]
    assert session.asked["action_requests"][0]["args"]["reason"] == "EXTRAORDINARY_WEATHER"


def test_a_no_to_missing_evidence_means_the_defence_fails(folder, monkeypatch):
    monkeypatch.setattr(cause, "check_atfm", type("T", (), {"invoke": staticmethod(lambda _: {"regulations": [], "feed_covers_window": False})}))
    monkeypatch.setattr(cause, "get_metar", type("T", (), {"invoke": staticmethod(lambda _: {"airports": []})}))
    Session("CLM-26-10583", ASK, SUBMIT).say("no")
    assert recorded_decision("CLM-26-10583")["outcome"] == "PAY"


def test_a_second_different_question_is_asked(folder, monkeypatch, make_claim):
    monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": 180, "problem": None})
    claim = make_claim(payout={"method": "SEPA", "account_holder": "Ana Stranger", "iban": "DE89370400440532013000"})
    session = Session(claim, ASK, SUBMIT, SUBMIT).say("yes")
    assert "Ana Stranger" in session.asked["question"]
    session.say("yes")
    assert recorded_decision(claim)["compensation_eur"] == 250


@pytest.mark.parametrize("answer", ["They were ill", "yes", "no", NO_INFO])
@pytest.mark.parametrize("gap", ["not boarded, no reason", "voluntary flight change", "care after a missed connection"])
def test_the_three_open_handbook_cases_stay_on_hold(folder, monkeypatch, gap, answer):
    """BACKLOG.md, Known risk: no rule may be invented for them, whatever the officer types."""
    def unclear(case, *_):
        case.ask({"not boarded, no reason": "boarding_record", "voluntary flight change": "arrival_delay"}.get(gap, "care_connection"), f"{gap}?")
    if gap == "care after a missed connection":
        monkeypatch.setattr("starter.decision.care", unclear)
    else:
        monkeypatch.setattr(rules, "passenger_result", unclear)
    session = Session(SMALL, ASK, SUBMIT, SUBMIT).say(answer)
    status, why = conclude(session.agent, session.config, SMALL)
    assert not session.result.interrupts and status == "held" and gap in why and answer in why
    assert recorded_decision(SMALL) is None and not is_authorized(SMALL) and not (folder / "decisions.jsonl").exists()
    assert session.values["answers"][f"{gap}?"]["answer"] == answer  # saved, word for word


def test_the_real_boarding_question_is_one_of_those(folder, make_claim):
    from starter.case import Case, Unresolved
    case = Case(make_claim(), {})
    case.booking["boarding"][0].update(boarded="N", denied_boarding="NONE", note=None, checked_in_utc="2026-11-03T05:00:00Z")
    with pytest.raises(Unresolved) as doubt:
        rules.passenger_event(case, 1)
    assert not doubt.value.has_fallback and not doubt.value.yes_no


def test_the_answer_survives_a_new_process(exactly_180):
    session = Session(SMALL, ASK)
    later = build_agent(Scripted(turns=[[call(SUBMIT, claim_id=SMALL)]], used=[]))
    assert "exactly 180" in later.get_state(session.config).interrupts[0].value["question"]
    later.invoke(Command(resume=OfficerBot().review(SMALL, later.get_state(session.config).interrupts[0].value)), session.config, version="v2")
    assert recorded_decision(SMALL)["compensation_eur"] == 250
