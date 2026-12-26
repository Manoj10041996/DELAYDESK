"""Reservation retrieval. Expected values come from docs/hand-decisions.md and data/README.md."""
from starter.tools import find_booking


def booking(pnr):
    return find_booking.invoke({"pnr": pnr})


def test_a_cancelled_and_rebooked_passenger():
    found = booking("BS8TJB")
    assert found["booking"]["ticket_type"] == "REVENUE"
    assert found["first_cancellation_notice_utc"] == "2026-12-01T04:30:00Z"
    [moved] = found["reaccommodation"]
    assert (moved["orig_date"], moved["new_flight"], moved["new_date"], moved["reason"]) == (
        "2026-12-01", "CVR 181", "2026-12-02", "CANCELLATION")
    assert found["boarding"][0]["boarded"] == "-"


def test_a_minor_schedule_change_is_not_a_cancellation_notice():
    from starter.sources import open_db
    pnr = open_db("res").execute("select pnr from notifications where template = 'SCHEDULE_CHANGE_MINOR' order by pnr").fetchone()[0]
    found = booking(pnr)
    assert found["notifications"][0]["template"] == "SCHEDULE_CHANGE_MINOR"
    assert found["first_cancellation_notice_utc"] is None


def test_denied_boarding_is_returned_with_its_note():
    [first] = [b for b in booking("6GA3ZJ")["boarding"] if b["denied_boarding"] != "NONE"]
    assert first["denied_boarding"] == "DOCS"
    assert "no valid visa" in first["note"]


def test_nothing_recorded_is_an_empty_list():
    found = booking("CAMNH3")
    assert found["reaccommodation"] == found["notifications"] == found["refunds"] == []
    assert found["first_cancellation_notice_utc"] is None
