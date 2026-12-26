"""Payment history: only EU261_COMP is compensation, and RETURNED money never reached the passenger."""
import pytest

from starter.sources import open_db
from starter.tools import check_payment_history, compensation_status


def history(pnr, flight_no, flight_date):
    return check_payment_history.invoke({"pnr": pnr, "flight_no": flight_no, "flight_date": flight_date})


@pytest.mark.parametrize("pnr, flight_no, status, amount", [
    ("EXRTRA", "CVR 201", "SETTLED", 250.0),
    (" y76dxz ", "cvr462", "RETURNED", 400.0),
])
def test_status_of_past_compensation(pnr, flight_no, status, amount):
    result = history(pnr, flight_no, "2025-01-03")
    assert [c["status"] for c in result["compensation_for_flight"]] == [status]
    assert result["payments"][0]["amount_eur"] == amount


def test_compensation_for_another_flight_does_not_count():
    result = history("EXRTRA", "CVR 201", "2025-01-04")
    assert result["compensation_for_flight"] == []
    assert len(result["payments"]) == 1


@pytest.mark.parametrize("kind", ["CARE", "GOODWILL"])
def test_care_and_goodwill_are_not_compensation(kind):
    row = open_db("fin").execute(
        "select * from compensation_payments where type = ? and pnr not in "
        "(select pnr from compensation_payments where type = 'EU261_COMP') order by payment_id", (kind,)).fetchone()
    result = history(row["pnr"], row["flight_no"], row["flight_date"])
    assert result["payments"][0]["type"] == kind
    assert result["compensation_for_flight"] == []


def test_no_payment_is_an_explicit_empty_result():
    result = history("CAMNH3", "CVR 121", "2026-11-03")
    assert result["payments"] == result["compensation_for_flight"] == []


@pytest.mark.parametrize("statuses, expected", [
    (["SETTLED"], "SETTLED"), (["RETURNED"], "RETURNED"), (["RETURNED", "SETTLED"], "SETTLED"),
    (["PENDING"], "UNCERTAIN"), ([None], "UNCERTAIN"), (["RETURNED", "PENDING"], "UNCERTAIN"), (["SETTLED", "PENDING"], "SETTLED"),
])
def test_an_unknown_status_is_uncertain_never_unpaid(statuses, expected):
    assert compensation_status(statuses) == expected
