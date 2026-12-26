"""Inbound aircraft: follow the same tail number back, at most three sectors (Handbook section 6, C-826/19)."""
import sqlite3

import pytest

from starter import sources
from starter.tools import get_inbound_flight

COLUMNS = ("flight_id, flight_no, dep_date_local, origin, destination, operating_carrier, aircraft_reg, aircraft_type, sched_dep_utc,"
           " sched_arr_utc, status, off_block_utc, takeoff_utc, touchdown_utc, on_block_utc, first_door_open_utc, cancel_decided_utc, remarks")


def inbound(flight_no, date):
    return get_inbound_flight.invoke({"flight_no": flight_no, "dep_date_local": date})


def test_the_previous_sector_comes_with_its_own_cause():
    result = inbound("CVR 252", "2026-10-14")  # coded 93, late inbound aircraft
    previous = result["previous_sectors"][0]
    assert (result["found"], result["aircraft_reg"]) == (True, "OE-CVA")
    assert (previous["flight_no"], previous["sectors_back"], previous["main_delay_code"]) == ("CVR 251", 1, "51")
    assert "bird strike" in previous["remarks"]


def test_it_shows_whether_the_aircraft_came_too_late():
    """CVR 192 opened its door at 18:03Z; CVR 343 should have left at 15:55Z and left at 18:43Z."""
    previous = inbound("CVR 343", "2026-11-01")["previous_sectors"][0]
    assert previous["flight_no"] == "CVR 192"
    assert previous["door_open_after_next_sched_dep_min"] == 128
    assert previous["ground_time_min"] == 40


def test_an_aircraft_held_after_arriving_in_time_is_visible():
    """CVR 251 landed almost on time, then needed a bird strike inspection. Its arrival alone would hide the cause."""
    previous = inbound("CVR 252", "2026-10-14")["previous_sectors"][0]
    assert previous["door_open_after_next_sched_dep_min"] == -35 and previous["ground_time_min"] == 269


def test_it_never_goes_back_more_than_three_sectors():
    result = inbound("CVR 343", "2026-11-01")
    assert [s["sectors_back"] for s in result["previous_sectors"]] == [1, 2, 3]
    assert result["chain_ended"] is None


def test_a_partner_flight_has_no_aircraft_to_follow():
    result = inbound("CVR 7401", "2026-12-10")
    assert result["found"] is True and result["previous_sectors"] == [] and "aircraft" in result["chain_ended"]


@pytest.mark.parametrize("flight_no, date", [("CVR 121", "2020-01-01"), ("LH 1", "2026-11-01"), ("CVR 121", "yesterday")])
def test_unknown_flight(flight_no, date):
    assert inbound(flight_no, date)["found"] is False


# ------------------------------------------------------------------ small invented schedules, for cases that must not be guessed
@pytest.fixture
def schedule(tmp_path, monkeypatch):
    path = tmp_path / "ops.sqlite"
    con = sqlite3.connect(path)
    con.execute(f"create table flights ({COLUMNS})")
    con.execute("create table delay_codes (flight_id, seq, iata_code, minutes, remark)")

    def connect(_name):
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        return db

    monkeypatch.setattr(sources, "open_db", connect)
    monkeypatch.setattr("starter.tools._db", connect)

    def add(number, origin, destination, dep, arr, off=None, door=None, reg="OE-X", status="OPERATED"):
        def at(t):
            return f"2026-01-01T{t}:00Z" if t else None
        if status == "OPERATED":
            off, door = off or dep, door or arr
        row = {"flight_id": f"CVR{number}", "flight_no": f"CVR {number}", "dep_date_local": "2026-01-01", "origin": origin,
               "destination": destination, "operating_carrier": "CVR", "aircraft_reg": reg, "sched_dep_utc": at(dep),
               "sched_arr_utc": at(arr), "status": status, "off_block_utc": at(off), "first_door_open_utc": at(door)}
        con.execute(f"insert into flights ({', '.join(row)}) values ({', '.join('?' * len(row))})", tuple(row.values()))
        con.commit()

    yield add
    con.close()


def test_the_chain_stops_when_the_aircraft_was_last_seen_elsewhere(schedule):
    schedule(1, "VIE", "FCO", "06:00", "08:00")
    schedule(2, "VIE", "CDG", "10:00", "12:00")
    result = inbound("CVR 2", "2026-01-01")
    assert result["previous_sectors"] == []
    assert "FCO" in result["chain_ended"] and "VIE" in result["chain_ended"]


def test_the_chain_stops_when_the_times_are_impossible(schedule):
    schedule(1, "FCO", "VIE", "06:00", "08:00", door="11:00")
    schedule(2, "VIE", "CDG", "10:00", "12:00")
    result = inbound("CVR 2", "2026-01-01")
    assert result["previous_sectors"] == [] and result["chain_ended"]


def test_a_cancelled_sector_was_not_flown(schedule):
    schedule(1, "FCO", "VIE", "05:00", "07:00")
    schedule(2, "VIE", "PRG", "08:00", "09:00", status="CANCELLED")
    schedule(3, "VIE", "CDG", "10:00", "12:00")
    assert [s["flight_no"] for s in inbound("CVR 3", "2026-01-01")["previous_sectors"]] == ["CVR 1"]


def test_a_cancelled_flight_can_still_be_followed(schedule):
    schedule(1, "FCO", "VIE", "05:00", "07:00", door="09:30")
    schedule(2, "VIE", "PRG", "08:00", "09:00", status="CANCELLED")
    previous = inbound("CVR 2", "2026-01-01")["previous_sectors"][0]
    assert previous["door_open_after_next_sched_dep_min"] == 90
    assert previous["ground_time_min"] is None


def test_other_aircraft_are_ignored(schedule):
    schedule(1, "FCO", "VIE", "05:00", "07:00")
    schedule(2, "PRG", "VIE", "06:00", "07:30", reg="OE-Y")
    schedule(3, "VIE", "CDG", "10:00", "12:00")
    result = inbound("CVR 3", "2026-01-01")
    assert [s["flight_no"] for s in result["previous_sectors"]] == ["CVR 1"]
    assert "earlier" in result["chain_ended"]
