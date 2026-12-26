"""Payout details (Handbook section 9): IBAN checksum for SEPA, BIC and account number for SWIFT."""
import json

import pytest

from starter import sources
from starter.finance import iban_checksum_ok, validate_payout_details

GOOD_IBAN = "DE89370400440532013000"  # the standard documentation example


@pytest.fixture
def check(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "INBOX", str(tmp_path))

    def run(payout):
        claim = {"claim_id": "TEST-1", "payout": payout}
        (tmp_path / "TEST-1.json").write_text(json.dumps(claim), encoding="utf-8")
        return validate_payout_details.invoke({"claim_id": "TEST-1"})

    return run


@pytest.mark.parametrize("iban", [GOOD_IBAN, "GB82WEST12345698765432", "FR1420041010050500013M02606"])
def test_checksum_accepts_the_published_examples(iban):
    assert iban_checksum_ok(iban)


@pytest.mark.parametrize("iban", [
    "DE89370400440532013001",  # one digit changed
    "DE89370400440532010300",  # two digits swapped
    "DE8937040044", "", "NOT AN IBAN", "DE89-3704", "DE893704004405320130٠٠",
])
def test_checksum_rejects_the_rest(iban):
    assert not iban_checksum_ok(iban)


def test_a_valid_sepa_payout(check):
    result = check({"method": "SEPA", "account_holder": "Ana Test", "iban": "de89 3704 0044 0532 0130 00"})
    assert result["valid"] is True and result["problems"] == []
    assert (result["account_holder"], result["account_ending"]) == ("Ana Test", "3000")
    assert GOOD_IBAN not in json.dumps(result)


def test_a_failed_checksum_is_reported_not_repaired(check):
    result = check({"method": "SEPA", "account_holder": "Ana Test", "iban": "DE89370400440532013001"})
    assert result["valid"] is False and "checksum" in result["problems"][0]


@pytest.mark.parametrize("bic", ["HDFCINBBXXX", "HDFCINBB", "hdfcinbbxxx"])
def test_a_valid_swift_payout(check, bic):
    assert check({"method": "SWIFT", "account_holder": "A", "swift_bic": bic, "account_number": "26187205562718"})["valid"] is True


@pytest.mark.parametrize("change", [
    {"swift_bic": "HDFC1NBB"}, {"swift_bic": "HDFCINBBXX"}, {"swift_bic": None}, {"account_number": ""}, {"account_number": "?"},
])
def test_an_incomplete_swift_payout(check, change):
    result = check({"method": "SWIFT", "account_holder": "A", "swift_bic": "HDFCINBB", "account_number": "26187205562718", **change})
    assert result["valid"] is False and len(result["problems"]) == 1


@pytest.mark.parametrize("payout", [None, {}, "DE89370400440532013000", {"method": "SEPA"}, {"method": "SEPA", "iban": 5}])
def test_missing_details_are_not_valid(check, payout):
    result = check(payout)
    assert result["valid"] is False and result["problems"]


def test_a_voucher_is_left_for_a_person(check):
    """Vouchers need the passenger's written consent, which this tool can't judge."""
    result = check({"method": "VOUCHER"})
    assert result["valid"] is None and "consent" in result["problems"][0]


def test_unknown_claim():
    assert "error" in validate_payout_details.invoke({"claim_id": "CLM-00-00000"})
