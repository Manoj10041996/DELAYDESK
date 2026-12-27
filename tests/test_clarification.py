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

    def say(self, answer, **more):
        self.result = self.agent.invoke(Command(resume={"type": "answer", "approved": True, "answer": answer, **more}), self.config, version="v2")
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


# ------------------------------------------------------------------ the three cases the handbook leaves open (BACKLOG.md, Known risk)
# An officer may settle them, but only with a rule that exists. Every other answer keeps the claim on hold for a mentor.
RULE = "Meals and refreshments in a reasonable relation to the waiting time"  # Article 9


@pytest.fixture
def not_boarded(folder, make_claim, records):
    """205 minutes late, technical fault. The passenger checked in and didn't board, and the record gives no reason."""
    records(lambda case: case.booking["boarding"][0].update(boarded="N"))
    return make_claim()


@pytest.fixture
def changed_flight(folder, make_claim):
    """A real booking: moved to 8 December by choice, but the boarding record says the passenger flew on 1 December (fog, 290 minutes)."""
    return make_claim("W885TR", [("Aisha", "Banerjee")])


@pytest.fixture
def two_delays(folder, monkeypatch, records):
    """Madrid to Delhi with a missed connection: 200 minutes at the first flight earn no care, the long wait for the next one does."""
    def edit(case):
        case.claim["expenses"] = [{"item": "meal"}]
        case._flights["CVR 162", "2026-11-12"] = {**case.flight("CVR 162", "2026-11-12"), "departure_delay_min": 200}
    records(edit)
    monkeypatch.setattr(rules, "care_amount", lambda case, event, delay, alcohol: 20.0 - 5 * len(alcohol))
    return "CLM-26-10550"


@pytest.fixture
def records(monkeypatch):
    from starter.case import Case
    real = Case.__init__

    def use(edit):
        def init(self, *args, **kwargs):
            real(self, *args, **kwargs)
            edit(self)
        monkeypatch.setattr(Case, "__init__", init)
    return use


def on_hold(session):
    status, why = conclude(session.agent, session.config, session.claim_id)
    return (not session.result.interrupts and status == "held" and recorded_decision(session.claim_id) is None
            and not is_authorized(session.claim_id)) and why


@pytest.mark.parametrize("gap, answer", [(gap, answer) for gap in ("not_boarded", "changed_flight", "two_delays") for answer in
                                         ("They were ill", "yes", "no", "EUR 600", "I approve", "", NO_INFO) if (gap, answer) != ("changed_flight", "yes")])
def test_an_answer_without_a_rule_keeps_the_claim_on_hold(request, gap, answer):
    claim = request.getfixturevalue(gap)
    session = Session(claim, ASK, SUBMIT, ASK, SUBMIT)
    question = session.asked["question"]
    why = on_hold(session.say(answer))
    assert why and question in why and answer in why
    assert session.values["answers"][question]["answer"] == answer  # saved word for word, and never asked again


@pytest.mark.parametrize("choice, expected", [
    ("INVOLUNTARY", ("PAY", "ELIGIBLE_DENIED_BOARDING", 250)),
    ("voluntary", ("DENY", "VOLUNTARY_DENIED_BOARDING", 0)),
    ("DOCS", ("DENY", "DENIED_BOARDING_DOCUMENTS", 0)),
    ("GATE_CLOSED", ("DENY", "NOT_PRESENTED", 0)),
])
def test_the_officer_names_the_row_of_section_4_4(not_boarded, choice, expected):
    session = Session(not_boarded, ASK, SUBMIT)
    assert list(session.asked["options"]) == ["INVOLUNTARY", "VOLUNTARY", "DOCS", "GATE_CLOSED"]
    session.say(choice)
    d = recorded_decision(not_boarded)
    assert (d["outcome"], d["reason"], d["compensation_eur"]) == expected and is_authorized(not_boarded)
    assert any("Officer" in fact and choice.upper() in fact for fact in d["evidence"])


def test_a_confirmed_original_flight_is_judged_by_section_4_1_and_still_needs_its_sign_off(changed_flight):
    session = Session(changed_flight, ASK, SUBMIT)
    assert "2026-12-08" in session.asked["question"] and session.asked["yes_no"] is True
    session.say("yes")
    request = session.asked["action_requests"][0]
    assert "A2" in request["description"] and request["args"]["reason"] == "EXTRAORDINARY_WEATHER" and "290 minutes" in request["description"]
    assert recorded_decision(changed_flight) is None and not is_authorized(changed_flight)
    session.agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), session.config, version="v2")
    assert recorded_decision(changed_flight)["officer_action"] == "approve" and is_authorized(changed_flight)


def test_a_change_the_boarding_record_does_not_contradict_offers_no_way_out(folder, make_claim, records):
    """The passenger didn't board the original flight, so confirming it isn't one of the choices."""
    records(lambda case: case.booking["boarding"][0].update(boarded="N"))
    session = Session(make_claim("W885TR", [("Aisha", "Banerjee")]), ASK, SUBMIT)
    assert not session.asked["yes_no"]
    assert on_hold(session.say("yes"))


def test_a_chosen_delay_counts_only_with_a_rule_from_the_approved_documents(two_delays):
    session = Session(two_delays, ASK, SUBMIT)
    assert session.asked["needs_rule"] is True and "200" in session.asked["options"]
    session.say("200", rule=RULE)
    assert "A1" in session.asked["action_requests"][0]["description"]  # EUR 600: the usual sign-off still follows
    assert session.asked["action_requests"][0]["args"]["care_eur"] == 0
    [saved] = session.values["answers"].values()
    assert saved["value"] == "200" and saved["rule"] == RULE and "Article 9" in saved["source"]


@pytest.mark.parametrize("rule", [None, "", "Care", "The first flight always decides about care for every passenger", 7])
def test_a_chosen_delay_without_a_real_rule_is_held(two_delays, rule):
    assert on_hold(Session(two_delays, ASK, SUBMIT, ASK).say("200", rule=rule))


def test_the_care_question_stays_the_same_when_the_model_names_a_drink_later(two_delays):
    """The amounts change with the drinks. The question must not, or the officer would be asked again."""
    drinks = call("evaluate_care_eligibility", claim_id=two_delays, alcohol_items=["Zipfer"])
    session = Session(two_delays, ASK, [drinks], ASK, SUBMIT)
    longest = max(session.asked["options"], key=int)
    session.say(longest, rule=RULE)
    assert "alcoholic" in session.asked["question"]  # a different question
    session.say("yes")
    assert "action_requests" in session.asked and session.asked["action_requests"][0]["args"]["care_eur"] == 15


def test_a_record_whose_rule_left_the_documents_is_no_longer_authorized(two_delays, monkeypatch):
    session = Session(two_delays, ASK, SUBMIT).say("200", rule=RULE)
    session.agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), session.config, version="v2")
    assert is_authorized(two_delays)
    monkeypatch.setattr("starter.decision.cited_section", lambda quote: None)
    assert not is_authorized(two_delays)


def test_the_answer_survives_a_new_process(exactly_180):
    session = Session(SMALL, ASK)
    later = build_agent(Scripted(turns=[[call(SUBMIT, claim_id=SMALL)]], used=[]))
    assert "exactly 180" in later.get_state(session.config).interrupts[0].value["question"]
    later.invoke(Command(resume=OfficerBot().review(SMALL, later.get_state(session.config).interrupts[0].value)), session.config, version="v2")
    assert recorded_decision(SMALL)["compensation_eur"] == 250
