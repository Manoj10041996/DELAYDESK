"""Who is claiming, and may they? Handbook section 2 steps 1 to 3 and "Matching names" in section 10."""
import pytest

from starter.rules import validate_claimant_authorization

AGENCY = {"name": "Paxright Claims GmbH", "city": "Berlin", "agency_case_ref": "PAX-1", "poa_attached": True}
POA = """POWER OF ATTORNEY AND ASSIGNMENT OF CLAIM

I/We, the undersigned passenger(s):
  1. Julien Laurent

authorise Paxright Claims GmbH, Berlin, to claim on my/our behalf for the booking CAMNH3 (flight CVR 121, 2026-11-03).

Signed electronically on 2026-11-25 by each passenger listed above.
"""


def check(claim_id):
    return validate_claimant_authorization.invoke({"claim_id": claim_id})


@pytest.mark.parametrize("first, last, same", [
    ("Julien", "Laurent", True),
    ("JULIEN", "laurent", True),
    ("Jul", "Laurent", True),  # the first three letters are enough
    ("Julie", "Laurent", True),
    ("Ju", "Laurent", False),
    ("Jules", "Laurent", True),
    ("Jean", "Laurent", False),
    ("Julien", "Laurens", False),
])
def test_names_match_on_last_name_and_three_letters(make_claim, first, last, same):
    result = check(make_claim(names=[(first, last)]))
    assert result["authorized"] is same
    assert (result["outcome"], result["reason"]) == ((None, None) if same else ("NEED_INFO", "BOOKING_NOT_FOUND"))


def test_accents_do_not_break_a_match(make_claim):
    assert check(make_claim("XMZ2TJ", [("Bence", "Novak")]))["authorized"] is True  # booked as Novák


def test_one_unknown_claimant_stops_the_whole_claim(make_claim):
    result = check(make_claim(names=[("Julien", "Laurent"), ("Ana", "Stranger")]))
    assert result["reason"] == "BOOKING_NOT_FOUND" and "Ana Stranger" in result["why"]


def test_the_same_passenger_cannot_be_claimed_twice(make_claim):
    assert check(make_claim(names=[("Julien", "Laurent"), ("Julien", "Laurent")]))["reason"] == "BOOKING_NOT_FOUND"


@pytest.mark.parametrize("pnr, names", [("ZZZZZZ", [("Julien", "Laurent")]), ("CAMNH3", []), ("", [("Julien", "Laurent")])])
def test_no_booking_or_no_names(make_claim, pnr, names):
    assert check(make_claim(pnr, names))["reason"] == "BOOKING_NOT_FOUND"


def test_a_complete_power_of_attorney_is_accepted(make_claim):
    assert check(make_claim(agency=AGENCY, files={"poa.txt": POA}))["authorized"] is True


@pytest.mark.parametrize("files", [
    {},  # the form says it is attached, but it isn't
    {"receipt.txt": "Taxi 20.00"},
    {"poa.txt": POA.replace("Paxright Claims GmbH", "Someone Else Ltd")},
    {"poa.txt": POA.replace("Julien Laurent", "Marie Curie")},
    {"poa.txt": POA.replace("CAMNH3", "XXXXXX")},
])
def test_a_missing_or_wrong_power_of_attorney(make_claim, files):
    result = check(make_claim(agency=AGENCY, files=files))
    assert (result["outcome"], result["reason"]) == ("NEED_INFO", "MISSING_POA")


@pytest.mark.parametrize("files", [{"poa.pdf": "%PDF"}, {"poa.txt": ""}, {"poa.txt": POA.split("Signed")[0]}])
def test_an_unreadable_or_unsigned_document_goes_to_an_officer(make_claim, files):
    """It may well be a valid power of attorney, so it is not reported as missing."""
    result = check(make_claim(agency=AGENCY, files=files))
    assert result["needs_officer"] is True and "outcome" not in result


def test_power_of_attorney_is_checked_before_the_booking(make_claim):
    assert check(make_claim("ZZZZZZ", agency=AGENCY))["reason"] == "MISSING_POA"


@pytest.mark.parametrize("claim_id, reason", [
    ("CLM-26-10544", None), ("CLM-26-10571", "MISSING_POA"), ("CLM-26-10442", "BOOKING_NOT_FOUND"), ("CLM-26-10508", None)])
def test_real_claims(claim_id, reason):
    assert check(claim_id)["reason"] == reason


def test_an_unknown_claim_is_an_error():
    assert "error" in check("CLM-00-00000")
