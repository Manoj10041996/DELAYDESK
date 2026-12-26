"""Baseline tests for the mentor's three example tools.

Expected values come from the claims decided by hand in docs/hand-decisions.md.
"""
import pytest

from starter.tools import find_booking, get_claim, get_flight


def test_get_claim_returns_the_form():
    claim = get_claim.invoke({"claim_id": "CLM-26-10484"})
    assert claim["booking_reference"] == "CAMNH3"
    assert claim["agency"] is None


def test_get_claim_reports_an_unknown_claim():
    assert "error" in get_claim.invoke({"claim_id": "CLM-00-00000"})


def test_find_booking_cleans_the_reference():
    found = find_booking.invoke({"pnr": " camnh3 "})
    assert found["found"] is True
    assert found["booking"]["ticket_type"] == "REVENUE"
    assert [p["last_name"] for p in found["passengers"]] == ["Laurent"]


def test_find_booking_reports_an_unknown_reference():
    assert find_booking.invoke({"pnr": "ZZZZZZ"})["found"] is False


@pytest.mark.parametrize(
    "flight_no, date, departure, door",
    [("CVR 121", "2026-11-03", 202, 205), ("CVR271", "2026-11-24", 206, 214)],
)
def test_get_flight_measures_delay_at_the_door(flight_no, date, departure, door):
    flight = get_flight.invoke({"flight_no": flight_no, "dep_date_local": date})
    assert flight["departure_delay_min"] == departure
    assert flight["arrival_delay_at_door_min"] == door


def test_get_flight_never_reports_a_cancelled_flight_as_on_time():
    flight = get_flight.invoke({"flight_no": "CVR 181", "dep_date_local": "2026-12-01"})
    assert flight["status"] == "CANCELLED"
    assert flight["departure_delay_min"] is None
    assert flight["arrival_delay_at_door_min"] is None


def test_get_flight_compares_a_replacement_with_its_own_schedule():
    """Why rebooked passengers need a separate calculation: this passenger arrived 1,434 minutes late."""
    replacement = get_flight.invoke({"flight_no": "CVR 181", "dep_date_local": "2026-12-02"})
    assert replacement["arrival_delay_at_door_min"] == -6


def test_get_flight_reports_an_unknown_flight():
    assert get_flight.invoke({"flight_no": "CVR 121", "dep_date_local": "2020-01-01"})["found"] is False
