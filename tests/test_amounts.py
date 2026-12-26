"""fx_rate, calculate_compensation_band and calculate_care_cap (Claims Handbook sections 5 and 7)."""
import json

import pytest

from starter import sources
from starter.finance import calculate_care_cap, calculate_compensation_band, fx_rate


# Exchange rates
def test_fx_uses_the_month_of_the_flight():
    result = fx_rate.invoke({"amount": 97.37, "currency": "inr", "flight_date": "2026-12-03"})
    assert (result["units_per_eur"], result["month"]) == (97.37, "2026-12")
    assert result["amount_eur"] == pytest.approx(1.0)


def test_fx_euro_and_unknown():
    assert fx_rate.invoke({"amount": 12.5, "currency": "EUR", "flight_date": "2026-12-03"})["amount_eur"] == 12.5
    assert fx_rate.invoke({"amount": 1, "currency": "XXX", "flight_date": "2026-12-03"})["found"] is False
    assert fx_rate.invoke({"amount": 1, "currency": "USD", "flight_date": "2030-01-01"})["found"] is False
    assert "error" in fx_rate.invoke({"amount": 1, "currency": "USD", "flight_date": "03/12/2026"})


# Compensation
def band(origin, destination, km, event="delay", delay=300):
    return calculate_compensation_band.invoke(
        {"origin": origin, "destination": destination, "distance_km": km, "event": event, "arrival_delay_min": delay})


@pytest.mark.parametrize(
    "origin, destination, km, amount",
    [
        ("VIE", "CDG", 1034.8, 250),
        ("VIE", "XXX", 1500.0, None),
        ("VIE", "LHR", 1500.0, 250),
        ("VIE", "LHR", 1500.1, 400),
        ("VIE", "TLV", 3500.0, 400),
        ("VIE", "DEL", 3500.1, 600),
        ("VIE", "TFS", 3600.0, 400),  # inside the EU the band stays at 400, however far
        ("VIE", "KEF", 3600.0, 400),  # Iceland and Switzerland count as inside
        ("ZRH", "TFS", 3600.0, 400),
        ("VIE", "LHR", 3600.0, 600),  # the UK does not
    ],
)
def test_bands(origin, destination, km, amount):
    result = band(origin, destination, km)
    assert result.get("amount_per_passenger_eur") == amount
    assert ("error" in result) == (amount is None)


@pytest.mark.parametrize("delay, amount, reduction", [(180, 300, "REDUCED_50_LONGHAUL_3_4H"), (239, 300, "REDUCED_50_LONGHAUL_3_4H"), (240, 600, None), (179, 600, None)])
def test_long_haul_delay_of_three_to_four_hours_is_halved(delay, amount, reduction):
    result = band("VIE", "DEL", 5500, delay=delay)
    assert (result["amount_per_passenger_eur"], result["reduction"]) == (amount, reduction)


def test_only_the_600_band_has_the_long_haul_reduction():
    assert band("VIE", "TLV", 2400, delay=200)["reduction"] is None


@pytest.mark.parametrize("km, window", [(1000, 120), (2400, 180), (5500, 240)])
@pytest.mark.parametrize("event", ["cancellation", "denied_boarding"])
def test_a_quick_reroute_is_halved(km, window, event):
    on_time, late = band("VIE", "DEL", km, event, window), band("VIE", "DEL", km, event, window + 1)
    assert on_time["reduction"] == "REDUCED_50_REROUTE" and late["reduction"] is None
    assert on_time["amount_per_passenger_eur"] * 2 == late["amount_per_passenger_eur"]


def test_a_refund_without_a_new_flight_is_not_reduced():
    assert band("VIE", "OTP", 850, "cancellation", None)["amount_per_passenger_eur"] == 250


def test_a_delay_without_minutes_is_an_error():
    assert "error" in band("VIE", "DEL", 5500, "delay", None)


# Care, on the real receipts
def care(claim_id, event, delay):
    return calculate_care_cap.invoke({"claim_id": claim_id, "event": event, "departure_delay_min": delay})


@pytest.mark.parametrize(
    "claim_id, event, delay, total, why",
    [
        ("CLM-26-10490", "cancellation", None, 185.0, "three receipts under their caps"),
        ("CLM-26-10586", "cancellation", None, 198.0, "hotel capped at 160, plus a 38.00 taxi"),
        ("CLM-26-10547", "delay", 295, 25.0, "meal capped at 25 after 4 hours"),
        ("CLM-26-10652", "delay", 150, 12.0, "meal capped at 12 under 4 hours"),
        ("CLM-26-10610", "delay", 260, 11.7, "18.10 less a 6.40 beer"),
        ("CLM-26-10607", "delay", 538, 19.0, "1850 INR at 97.37, two passengers"),
        ("CLM-26-10484", "delay", 202, 0.0, "no expenses claimed"),
    ],
)
def test_care_on_public_claims(claim_id, event, delay, total, why):
    result = care(claim_id, event, delay)
    assert result["total_eur"] == total, why
    assert result["needs_review"] == []


def test_the_excluded_alcohol_is_named():
    [receipt] = care("CLM-26-10610", "delay", 260)["receipts"]
    assert receipt["alcohol_excluded"] == [{"item": "Beer 0.5l", "amount": 6.4}]


def test_unknown_claim_and_missing_delay():
    assert "error" in care("CLM-00-00000", "delay", 200)
    assert "error" in care("CLM-26-10610", "delay", None)


# Care, on made-up receipts
@pytest.fixture
def claim(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "INBOX", str(tmp_path))
    monkeypatch.setattr(sources, "ATTACH", str(tmp_path))

    def make(*expenses, passengers=1):
        listed = []
        for n, (kind, text) in enumerate(expenses):
            name = None if text is None else f"r{n}.txt"
            if name:
                (tmp_path / name).write_text(text, encoding="utf-8")
            listed.append({"type": kind, "amount": 1.0, "currency": "EUR", "receipt": name})
        body = {"claim_id": "T", "flight_date": "2026-11-03", "passengers": [{}] * passengers, "expenses": listed,
                "attachments": [e["receipt"] for e in listed if e["receipt"]]}
        (tmp_path / "T.json").write_text(json.dumps(body), encoding="utf-8")
        return care("T", "delay", 300)
    return make


def receipt(*items, total=None, extra="", currency="EUR"):
    line = "-" * 34
    rows = "\n".join(f"{name:<26}{amount:>8.2f}" for name, amount in items)
    total = sum(a for _, a in items) if total is None else total
    return f"SHOP\nDate: 03.11.2026\n{line}\n{rows}\n{line}\nTOTAL {currency}{total:>20.2f}\n{extra}\n"


def test_no_receipt_no_reimbursement(claim):
    result = claim(("meal", None))
    assert result["total_eur"] == 0 and "no receipt" in result["receipts"][0]["problem"]


def test_a_receipt_that_does_not_add_up_is_reviewed_not_paid(claim):
    result = claim(("meal", receipt(("Soup", 5.0), total=9.0)))
    assert result["total_eur"] == 0 and len(result["needs_review"]) == 1


def test_meals_share_one_cap_per_passenger(claim):
    meals = [("meal", receipt(("Menu", 20.0)))] * 2
    assert claim(*meals)["total_eur"] == 25.0
    assert claim(*meals, passengers=2)["total_eur"] == 40.0


def test_hotel_cap_is_per_night_and_taxi_cap_per_ride(claim):
    two_nights = receipt(("Room, 2 nights", 400.0), extra="Nights: 2   Room: 12")
    assert claim(("hotel", two_nights))["total_eur"] == 320.0
    assert claim(("taxi", receipt(("Airport to hotel", 60.0), ("Hotel to airport", 30.0))))["total_eur"] == 80.0


@pytest.mark.parametrize("drink", ["Glass of wine", "Bier 0,5", "Prosecco", "Gin tonic", "Vino tinto"])
def test_alcohol_is_excluded(claim, drink):
    assert claim(("meal", receipt(("Soup", 5.0), (drink, 7.0))))["total_eur"] == 5.0


@pytest.mark.parametrize("drink", ["Ginger ale", "Alcohol-free beer", "Bier alkoholfrei", "Root beer"])
def test_soft_drinks_with_alcoholic_names_are_kept(claim, drink):
    assert claim(("meal", receipt(("Soup", 5.0), (drink, 4.0))))["total_eur"] == 9.0


def test_the_agent_can_name_alcohol_the_code_does_not_know(claim):
    claim(("meal", receipt(("Soup", 5.0), ("Zipfer", 4.0))))
    result = calculate_care_cap.invoke({"claim_id": "T", "event": "delay", "departure_delay_min": 300, "alcohol_items": ["zipfer"]})
    assert result["total_eur"] == 5.0


def test_an_unknown_expense_type_is_reviewed(claim):
    result = claim(("clothes", receipt(("Shirt", 20.0))))
    assert result["total_eur"] == 0 and len(result["needs_review"]) == 1
