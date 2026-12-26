"""Handbook section 7: care is decided separately from compensation."""
import pytest
from scripted import Unanswered

from starter import rules
from starter.case import Case, Unresolved
from starter.rules import care, compensation, evaluate_care_eligibility

LUNCH = "BISTRO\n----------\nLunch menu    20.00\n----------\nTOTAL EUR 20.00\n"


def meal(name="meal.txt", amount=20.0):
    return [{"type": "meal", "amount": amount, "currency": "EUR", "receipt": name}]


def owed(case, alcohol=()):
    return care(case, compensation(case)["care_event"], alcohol)["care_eur"]


@pytest.fixture
def judge(make_claim, monkeypatch):
    """One passenger, Vienna to Paris (1,035 km), departure delay chosen by the test."""
    def run(departure, arrival=200, expenses=None, receipt=LUNCH, unanswered=(), alcohol=(), **fields):
        monkeypatch.setattr(rules, "arrival_delay", lambda *_: {"arrival_delay_min": arrival, "problem": None})
        case = Unanswered(make_claim(files={"meal.txt": receipt}, expenses=meal() if expenses is None else expenses, **fields), unanswered)
        case._flights["CVR 121", "2026-11-03"] = {**case.flight("CVR 121", "2026-11-03"), "departure_delay_min": departure}
        return owed(case, alcohol)
    return run


@pytest.mark.parametrize("departure, amount", [(119, 0), (120, 12), (239, 12), (240, 20)])
def test_the_two_hour_threshold_and_the_meal_cap(judge, departure, amount):
    assert judge(departure) == amount


def test_care_is_owed_when_compensation_is_not(judge):
    assert judge(150, arrival=100) == 12  # under three hours late at arrival


@pytest.mark.parametrize("claim_id, amount", [
    ("CLM-26-10490", 185),  # fog; decided by hand
    ("CLM-26-10484", 0),  # owed, but nothing was claimed; decided by hand
    ("CLM-26-10586", 198),  # hotel 210 capped at 160, taxi 38
    ("CLM-26-10652", 12),  # 160 minutes late: meals only, capped
])
def test_real_claims(claim_id, amount):
    assert owed(Case(claim_id)) == amount


@pytest.mark.parametrize("minutes, amount", [(239, 0), (240, 25)])
def test_long_haul_needs_four_hours(monkeypatch, minutes, amount):
    """CVR 401, Vienna to Delhi."""
    case = Case("CLM-26-10655")
    case.claim["expenses"] = meal()
    case._flights["CVR 401", "2026-11-11"] = {**case.flight("CVR 401", "2026-11-11"), "departure_delay_min": minutes}
    monkeypatch.setattr(rules, "care_amount", lambda case, event, delay, alcohol: 25.0)
    assert owed(case) == amount


def test_no_receipt_means_no_reimbursement(judge):
    assert judge(300, expenses=meal(name=None)) == 0


def test_an_unreadable_receipt_is_a_question(judge):
    with pytest.raises(Unresolved, match="meal.txt"):
        judge(300, receipt="smudged")


def test_care_that_was_already_paid_is_a_question(judge, monkeypatch):
    row = {"flight_no": "CVR 121", "flight_date": "2026-11-03", "pax_first_name": "Julien", "pax_last_name": "Laurent", "type": "CARE",
           "status": "SETTLED", "amount_eur": 20.0}
    monkeypatch.setattr(rules, "payments", lambda pnr: [row])
    with pytest.raises(Unresolved, match="already paid"):
        judge(300)


def test_an_unknown_departure_delay_is_a_question_only_when_money_depends_on_it(judge):
    with pytest.raises(Unresolved, match="departure"):
        judge(None)
    assert judge(None, expenses=[]) == 0


def test_the_model_can_flag_alcohol_but_not_change_the_amount(judge):
    """A name the word list missed goes to an officer. A name already excluded, or not on the receipt, changes nothing."""
    receipt = "BAR\n----------\nLunch menu    10.00\nOttakringer 0.5l    5.00\n----------\nTOTAL EUR 15.00\n"
    with pytest.raises(Unresolved, match="Ottakringer"):
        judge(300, receipt=receipt, alcohol=["Ottakringer"])
    assert judge(300, receipt=receipt, alcohol=["Champagne"]) == 15


def test_refused_passengers_get_no_care():
    case = Case("CLM-26-10475")  # volunteer
    assert care(case, compensation(case)["care_event"])["care_eur"] == 0


def missed_connection(first_leg_delay):
    """Madrid to Delhi: the onward flight left a day late, so its delay and the first flight's lead to different caps."""
    case = Case("CLM-26-10550")
    case.claim["expenses"] = meal()
    case._flights["CVR 162", "2026-11-12"] = {**case.flight("CVR 162", "2026-11-12"), "departure_delay_min": first_leg_delay}
    return case


def test_a_missed_connection_with_two_possible_answers_is_a_question(monkeypatch):
    """The handbook doesn't say which departure counts."""
    monkeypatch.setattr(rules, "care_amount", lambda case, event, delay, alcohol: 20.0)
    with pytest.raises(Unresolved, match="connection"):
        owed(missed_connection(200))
    assert owed(missed_connection(250)) == 20
    case = missed_connection(200)
    case.claim["expenses"] = []
    assert owed(case) == 0


def test_the_tool_gives_the_care_amount(make_claim):
    answer = evaluate_care_eligibility.invoke({"claim_id": make_claim(files={"meal.txt": LUNCH}, expenses=meal())})
    assert answer["care_eur"] == 12 and answer["care_owed"] is True
