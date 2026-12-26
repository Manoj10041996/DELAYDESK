"""MK-6: great-circle distance from the first origin to the final destination (Handbook section 5)."""
import pytest

from starter.finance import calculate_compensation_band, great_circle_km


def km(origin, destination):
    return great_circle_km.invoke({"origin": origin, "destination": destination})


@pytest.mark.parametrize("origin, destination, expected", [("VIE", "CDG", 1034.8), ("VIE", "SOF", 804.5)])  # hand-decisions.md
def test_known_distances(origin, destination, expected):
    result = km(origin, destination)
    assert result["found"] is True and result["distance_km"] == expected


def test_a_connection_is_one_line_not_the_sum_of_its_legs():
    assert km("DEL", "BCN")["distance_km"] == 6773.6
    assert km("DEL", "VIE")["distance_km"] + km("VIE", "BCN")["distance_km"] == pytest.approx(6915.9)


def test_direction_and_spelling_do_not_matter():
    assert km(" cdg", "vie ")["distance_km"] == km("VIE", "CDG")["distance_km"]


def test_unknown_airport_is_named():
    result = km("VIE", "XXX")
    assert result["found"] is False and "XXX" in result["error"]


def test_same_airport_is_not_a_journey():
    assert km("VIE", "VIE")["found"] is False


def test_the_result_feeds_the_compensation_band():
    band = calculate_compensation_band.invoke({"origin": "DEL", "destination": "BCN", "distance_km": km("DEL", "BCN")["distance_km"],
                                               "event": "delay", "arrival_delay_min": 1439})
    assert band["amount_per_passenger_eur"] == 600
