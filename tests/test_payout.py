"""Payout validation (Handbook v5 section 9). The example IBANs are the published ISO 13616 samples."""
import pytest

from starter.calculations import check_payout
from starter.tools import validate_payout_details


@pytest.mark.parametrize("iban", ["GB82 WEST 1234 5698 7654 32", "de89370400440532013000"])
def test_valid_ibans(iban):
    assert check_payout({"method": "SEPA", "iban": iban}) == {"valid": True, "method": "SEPA", "problem": None}


@pytest.mark.parametrize("iban", [
    "GB82WEST12345698765423",  # last two digits swapped
    "DE88370400440532013000",  # wrong check digits
    "DE89", "", None, "IBAN DE89370400440532013000",
])
def test_invalid_ibans(iban):
    result = check_payout({"method": "SEPA", "iban": iban})
    assert result["valid"] is False and "IBAN" in result["problem"]


def test_swift_needs_a_bic_and_an_account_number():
    good = {"method": "SWIFT", "swift_bic": "HDFCINBBXXX", "account_number": "26187205562718"}
    assert check_payout(good)["valid"] is True
    assert check_payout({**good, "swift_bic": "HDFCINBB"})["valid"] is True
    assert check_payout({**good, "account_number": "12-3456/78"})["valid"] is True
    for change in ({"swift_bic": "HDFC"}, {"swift_bic": None}, {"account_number": ""}, {"account_number": None}):
        assert check_payout({**good, **change})["valid"] is False, change


@pytest.mark.parametrize("payout", [None, {}, {"method": "VOUCHER"}])
def test_anything_else_is_not_payable(payout):
    assert check_payout(payout)["valid"] is False


@pytest.mark.parametrize("claim_id", ["CLM-26-10484", "CLM-26-10622", "CLM-26-10490"])
def test_the_tool_reads_the_claim_itself(claim_id):
    assert validate_payout_details.invoke({"claim_id": claim_id})["valid"] is True


def test_an_unknown_claim_is_an_error():
    assert set(validate_payout_details.invoke({"claim_id": "CLM-00-00000"})) == {"error"}
