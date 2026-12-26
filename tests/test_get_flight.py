"""MK-5, part 1: get_flight accepts sloppy flight numbers, rejects bad input and names the main delay code."""
import pytest

from starter.tools import get_flight


def flight(flight_no, date="2026-11-03"):
    return get_flight.invoke({"flight_no": flight_no, "dep_date_local": date})


# Step 1: flight numbers
@pytest.mark.parametrize("written", ["CVR 121", "cvr121", " CVR  121 ", "CVR-121", "CVR0121", "121"])
def test_the_same_flight_however_it_is_written(written):
    found = flight(written)
    assert found["found"] is True and found["flight_no"] == "CVR 121"


@pytest.mark.parametrize("written", ["", "CVR", "LH 121", "CVR 12X", "CVR 121 or 122"])
def test_something_that_is_not_a_corvia_flight_number_is_an_error(written):
    result = flight(written)
    assert result["found"] is False and "flight number" in result["error"]


# Step 2: dates
@pytest.mark.parametrize("date", ["03/11/2026", "2026-02-30", "3 November", ""])
def test_a_bad_date_is_an_error(date):
    result = flight("CVR 121", date)
    assert result["found"] is False and "YYYY-MM-DD" in result["error"]


def test_a_valid_question_without_a_record_is_not_an_error():
    result = flight("CVR 121", "2020-01-01")
    assert result["found"] is False and "error" not in result


# Step 3: main cause (Handbook section 6: the code with the most minutes)
def test_the_main_code_has_the_most_minutes_not_the_first_place():
    found = flight("CVR 401", "2026-11-11")
    assert [c["iata_code"] for c in found["delay_codes"]] == ["63", "41"]
    assert found["main_delay_code"] == "41"


def test_no_delay_codes_means_no_main_code():
    found = flight("CVR 7402", "2026-12-10")
    assert found["delay_codes"] == [] and found["main_delay_code"] is None
