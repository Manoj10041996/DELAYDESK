"""MK-5, part 2: how late did this passenger reach the final destination, against the schedule they first booked?"""
import pytest

from starter.tools import TOOLS, calculate_delay_minutes


def delay(pnr, pax_no=1):
    return calculate_delay_minutes.invoke({"pnr": pnr, "pax_no": pax_no})


# Step 1: the passenger flew as booked
@pytest.mark.parametrize("pnr, minutes", [("CAMNH3", 205), ("XMZ2TJ", 214)])
def test_direct_flight(pnr, minutes):
    result = delay(pnr)
    assert result["found"] is True and result["problem"] is None
    assert result["arrival_delay_min"] == minutes


# Step 2: the passenger was rebooked
@pytest.mark.parametrize(
    "pnr, minutes, why",
    [("BS8TJB", 1434, "cancelled"), ("QE4FL8", 1438, "missed connection"), ("4A43V3", 1437, "denied boarding")],
)
def test_rebooked_passenger_is_measured_against_the_original_schedule(pnr, minutes, why):
    assert delay(pnr)["arrival_delay_min"] == minutes


def test_a_connection_counts_the_final_destination_not_the_first_flight():
    """The first flight was 150 minutes late, under the 180 limit, but the missed connection cost a day."""
    result = delay("MJA5E5")  # Delhi to Vienna to Barcelona
    assert result["final_destination"] == "BCN"
    assert result["arrival_delay_min"] == 1439


def test_both_flights_are_named():
    result = delay("BS8TJB")
    assert (result["original_flight"], result["arriving_flight"]) == ("CVR 181 2026-12-01", "CVR 181 2026-12-02")


# Step 3: there is no honest number, so say why instead
@pytest.mark.parametrize(
    "pnr, why",
    [
        ("RHGE7G", "cancelled, took a refund, never arrived"),
        ("U23QPT", "missed the gate: the flight arrived on time without them"),
        ("Y997S3", "the recorded replacement flies to Vienna, not Lisbon"),
        ("29BJ6K", "the passenger chose to change flights"),
    ],
)
def test_no_number_without_an_arrival_to_measure(pnr, why):
    result = delay(pnr)
    assert result["found"] is True
    assert result["arrival_delay_min"] is None and result["problem"]


@pytest.mark.parametrize("pnr, pax_no", [("ZZZZZZ", 1), ("CAMNH3", 9)])
def test_unknown_booking_or_passenger(pnr, pax_no):
    assert delay(pnr, pax_no)["found"] is False


def test_it_is_registered():
    assert "calculate_delay_minutes" in {t.name for t in TOOLS}


# ------------------------------------------------------------------ cases that aren't in the sample data
class Fake:
    def __init__(self, answer):
        self.answer = answer

    def invoke(self, args):
        return self.answer(args)


@pytest.fixture
def journey(monkeypatch):
    """An invented VIE-CDG booking. Flight 1 is as booked; 2 and 3 are later replacements, each 60 minutes after the last."""
    def set_up(rebookings=(), boarded=None, doors=None):
        booking = {
            "found": True, "passengers": [{"pax_no": 1}], "segments": [{"seg_no": 1, "flight_no": "CVR 1", "dep_date": "D", "destination": "CDG"}],
            "boarding": [{"pax_no": 1, "flight_no": f"CVR {n}", "dep_date": "D", "boarded": b, "note": None} for n, b in (boarded or {}).items()],
            "rebookings": [{"pax_no": 1, "orig_flight": f"CVR {a}", "orig_date": "D", "new_flight": f"CVR {b}", "new_date": "D", "reason": why}
                           for a, b, why in rebookings]}

        def flight(args):
            n = int(args["flight_no"].split()[1])
            door = {1: "2026-01-01T10:00:00Z", 2: "2026-01-01T11:00:00Z", 3: "2026-01-01T12:00:00Z", **(doors or {})}[n]
            return {"found": True, "destination": "CDG", "sched_arr_utc": "2026-01-01T09:00:00Z", "first_door_open_utc": door, "status": "OPERATED"}

        monkeypatch.setattr("starter.tools.find_booking", Fake(lambda _: booking))
        monkeypatch.setattr("starter.tools.get_flight", Fake(flight))
        return delay("ANY")
    return set_up


def test_a_second_rebooking_is_followed(journey):
    result = journey([(1, 2, "CANCELLATION"), (2, 3, "CANCELLATION")], {3: "Y"})
    assert (result["arriving_flight"], result["arrival_delay_min"]) == ("CVR 3 D", 180)


def test_a_passenger_moved_away_and_back_is_measured_on_the_flight_they_boarded(journey):
    """It also proves that rebookings in a circle don't loop for ever."""
    assert journey([(1, 2, "CANCELLATION"), (2, 1, "CANCELLATION")], {1: "Y"})["arrival_delay_min"] == 60


def test_no_boarding_record_is_not_an_arrival(journey):
    assert journey(boarded={})["arrival_delay_min"] is None


def test_a_missing_door_time_is_unknown_not_zero(journey):
    result = journey(boarded={1: "Y"}, doors={1: None})
    assert result["arrival_delay_min"] is None and result["problem"]
