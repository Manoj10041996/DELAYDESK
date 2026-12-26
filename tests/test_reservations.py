"""find_booking: boarding, rebookings, cancellation notices and refunds."""
import sqlite3
from contextlib import closing

import pytest

from starter import tools
from starter.tools import find_booking


def booking(pnr):
    return find_booking.invoke({"pnr": pnr})


def test_a_cancelled_and_rebooked_passenger():
    found = booking("BS8TJB")  # CLM-26-10490 in docs/hand-decisions.md
    assert [(b["dep_date"], b["boarded"]) for b in found["boarding"]] == [("2026-12-01", "-"), ("2026-12-02", "Y")]
    [rebooking] = found["rebookings"]
    assert (rebooking["orig_date"], rebooking["new_flight"], rebooking["new_date"]) == ("2026-12-01", "CVR 181", "2026-12-02")
    assert rebooking["reason"] == "CANCELLATION"
    assert found["first_cancellation_notice_utc"] == "2026-12-01T04:30:00Z"


@pytest.mark.parametrize(
    "pnr, denied, note",
    [("4A43V3", "INVOLUNTARY", "Oversold"), ("D9W2RH", "VOLUNTARY", "Volunteer"), ("U23QPT", "NONE", "gate closed")],
)
def test_boarding_shows_why_a_passenger_did_not_fly(pnr, denied, note):
    first = booking(pnr)["boarding"][0]
    assert (first["boarded"], first["denied_boarding"]) == ("N", denied)
    assert note in first["note"]


def test_nothing_on_file_is_an_explicit_empty_result():
    found = booking("CAMNH3")
    assert found["rebookings"] == found["notifications"] == found["refunds"] == []
    assert found["first_cancellation_notice_utc"] is None


def test_a_schedule_change_is_not_a_cancellation_notice():
    found = booking("NMA9M7")
    assert [n["template"] for n in found["notifications"]] == ["SCHEDULE_CHANGE_MINOR"]
    assert found["first_cancellation_notice_utc"] is None


def test_a_refund_is_returned():
    [refund] = booking("RHGE7G")["refunds"]
    assert refund["amount_eur"] == 246.0


def test_notice_counts_from_the_first_cancellation_message(monkeypatch):
    """No real booking has two messages, so this one is made up."""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    with closing(tools._db("res")) as real:
        for (sql,) in real.execute("select sql from sqlite_master where type = 'table'").fetchall():
            con.execute(sql)
    con.execute("insert into bookings (pnr) values ('AAAAAA')")
    con.executemany(
        "insert into notifications values ('AAAAAA', ?, 'email', ?)",
        [
            ("2026-11-03T08:00:00Z", "FLIGHT_CANCELLED_REBOOKED"),
            ("2026-11-02T08:00:00Z", "FLIGHT_CANCELLED_REFUND_OPTIONS"),
            ("2026-11-01T08:00:00Z", "SCHEDULE_CHANGE_MINOR"),
        ],
    )
    monkeypatch.setattr(tools, "_db", lambda name: con)
    assert booking("AAAAAA")["first_cancellation_notice_utc"] == "2026-11-02T08:00:00Z"
