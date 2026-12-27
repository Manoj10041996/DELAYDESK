"""Epic 5, decision letters: the right template for every reason, only figures the records support, no invented recipient, one letter."""
import json
import re
from typing import get_args

import pytest

from corvia import services
from corvia.schema import Reason
from starter import actions, rules
from starter.actions import complete_claim
from starter.case import Case
from starter.decision import review_claim
from starter.letters import ONLY_ENGLISH, compose, recipient
from starter.recorder import holds, load_actions

FOUR, ONE, FOG = "CLM-26-10688", "CLM-26-10484", "CLM-26-10490"
AGENCY, STRANGER, GONE = "CLM-26-10571", "CLM-26-10454", "CLM-26-10442"  # no power of attorney, unknown booking, booking no longer there
NEED_INFO = ("MISSING_POA", "BOOKING_NOT_FOUND", "INVALID_BANK_DETAILS")


def outcome_of(reason):
    if reason in NEED_INFO:
        return "NEED_INFO"
    return "PAY" if reason.startswith(("ELIGIBLE", "REDUCED", "NOT_EXTRAORDINARY")) else "DENY"


def write(claim_id, reason, owed=(), amounts=(250.0,), care=0.0, outcome=None):
    outcome = outcome or outcome_of(reason)
    paid = [{"pax_no": n, "passenger": f"Person {n}", "kind": "COMPENSATION", "amount_eur": a} for n, a in enumerate(amounts, 1) if a] if outcome == "PAY" else []
    if care:
        paid.append({"pax_no": 1, "passenger": "Person 1", "kind": "CARE", "amount_eur": care})
    decision = {"claim_id": claim_id, "outcome": outcome, "reason": reason, "care_eur": care, "compensation_eur": sum(amounts) if outcome == "PAY" else 0.0}
    return compose(Case(claim_id), decision, list(owed), paid)


@pytest.fixture
def outbox(run_folder):
    def rows():
        path = run_folder / "outbox.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    return rows


# ------------------------------------------------------------------ every reason, in both languages
@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("reason", get_args(Reason))
def test_every_reason_gives_a_complete_letter(make_claim, reason, language):
    letter = write(make_claim(language=language), reason)
    text, outcome = letter["subject"] + "\n" + letter["body"], outcome_of(reason)
    assert letter["to"] and "TEST-1" in letter["subject"] and "Julien Laurent" in text
    assert not re.search(r"[{}]|None|\*\*|\b[A-Z0-9]+_[A-Z0-9_]+", text), text  # no placeholder and no internal code
    assert letter["template"] == {"PAY": "T1", "NEED_INFO": "T4"}.get(outcome) or letter["template"] in ("T2", "T3", "T5")
    assert ("Dear" in text) == (language == "en") and ("Guten Tag" in text) == (language == "de")
    if outcome == "DENY":  # Handbook section 11: the reason, the article and the apf
        assert re.search(r"Articles? \d" if language == "en" else r"Artikel \d", text) and "www.apf.gv.at" in text and "261/2004" in text


@pytest.mark.parametrize("reason, template", [
    ("DELAY_UNDER_3H", "T2"), ("STAFF_TICKET", "T2"), ("NOT_IN_SCOPE", "T2"), ("EXTRAORDINARY_KNOCK_ON", "T3"), ("OPERATED_BY_PARTNER", "T5")])
def test_refusals_use_their_own_template(make_claim, reason, template):
    assert write(make_claim(), reason)["template"] == template


def test_the_partner_letter_gives_tejaswis_address_and_the_apf(make_claim):
    body = write(make_claim(), "OPERATED_BY_PARTNER")["body"]
    assert "customer.relations@tejaswi-air.example" in body and "Article 3(5)" in body and "www.apf.gv.at" in body


@pytest.mark.parametrize("language", ["hi", "sv", None])
def test_other_languages_get_english_and_one_sentence_that_says_so(make_claim, language):
    body = write(make_claim(language=language), "ELIGIBLE_DELAY")["body"]
    assert body.startswith("Dear") and body.count(ONLY_ENGLISH) == 1
    assert ONLY_ENGLISH not in write(make_claim(language="en"), "ELIGIBLE_DELAY")["body"]


# ------------------------------------------------------------------ figures
def test_an_approval_states_the_delay_the_sums_and_the_account(make_claim):
    body = write(make_claim(), "ELIGIBLE_DELAY", [{"pax_no": 1, "amount": 250, "reason": "ELIGIBLE_DELAY", "event": "delay", "late": 205}], care=11.7)["body"]
    for words in ("CVR 121 on 3 November 2026, Vienna to Paris", "3 hours and 25 minutes", "EUR 250 per passenger (1 passenger, EUR 250 in total)",
                  "EUR 11.70 of your expenses", "Total: EUR 261.70", "transfer EUR 261.70 to the account ending in 3000"):
        assert words in body
    german = write(make_claim(language="de"), "ELIGIBLE_DELAY", care=11.7)["body"]
    assert "EUR 261,70" in german and "3. November 2026 von Wien nach Paris" in german


def test_the_booking_says_which_flight_not_the_form(make_claim):
    assert "CVR 999" not in write(make_claim(flight_number="CVR 999", flight_date="2026-01-01"), "ELIGIBLE_DELAY")["body"]


@pytest.mark.parametrize("reason, late, shown", [
    ("DELAY_UNDER_3H", 177, "2 hours and 57 minutes"), ("DELAY_UNDER_3H", 60, "1 hour after"), ("DELAY_UNDER_3H", -4, "less than 3 hours"),
    ("ELIGIBLE_DELAY", 180, "3 hours after"), ("ELIGIBLE_DELAY", 181, "3 hours and 1 minute after")])
def test_a_delay_is_written_out(make_claim, reason, late, shown):
    assert shown in write(make_claim(), reason, [{"pax_no": 1, "amount": 0, "reason": reason, "event": "delay", "late": late}])["body"]


def test_a_reason_from_the_officer_brings_no_figure_from_another_reason(make_claim):
    """The rules measured 205 minutes. The officer decided on another reason, so 205 minutes can't be the explanation."""
    owed = [{"pax_no": 1, "amount": 250, "reason": "ELIGIBLE_DELAY", "event": "delay", "late": 205}]
    body = write(make_claim(), "DELAY_UNDER_3H", owed)["body"]
    assert "25 minutes" not in body and "less than 3 hours" in body


def test_fog_and_a_cancellation_keep_the_right_to_care(make_claim):
    owed = [{"pax_no": 1, "amount": 0, "reason": "EXTRAORDINARY_WEATHER", "event": "cancellation", "late": None, "flight": ["CVR 121", "2026-11-03"]}]
    without = write(make_claim(), "EXTRAORDINARY_WEATHER", owed)["body"]
    assert "was cancelled because of bad weather" in without and "Article 5(3)" in without and "send us the receipts" in without
    paid = write(make_claim(), "EXTRAORDINARY_WEATHER", owed, care=185.0, outcome="CARE_ONLY")["body"]
    assert "reimburse EUR 185" in paid and "send us the receipts" not in paid


def test_a_wrong_swift_account_is_not_called_an_iban(make_claim):
    payout = {"method": "SWIFT", "account_holder": "Julien Laurent", "swift_bic": "X", "account_number": "1"}
    assert "BIC" in write(make_claim(payout=payout), "INVALID_BANK_DETAILS")["body"]


def test_a_passenger_who_gets_nothing_is_told_why(decided, outbox, monkeypatch):
    """One claim, two results: the second passenger's refusal needs a reason, an article and the apf too."""
    owed = {1: (600, "ELIGIBLE_DELAY", 262), 2: (0, "DELAY_UNDER_3H", 100)}
    monkeypatch.setattr(rules, "passenger_result", lambda case, n: {
        "amount": owed[n][0], "reason": owed[n][1], "event": {"kind": "delay"}, "care": False, "late": owed[n][2]})
    question = review_claim("CLM-26-10508")["question"]
    assert complete_claim(decided("CLM-26-10508", answers={question: True})) is None
    [letter] = outbox()
    assert "(1 passenger, EUR 600 in total)" in letter["body"] and "4 hours and 22 minutes" in letter["body"]
    assert "We cannot pay compensation for Emily Clarke" in letter["body"] and "1 hour and 40 minutes" in letter["body"] and "www.apf.gv.at" in letter["body"]


def test_different_amounts_are_listed_by_name(make_claim):
    body = write(make_claim(), "ELIGIBLE_DELAY", amounts=(600.0, 300.0))["body"]
    assert "Person 1: EUR 600, Person 2: EUR 300 (EUR 900 in total)" in body and "per passenger" not in body


def test_an_edited_amount_is_the_one_in_the_letter(decided, outbox):
    assert complete_claim(decided(FOUR, compensation_eur=800.0)) is None
    [letter] = outbox()
    assert "EUR 200 per passenger (4 passengers, EUR 800 in total)" in letter["body"] and "250" not in letter["body"]


# ------------------------------------------------------------------ who gets it
def test_the_letter_goes_to_the_address_on_the_booking(decided, outbox):
    assert complete_claim(decided(ONE)) is None
    [letter] = outbox()
    assert letter["to"] == Case(ONE).booking["booking"]["contact_email"]


@pytest.mark.parametrize("claim_id, why", [(AGENCY, "intermediary"), ("CLM-26-10544", "intermediary"), (STRANGER, "matched"), (GONE, "matched")])
def test_without_a_recipient_the_decision_stands_and_nothing_is_sent(decided, outbox, claim_id, why):
    assert complete_claim(decided(claim_id)) is None
    saved = load_actions(claim_id)
    assert outbox() == [] and saved["completed_at"] and saved["letter"]["to"] is None and why in saved["letter"]["problem"]


def test_a_stranger_on_someone_elses_booking_gets_no_letter(make_claim):
    """The address belongs to the person who booked."""
    assert recipient(Case(make_claim(names=[("Ana", "Stranger")])))[0] is None
    assert recipient(Case(make_claim(names=[("Julien", "Laurent"), ("Ana", "Stranger")])))[0] is None


@pytest.mark.parametrize("address", ["", None, "nobody", "a@b.example, c@d.example"])
def test_an_unusable_address_is_not_used(make_claim, address):
    case = Case(make_claim())
    case.booking["booking"]["contact_email"] = address
    assert recipient(case) == (None, "The booking has no usable email address")


# ------------------------------------------------------------------ one letter
def test_the_letter_is_sent_once_after_the_money_and_kept_with_the_decision(decided, outbox, run_folder):
    decided(FOUR)
    real, ledger_at_sending = services.send_letter, []

    def send(*args):
        ledger_at_sending.append(len((run_folder / "ledger.jsonl").read_text(encoding="utf-8").splitlines()))
        return real(*args)
    services.send_letter = send
    try:
        assert [complete_claim(FOUR) for _ in range(3)] == [None] * 3
    finally:
        services.send_letter = real
    [letter] = outbox()
    [row] = [json.loads(line) for line in (run_folder / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ledger_at_sending == [4] and row["letter"] == letter["body"]


def test_a_refusal_waits_for_authorization(decided, outbox, monkeypatch):
    decided(FOG)
    real, calls = actions.authorization_problem, []
    monkeypatch.setattr(actions, "authorization_problem", lambda c: calls.append(c) or ("the records have changed" if len(calls) == 3 else real(c)))
    assert "Not authorized" in complete_claim(FOG) and outbox() == []  # checked for the plan, the care payment and the letter


@pytest.mark.parametrize("change", [{"body": "Something else"}, {"to": "someone@else.example"}, {"subject": "Hello"}])
def test_another_letter_for_the_claim_is_held(decided, outbox, monkeypatch, change):
    decided(ONE)
    monkeypatch.setattr(services, "send_letter", lambda *_: 1 / 0)
    complete_claim(ONE)
    letter = load_actions(ONE)["letter"]
    with open(services.run_dir() + "/outbox.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"claim_id": ONE, **{k: letter[k] for k in ("to", "subject", "body")}, **change}) + "\n")
    assert "another letter" in complete_claim(ONE) and len(outbox()) == 1


def test_a_letter_that_may_have_gone_out_is_never_sent_again(decided, outbox, monkeypatch, run_folder):
    """There is no key that protects a letter. If sending failed halfway, only a person can find out what happened."""
    decided(ONE)
    real = services.send_letter
    monkeypatch.setattr(services, "send_letter", lambda *_: 1 / 0)
    assert "ZeroDivisionError" in complete_claim(ONE)
    monkeypatch.setattr(services, "send_letter", real)
    assert "Check whether it went out" in complete_claim(ONE) and outbox() == [] and "Check whether" in holds()[ONE]
    assert len((run_folder / "ledger.jsonl").read_text(encoding="utf-8").splitlines()) == 1  # and nothing is paid again


def test_a_letter_that_did_go_out_is_recognised(decided, outbox, monkeypatch):
    """The process died after sending, before it could note that."""
    decided(ONE)
    real = services.send_letter
    monkeypatch.setattr(services, "send_letter", lambda *args: (real(*args), 1 / 0))
    assert "ZeroDivisionError" in complete_claim(ONE)
    assert complete_claim(ONE) is None and len(outbox()) == 1 and holds() == {}


def test_a_damaged_outbox_sends_nothing(decided, run_folder):
    decided(ONE)
    (run_folder / "outbox.jsonl").write_text('{"claim_id": "CLM', encoding="utf-8")
    assert "outbox.jsonl is damaged" in complete_claim(ONE)
    assert (run_folder / "outbox.jsonl").read_text(encoding="utf-8") == '{"claim_id": "CLM'
