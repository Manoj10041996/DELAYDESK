"""Handbook section 2 in order, with sections 3, 4, 5 and 9. Made-up claims on real bookings; records are altered only when none exists."""
import pytest
from scripted import Unanswered

from starter import rules
from starter.case import Case, Unresolved
from starter.rules import compensation, evaluate_compensation_eligibility, evaluate_disruption_cause

LAURENT = [("Julien", "Laurent")]


@pytest.fixture
def judge(make_claim):
    """Judge a claim on CAMNH3: one passenger, Vienna to Paris, 205 minutes late, technical fault. `edit` alters the records."""
    def run(edit=None, unanswered=(), **fields):
        case = Unanswered(make_claim(**fields), unanswered)
        if edit:
            edit(case)
        return compensation(case)
    return run


def result(verdict):
    return verdict["outcome"], verdict["reason"], verdict["compensation_eur"]


def boarding(**changes):
    return lambda case: case.booking["boarding"][0].update(changes)


def set_delay(monkeypatch, minutes):
    monkeypatch.setattr(rules, "arrival_delay", lambda case, pax_no: {"arrival_delay_min": minutes, "problem": None})


# ------------------------------------------------------------------ real claims
@pytest.mark.parametrize("claim_id, expected", [
    ("CLM-26-10484", ("PAY", "ELIGIBLE_DELAY", 250)),  # decided by hand
    ("CLM-26-10622", ("PAY", "NOT_EXTRAORDINARY_TECHNICAL", 250)),  # decided by hand
    ("CLM-26-10490", ("DENY", "EXTRAORDINARY_WEATHER", 0)),  # decided by hand; care is added separately
    ("CLM-26-10442", ("DENY", "TIME_LIMIT_EXPIRED", 0)),  # a 2023 flight; its booking is gone too, but step 1 comes first
    ("CLM-26-10454", ("NEED_INFO", "BOOKING_NOT_FOUND", 0)),
    ("CLM-26-10571", ("NEED_INFO", "MISSING_POA", 0)),
    ("CLM-26-10457", ("DENY", "STAFF_TICKET", 0)),
    ("CLM-26-10487", ("DENY", "ALREADY_PAID", 0)),
    ("CLM-26-10481", ("DENY", "OPERATED_BY_PARTNER", 0)),
    ("CLM-26-10643", ("DENY", "NOT_IN_SCOPE", 0)),
    ("CLM-26-10604", ("DENY", "NOT_ON_FLIGHT", 0)),
    ("CLM-26-10631", ("DENY", "NOT_PRESENTED", 0)),
    ("CLM-26-10475", ("DENY", "VOLUNTARY_DENIED_BOARDING", 0)),
    ("CLM-26-10535", ("DENY", "DELAY_UNDER_3H", 0)),  # 179 minutes
    ("CLM-26-10526", ("DENY", "SEPARATE_BOOKINGS", 0)),  # BACKLOG.md, assumption 1
    ("CLM-26-10664", ("DENY", "CANCELLATION_NOTICE_14D", 0)),
    ("CLM-26-10553", ("PAY", "REDUCED_50_REROUTE", 125)),  # 2 days' notice and only 70 minutes late, but it left 125 minutes early
    ("CLM-26-10577", ("DENY", "REROUTE_WITHIN_LIMITS", 0)),  # same-day notice, 95 minutes late
    ("CLM-26-10682", ("DENY", "REROUTE_WITHIN_LIMITS", 0)),  # 10 days' notice, 150 minutes later
    ("CLM-26-10589", ("PAY", "ELIGIBLE_CANCELLATION", 250)),  # took a refund, which is not compensation
    ("CLM-26-10550", ("PAY", "ELIGIBLE_DELAY", 600)),  # Madrid to Delhi, missed connection
    ("CLM-26-10640", ("PAY", "ELIGIBLE_DENIED_BOARDING", 250)),
    ("CLM-26-10655", ("PAY", "REDUCED_50_LONGHAUL_3_4H", 300)),
    ("CLM-26-10688", ("PAY", "ELIGIBLE_DELAY", 1000)),  # four passengers
    ("CLM-26-10676", ("PAY", "ELIGIBLE_DELAY", 400)),
    ("CLM-26-10568", ("DENY", "EXTRAORDINARY_KNOCK_ON", 0)),
])
def test_real_claims(claim_id, expected):
    assert result(compensation(Case(claim_id))) == expected


# ------------------------------------------------------------------ the order of section 2
def test_the_time_limit_uses_the_booked_flight_not_the_date_on_the_form(judge):
    assert judge(flight_date="2020-11-03")["outcome"] == "PAY"


@pytest.mark.parametrize("received, reason", [("2029-11-03T23:00:00Z", "ELIGIBLE_DELAY"), ("2029-11-04T00:00:00Z", "TIME_LIMIT_EXPIRED")])
def test_three_years_to_the_day(judge, received, reason):
    assert judge(received_utc=received)["reason"] == reason


def test_an_expired_claim_is_refused_before_anything_else(judge):
    assert judge(pnr="ZZZZZZ", flight_date="2020-11-03", agency={"name": "X"})["reason"] == "TIME_LIMIT_EXPIRED"


def test_a_staff_ticket_is_refused_before_a_past_payment(judge, monkeypatch):
    monkeypatch.setattr(rules, "payments", lambda pnr: [payment()])
    assert judge(lambda case: case.booking["booking"].update(ticket_type="STAFF_ID90"))["reason"] == "STAFF_TICKET"


def payment(**changes):
    return {"flight_no": "CVR 121", "flight_date": "2026-11-03", "pax_first_name": "Julien", "pax_last_name": "Laurent",
            "type": "EU261_COMP", "status": "SETTLED", "amount_eur": 250.0, **changes}


@pytest.mark.parametrize("changes, reason", [
    ({}, "ALREADY_PAID"),
    ({"status": "RETURNED"}, "ELIGIBLE_DELAY"),
    ({"type": "GOODWILL"}, "ELIGIBLE_DELAY"),
    ({"flight_date": "2026-10-01"}, "ELIGIBLE_DELAY"),
])
def test_only_settled_compensation_for_this_flight_counts(judge, monkeypatch, changes, reason):
    monkeypatch.setattr(rules, "payments", lambda pnr: [payment(**changes)])
    assert judge()["reason"] == reason


@pytest.mark.parametrize("changes", [{"status": "PENDING"}, {"pax_first_name": "Ana", "pax_last_name": "Stranger"}])
def test_an_unclear_payment_is_a_question(judge, monkeypatch, changes):
    monkeypatch.setattr(rules, "payments", lambda pnr: [payment(**changes)])
    with pytest.raises(Unresolved) as doubt:
        judge()
    assert not doubt.value.has_fallback


# ------------------------------------------------------------------ was the passenger on the flight?
@pytest.mark.parametrize("record, reason", [
    (dict(boarded="N", checked_in_utc=None), "NOT_ON_FLIGHT"),
    (dict(boarded="N", denied_boarding="VOLUNTARY"), "VOLUNTARY_DENIED_BOARDING"),
    (dict(boarded="N", denied_boarding="DOCS"), "DENIED_BOARDING_DOCUMENTS"),
    (dict(boarded="N", note="Arrived at gate 08:08Z, gate closed 08:00Z"), "NOT_PRESENTED"),
])
def test_passengers_who_did_not_board(judge, record, reason):
    assert result(judge(boarding(**record))) == ("DENY", reason, 0)


@pytest.mark.parametrize("record", [
    dict(boarded="N"),  # checked in, didn't board, nothing says why: the handbook has no rule
    dict(boarded="-"),  # "flight cancelled", but the flight operated
    dict(boarded="N", note="Misconnected, inbound late; rebooked"),  # but there is no connection
])
def test_unexplained_boarding_records_are_a_question(judge, record):
    with pytest.raises(Unresolved):
        judge(boarding(**record))


def test_a_missing_boarding_record_is_a_question(judge):
    with pytest.raises(Unresolved):
        judge(lambda case: case.booking["boarding"].clear())


def test_involuntary_denied_boarding_without_a_replacement_pays_in_full(judge):
    assert result(judge(boarding(boarded="N", denied_boarding="INVOLUNTARY"))) == ("PAY", "ELIGIBLE_DENIED_BOARDING", 250)


# ------------------------------------------------------------------ delay
@pytest.mark.parametrize("minutes, expected", [
    (179, ("DENY", "DELAY_UNDER_3H", 0)), (181, ("PAY", "ELIGIBLE_DELAY", 250)), (-5, ("DENY", "DELAY_UNDER_3H", 0))])
def test_the_three_hour_line(judge, monkeypatch, minutes, expected):
    set_delay(monkeypatch, minutes)
    assert result(judge()) == expected


def test_exactly_three_hours_asks_first_and_pays_without_an_answer(judge, monkeypatch):
    set_delay(monkeypatch, 180)
    with pytest.raises(Unresolved, match="exactly 180") as doubt:
        judge()
    assert result(judge(unanswered=[doubt.value.topic])) == ("PAY", "ELIGIBLE_DELAY", 250)


@pytest.mark.parametrize("minutes, amount, reason", [(239, 300, "REDUCED_50_LONGHAUL_3_4H"), (240, 600, "ELIGIBLE_DELAY")])
def test_the_long_haul_reduction_ends_at_four_hours(monkeypatch, minutes, amount, reason):
    set_delay(monkeypatch, minutes)
    assert result(compensation(Case("CLM-26-10655"))) == ("PAY", reason, amount)


def test_a_failed_defence_names_the_reason_even_when_the_amount_is_reduced(monkeypatch):
    """BACKLOG.md, assumption 7."""
    monkeypatch.setattr(rules, "disruption_cause", lambda *_: {"extraordinary": False, "reason": "NOT_EXTRAORDINARY_TECHNICAL"})
    assert result(compensation(Case("CLM-26-10655"))) == ("PAY", "NOT_EXTRAORDINARY_TECHNICAL", 300)


def test_an_unmeasurable_delay_is_a_question(judge, monkeypatch):
    monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": None, "problem": "No door opening time is recorded"})
    with pytest.raises(Unresolved, match="No door opening"):
        judge()


def test_passengers_with_different_results_are_a_question(monkeypatch):
    monkeypatch.setattr(rules, "arrival_delay", lambda case, pax_no: {"arrival_delay_min": 262 if pax_no == 1 else 100, "problem": None})
    with pytest.raises(Unresolved, match="different results") as doubt:
        compensation(Case("CLM-26-10508"))
    verdict = compensation(Unanswered("CLM-26-10508", [doubt.value.topic]))
    assert result(verdict) == ("PAY", "ELIGIBLE_DELAY", 600) and verdict["passengers_compensated"] == 1


# ------------------------------------------------------------------ cancellation
@pytest.fixture
def cancelled(monkeypatch):
    """CLM-26-10553 (cancelled flight, technical) with a chosen notice period and replacement."""
    def run(notice_min, early, late, **changes):
        monkeypatch.setattr(rules, "notice_minutes", lambda *_: notice_min)
        monkeypatch.setattr(rules, "replacement", lambda *_: {
            "flight": "CVR 309 2026-11-19", "departed_early_min": early, "arrived_late_min": late, "same_destination": True, **changes})
        return compensation(Case("CLM-26-10553"))
    return run


DAY = 24 * 60


@pytest.mark.parametrize("notice, early, late, reason", [
    (14 * DAY, 0, 5000, "CANCELLATION_NOTICE_14D"),
    (14 * DAY - 1, 0, 5000, "ELIGIBLE_CANCELLATION"),
    (7 * DAY, 120, 240, "REROUTE_WITHIN_LIMITS"),
    (7 * DAY, 121, 0, "REDUCED_50_REROUTE"),
    (7 * DAY, 0, 241, "ELIGIBLE_CANCELLATION"),
    (7 * DAY - 1, 60, 119, "REROUTE_WITHIN_LIMITS"),
    (7 * DAY - 1, 61, 0, "REDUCED_50_REROUTE"),
    (7 * DAY - 1, 0, 120, "REDUCED_50_REROUTE"),  # not within the limit of "less than 2 hours", but within the reduction's 2 hours
    (7 * DAY - 1, 0, 121, "ELIGIBLE_CANCELLATION"),
])
def test_notice_and_replacement_limits(cancelled, notice, early, late, reason):
    assert cancelled(notice, early, late)["reason"] == reason


def test_a_replacement_to_another_city_only_matters_when_its_times_would(cancelled):
    assert cancelled(9 * DAY, 0, 1500, same_destination=False)["reason"] == "ELIGIBLE_CANCELLATION"
    with pytest.raises(Unresolved, match="different destination"):
        cancelled(9 * DAY, 0, 100, same_destination=False)


def test_a_cancellation_without_a_notice_on_file_is_a_question(cancelled):
    with pytest.raises(Unresolved, match="notice"):
        cancelled(None, 0, 0)


# ------------------------------------------------------------------ operating carrier, tools
def test_a_flight_without_an_operations_record_is_a_question(judge):
    with pytest.raises(Unresolved, match="no operations record"):
        judge(lambda case: case.segments[0].update(dep_date="2024-12-30"))


def test_the_tools_report_a_question_instead_of_a_decision(make_claim, monkeypatch):
    set_delay(monkeypatch, 180)
    answer = evaluate_compensation_eligibility.invoke({"claim_id": make_claim()})
    assert answer["needs_officer"] is True and "outcome" not in answer


def test_the_cause_tool_finds_the_flight_itself(make_claim):
    assert evaluate_disruption_cause.invoke({"claim_id": make_claim()})["flight"] == "CVR 121 2026-11-03"
    assert evaluate_disruption_cause.invoke({"claim_id": "CLM-26-10484"})["error"]  # not in the temporary inbox


def test_a_missed_connection_is_judged_on_the_flight_that_caused_it():
    assert evaluate_disruption_cause.invoke({"claim_id": "CLM-26-10550"})["flight"] == "CVR 162 2026-11-12"


def test_no_cause_is_judged_when_nothing_was_disrupted():
    answer = evaluate_disruption_cause.invoke({"claim_id": "CLM-26-10631"})
    assert answer["flight"] is None and answer["why"]
