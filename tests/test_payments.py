"""Epic 5, idempotent payments: an authorized decision is paid once per passenger and type, and every doubt stops the money."""
import json

import pytest

from corvia import services
from starter import actions, rules
from starter.actions import complete_claim
from starter.decision import is_authorized, review_claim
from starter.recorder import holds
from starter.sources import load_claim

FOUR, TWO, ONE = "CLM-26-10688", "CLM-26-10508", "CLM-26-10484"  # 4 x EUR 250, 2 x EUR 600, 1 x EUR 250
SHARED_CARE, FOG_CARE, BOTH = "CLM-26-10607", "CLM-26-10490", "CLM-26-10547"  # care for two, care for one, EUR 600 and EUR 25


@pytest.fixture
def ledger(run_folder):
    def rows():
        path = run_folder / "ledger.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    return rows


def paid(ledger):
    return [(r["passenger"], r["kind"], r["amount_eur"]) for r in ledger()]


def give(monkeypatch, *amounts):
    """Fake what each passenger is owed. Amounts by passenger number, starting at 1."""
    monkeypatch.setattr(rules, "passenger_result", lambda case, n: {
        "amount": amounts[n - 1], "reason": "ELIGIBLE_DELAY" if amounts[n - 1] else "DELAY_UNDER_3H", "event": {"kind": "delay"}, "care": False, "late": 200})


# ------------------------------------------------------------------ who gets what
@pytest.mark.parametrize("claim_id, expected", [
    (ONE, [("COMPENSATION", 250)]),
    (TWO, [("COMPENSATION", 600)] * 2),
    (FOUR, [("COMPENSATION", 250)] * 4),
    (BOTH, [("COMPENSATION", 600), ("CARE", 25)]),
    (FOG_CARE, [("CARE", 185)]),
    (SHARED_CARE, [("CARE", 19)]),  # two passengers share one receipt: paid once
])
def test_one_payment_per_passenger_and_type(decided, ledger, claim_id, expected):
    assert complete_claim(decided(claim_id)) is None
    rows = ledger()
    assert [(r["kind"], r["amount_eur"]) for r in rows] == expected
    assert len({r["idempotency_key"] for r in rows}) == len({(r["passenger"], r["kind"]) for r in rows}) == len(rows)


@pytest.mark.parametrize("claim_id", ["CLM-26-10535", "CLM-26-10448", "CLM-26-10427", "CLM-26-10571", "CLM-26-10442"])
def test_a_refusal_or_an_open_claim_pays_nothing(decided, ledger, claim_id):
    assert complete_claim(decided(claim_id)) is None
    assert ledger() == []


def test_calling_it_again_moves_no_money(decided, ledger):
    decided(FOUR)
    assert [complete_claim(FOUR) for _ in range(3)] == [None] * 3 and len(ledger()) == 4


def test_the_payment_service_moves_no_money_for_a_key_it_already_has(run_folder, ledger):
    """The promise a retry depends on. The service compares only the key, so complete_claim() has to compare the amounts itself."""
    payout = load_claim(ONE)["payout"]
    first = services.send_payment(ONE, "A", "COMPENSATION", 250, payout, idempotency_key="k")
    for amount in (250, 600):
        assert services.send_payment(ONE, "A", "COMPENSATION", amount, payout, idempotency_key="k") == {**first, "duplicate_request": True}
    assert ledger() == [first]
    services.send_payment(ONE, "A", "COMPENSATION", 250, payout, idempotency_key="other")
    assert len(ledger()) == 2


def test_run_folders_know_nothing_of_each_other(decided, ledger, run_folder, monkeypatch):
    """The limit of the protection: a key counts only inside its own run folder, so a claim run in two folders is paid in both."""
    assert complete_claim(decided(ONE)) is None
    monkeypatch.setenv("DELAYDESK_RUN", "second")
    assert complete_claim(decided(ONE)) is None
    second = [json.loads(line) for line in (run_folder.parent / "second/ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(ledger()) == len(second) == 1
    assert ledger()[0]["idempotency_key"] == second[0]["idempotency_key"] and ledger()[0]["payment_id"] != second[0]["payment_id"]


def test_two_passengers_with_the_same_name_are_both_paid(decided, ledger, make_claim, monkeypatch):
    give(monkeypatch, 250, 250)
    names = [("Petra", "Kovač")] * 2
    assert complete_claim(decided(make_claim(pnr="24N56N", names=names))) is None
    assert [r["passenger"] for r in ledger()] == ["Petra Kovač (passenger 1)", "Petra Kovač (passenger 2)"]
    assert len({r["idempotency_key"] for r in ledger()}) == 2


def test_different_amounts_go_to_the_right_passengers(decided, ledger, monkeypatch):
    give(monkeypatch, 0, 600)
    question = rules_question(TWO)
    assert complete_claim(decided(TWO, answers={question: True})) is None
    assert paid(ledger) == [("Emily Clarke", "COMPENSATION", 600)]


def rules_question(claim_id):
    return review_claim(claim_id)["question"]


# ------------------------------------------------------------------ an officer's edit
@pytest.mark.parametrize("claim_id, edit, expected", [
    (ONE, {"compensation_eur": 199.99}, [199.99]),  # one claimant: only one way
    (FOUR, {"compensation_eur": 800.0}, [200] * 4),
    (FOUR, {"compensation_eur": 1000.0, "care_eur": 40.0}, [250] * 4 + [40]),
    (FOUR, {"reason": "NOT_EXTRAORDINARY_TECHNICAL"}, [250] * 4),
    ("CLM-26-10535", {"outcome": "PAY", "reason": "ELIGIBLE_DELAY", "compensation_eur": 250.0, "passengers_compensated": 1}, [250]),
])
def test_a_clear_edit_is_paid(decided, ledger, claim_id, edit, expected):
    assert complete_claim(decided(claim_id, **edit)) is None
    assert [r["amount_eur"] for r in ledger()] == expected


@pytest.mark.parametrize("edit, why", [
    ({"compensation_eur": 750.0, "passengers_compensated": 3}, "not which ones"),
    ({"passengers_compensated": 3}, "not which ones"),
    ({"compensation_eur": 1000.01}, "divided equally"),
])
def test_an_unclear_edit_is_held(decided, ledger, edit, why):
    decided(FOUR, **edit)
    assert why in complete_claim(FOUR) and why in holds()[FOUR]
    assert ledger() == [] and is_authorized(FOUR)  # the officer's decision stays as it is


@pytest.mark.parametrize("amounts, edit, why", [
    ((600, 300), {"compensation_eur": 800.0}, "different amounts"),  # both are paid, but the edit doesn't say how to divide it
    ((0, 600), {"compensation_eur": 500.0}, "not which ones"),
    ((0, 600), {"compensation_eur": 1200.0, "passengers_compensated": 2}, "different amounts"),
])
def test_an_edit_of_different_amounts_is_held(decided, ledger, monkeypatch, amounts, edit, why):
    give(monkeypatch, *amounts)
    decided(TWO, answers={rules_question(TWO): True}, **edit)
    assert why in complete_claim(TWO) and ledger() == []


@pytest.mark.parametrize("claim_id, why", [
    ("CLM-26-10427", "IBAN"), ("CLM-26-10571", "power of attorney"), ("CLM-26-10454", "doesn't exist"), ("CLM-26-10487", "already received"),
])
def test_an_edit_cannot_pay_past_the_payout_checks(decided, ledger, claim_id, why):
    decided(claim_id, outcome="PAY", reason="ELIGIBLE_DELAY", compensation_eur=250.0, passengers_compensated=1)
    assert why in complete_claim(claim_id) and claim_id in holds() and ledger() == []


# ------------------------------------------------------------------ authorization
def test_nothing_is_paid_without_a_decision(run_folder, ledger):
    assert "no recorded decision" in complete_claim(ONE) and ledger() == []


@pytest.mark.parametrize("before", ["the first payment", "the third payment"])
def test_records_that_change_stop_the_money_at_once(decided, ledger, monkeypatch, before):
    """The sign-off is checked again before every single payment."""
    decided(FOUR)
    real, calls = actions.authorization_problem, []

    def check(claim_id):
        calls.append(claim_id)
        return "the records have changed" if len(calls) >= (1 if "first" in before else 4) else real(claim_id)
    monkeypatch.setattr(actions, "authorization_problem", check)
    assert "Not authorized" in complete_claim(FOUR)
    assert len(ledger()) == (0 if "first" in before else 2) and FOUR in holds()
    monkeypatch.setattr(actions, "authorization_problem", real)  # the records are right again: only the rest is paid
    assert complete_claim(FOUR) is None and len(ledger()) == 4 and holds() == {}


def test_a_damaged_decision_is_not_paid(decided, run_folder, ledger):
    decided(ONE)
    path = run_folder / f"decided/{ONE}.json"
    path.write_text(path.read_text(encoding="utf-8").replace("250.0", "950.0"), encoding="utf-8")
    assert "damaged" in complete_claim(ONE) and ledger() == []


# ------------------------------------------------------------------ what the ledger already says
def pay_first(claim_id, **changes):
    """What an earlier process left in the ledger."""
    payment = {"passenger": "Sofia Rossi", "kind": "COMPENSATION", "amount_eur": 250.0, "idempotency_key": "x", **changes}
    services.send_payment(claim_id, payment["passenger"], payment["kind"], payment["amount_eur"], changes.get("payout") or load_claim(claim_id)["payout"],
                          idempotency_key=payment["idempotency_key"])


@pytest.fixture
def one(decided):
    return decided(ONE)


def planned(claim_id):
    claim = load_claim(claim_id)
    name = f"{claim['passengers'][0]['first_name']} {claim['passengers'][0]['last_name']}"
    return {"passenger": name, "idempotency_key": f"{claim_id}|{claim['booking_reference']}|1|COMPENSATION"}


def test_a_payment_that_is_already_there_is_accepted(one, ledger):
    pay_first(ONE, **planned(ONE))
    assert complete_claim(ONE) is None and len(ledger()) == 1


@pytest.mark.parametrize("difference", [
    {"amount_eur": 400.0}, {"kind": "CARE"}, {"passenger": "Someone Else"}, {"payout": {"method": "SEPA", "iban": "DE00000000000000009999"}},
])
def test_the_same_key_with_other_details_is_held(one, ledger, difference):
    """The service would hand back the earlier payment without a word (.claude/rules/decision-flow.md)."""
    pay_first(ONE, **{**planned(ONE), **difference})
    assert "already has" in complete_claim(ONE) and len(ledger()) == 1 and ONE in holds()


@pytest.mark.parametrize("key", [None, "some other key"])
def test_a_payment_the_decision_does_not_explain_is_held(one, ledger, key):
    pay_first(ONE, **{**planned(ONE), "idempotency_key": key})
    assert "doesn't explain" in complete_claim(ONE) and len(ledger()) == 1


def test_a_second_claim_for_the_same_passenger_is_not_paid_again(decided, ledger, make_claim):
    first, second = make_claim(), make_claim(claim_id="TEST-2")
    assert complete_claim(decided(first)) is None
    assert "already paid COMPENSATION for this booking under claim TEST-1" in complete_claim(decided(second))
    assert len(ledger()) == 1


@pytest.mark.parametrize("damage", ['{"claim_id": "CLM', "not json\n", "[]\n", '{"claim_id": 5}\n', "\n"])
def test_a_damaged_ledger_stops_every_payment(one, run_folder, damage):
    """The row that can't be read could be this payment."""
    (run_folder / "ledger.jsonl").write_text(damage, encoding="utf-8")
    assert "ledger.jsonl is damaged" in complete_claim(ONE)
    assert (run_folder / "ledger.jsonl").read_text(encoding="utf-8") == damage


def test_a_confirmed_payment_that_disappears_is_not_repeated(one, run_folder, ledger, monkeypatch):
    monkeypatch.setattr(actions, "now", lambda: 1 / 0)  # stop after the payment was confirmed, before the claim is complete
    assert "ZeroDivisionError" in complete_claim(ONE) and len(ledger()) == 1
    (run_folder / "ledger.jsonl").unlink()
    assert "no longer shows it" in complete_claim(ONE) and ledger() == []


def test_a_payment_the_service_loses_is_held(one, monkeypatch, ledger):
    monkeypatch.setattr(services, "send_payment", lambda *_, **__: {"payment_id": "PAY-1"})
    assert "ledger doesn't show it" in complete_claim(ONE) and ledger() == []


def test_new_bank_details_after_the_payments_were_prepared_are_held(decided, ledger, make_claim, monkeypatch):
    decided(make_claim())
    monkeypatch.setattr(services, "send_payment", lambda *_, **__: 1 / 0)
    complete_claim("TEST-1")
    make_claim(payout={"method": "SEPA", "account_holder": "Julien Laurent", "iban": "FR1420041010050500013M02606"})
    assert "bank details changed" in complete_claim("TEST-1") and ledger() == []


# ------------------------------------------------------------------ the lock
@pytest.mark.parametrize("name", ["test", "./test", "other/../test"])
def test_the_lock_covers_the_ledger_whatever_the_run_is_called(one, run_folder, ledger, monkeypatch, name):
    monkeypatch.setattr(actions, "LOCK_WAIT_SECONDS", 0.2)
    (run_folder.parent / "other").mkdir()
    with actions._exclusive():
        monkeypatch.setenv("DELAYDESK_RUN", name)
        assert "another process" in complete_claim(ONE) and ledger() == []
        assert holds() == {}  # busy is not a doubt about the claim
    assert complete_claim(ONE) is None and len(ledger()) == 1
