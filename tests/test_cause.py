"""Handbook section 6: what caused the disruption, and is it proven? Real flights, plus a few altered records."""
import sqlite3

import pytest
from scripted import Unanswered

from starter import cause
from starter.case import Case, Unresolved
from starter.cause import disruption_cause, families
from starter.sources import DATA


@pytest.fixture
def judge(make_claim, monkeypatch):
    """Judge one flight. Keyword arguments replace fields of its operations record, and then the duty log is silent about it."""
    make_claim()

    def run(flight_no, date, unanswered=(), **changes):
        case = Unanswered("TEST-1", unanswered)
        case._flights[flight_no, date] = {**case.flight(flight_no, date), **changes}
        if changes:
            real = cause.log_notes
            monkeypatch.setattr(cause, "log_notes", lambda f, d: [] if (f, d) == (flight_no, date) else real(f, d))
        return disruption_cause(case, flight_no, date)

    return run


def codes(*pairs):
    return {"delay_codes": [{"iata_code": c, "minutes": m, "remark": ""} for c, m in pairs]}


@pytest.mark.parametrize("flight, date, extraordinary, reason", [
    ("CVR 131", "2026-12-01", True, "EXTRAORDINARY_WEATHER"),  # fog in Vienna
    ("CVR 402", "2026-12-03", True, "EXTRAORDINARY_WEATHER"),  # fog in Delhi
    ("CVR 181", "2026-12-01", True, "EXTRAORDINARY_WEATHER"),  # cancelled in fog, decided by hand
    ("CVR 161", "2026-09-18", True, "EXTRAORDINARY_ATC"),  # strike in an en-route sector
    ("CVR 292", "2026-11-03", True, "EXTRAORDINARY_SECURITY"),
    ("CVR 251", "2026-10-14", True, "EXTRAORDINARY_BIRD_STRIKE"),
    ("CVR 252", "2026-10-14", True, "EXTRAORDINARY_KNOCK_ON"),  # held for the inspection after that strike
    ("CVR 271", "2026-11-24", False, "NOT_EXTRAORDINARY_TECHNICAL"),  # the OCC overrules the station, decided by hand
    ("CVR 191", "2026-10-02", False, "NOT_EXTRAORDINARY_OWN_STRIKE"),
    ("CVR 121", "2026-11-03", False, None),  # a plain technical fault, decided by hand
    ("CVR 291", "2026-10-20", False, None),  # late inbound, and that flight had a technical fault
    ("CVR 261", "2026-11-10", False, None),  # cancelled for a crew shortage
])
def test_real_disruptions(judge, flight, date, extraordinary, reason):
    result = judge(flight, date)
    assert (result["extraordinary"], result["reason"]) == (extraordinary, reason)


def test_the_code_with_the_most_minutes_is_the_main_cause(judge):
    assert judge("CVR 131", "2026-12-01", remarks=None, **codes(("71", 20), ("41", 200)))["extraordinary"] is False


def test_equal_codes_with_different_meanings_are_a_question(judge):
    with pytest.raises(Unresolved, match="same number of minutes"):
        judge("CVR 131", "2026-12-01", **codes(("71", 100), ("41", 100)))


def test_no_recorded_cause_is_not_a_defence(judge):
    result = judge("CVR 121", "2026-11-03", delay_codes=[], remarks=None)
    assert (result["extraordinary"], result["reason"]) == (False, None)


def test_atc_code_without_a_regulation_fails(judge):
    assert judge("CVR 121", "2026-11-03", remarks=None, **codes(("81", 200)))["extraordinary"] is False


def test_missing_weather_reports_are_a_question_not_good_weather(judge):
    """No archive for Sofia: a claim of bad weather there is neither proven nor disproven."""
    record = dict(remarks=None, **codes(("72", 200)))
    with pytest.raises(Unresolved) as doubt:
        judge("CVR 271", "2026-11-24", **record)
    assert doubt.value.topic == "evidence" and doubt.value.has_fallback
    result = judge("CVR 271", "2026-11-24", unanswered=["evidence"], **record)
    assert (result["extraordinary"], result["reason"]) == (False, "NOT_EXTRAORDINARY_TECHNICAL")


def test_security_and_bird_strikes_need_the_occ(judge):
    for code in ("85", "51"):
        with pytest.raises(Unresolved, match="OCC"):
            judge("CVR 122", "2026-11-03", remarks=None, **codes((code, 200)))


@pytest.mark.parametrize("remark, extraordinary", [
    ("OCC: actual cause fog at VIE. Recode pending.", True),
    ("Actual cause: hydraulic leak; WX fine", False),
])
def test_the_occ_overrules_the_station(judge, remark, extraordinary):
    station = "41" if extraordinary else "71"
    assert judge("CVR 131", "2026-12-01", remarks=remark, **codes((station, 200)))["extraordinary"] is extraordinary


@pytest.mark.parametrize("remark", ["Recode pending.", "Actual cause under review", "Actual cause fog and a hydraulic leak"])
def test_an_unclear_correction_is_a_question(judge, remark):
    with pytest.raises(Unresolved, match="OCC"):
        judge("CVR 131", "2026-12-01", remarks=remark)


def test_a_remark_that_contradicts_the_code_is_a_question(judge):
    with pytest.raises(Unresolved, match="disagree"):
        judge("CVR 131", "2026-12-01", remarks="CVR 131 hydraulic leak, dep +4h45.")


def test_an_untraceable_inbound_aircraft_is_a_question(judge, monkeypatch):
    chain = {"found": True, "previous_sectors": [], "chain_ended": "No earlier flight by this aircraft is on record"}
    monkeypatch.setattr(cause, "previous_sectors", lambda *_: chain)
    with pytest.raises(Unresolved, match="No earlier flight"):
        judge("CVR 291", "2026-10-20")
    assert judge("CVR 291", "2026-10-20", unanswered=["evidence"])["extraordinary"] is False


def test_an_extraordinary_sector_that_did_not_delay_the_aircraft_is_a_question(judge, monkeypatch):
    sector = {"flight_no": "CVR 131", "dep_date_local": "2026-12-01", "door_open_after_next_sched_dep_min": -90, "ground_time_min": 60}
    monkeypatch.setattr(cause, "previous_sectors", lambda *_: {"found": True, "previous_sectors": [sector], "chain_ended": None})
    with pytest.raises(Unresolved, match="in time"):
        judge("CVR 121", "2026-11-03", remarks=None, **codes(("93", 200)))


def test_the_chain_stops_after_three_sectors(judge, monkeypatch):
    sector = {"flight_no": "CVR 291", "dep_date_local": "2026-10-20", "door_open_after_next_sched_dep_min": 200, "ground_time_min": 60}
    monkeypatch.setattr(cause, "previous_sectors", lambda *_: {"found": True, "previous_sectors": [sector] * 3, "chain_ended": None})
    result = judge("CVR 121", "2026-11-03", remarks=None, **codes(("93", 200)))
    assert result["extraordinary"] is False and "three sectors" in " ".join(result["why"])


@pytest.mark.parametrize("text, expected", [
    ("CVR 401 WX radar INOP, MEL not permitted for night ops", {"technical"}),
    ("LVP from 0500 to 1030 LT, VIE departure rate 12/h", {"weather"}),
    ("French ATC strike, LFMM capacity -50%", {"atc"}),
    ("Cabin crew union walkout, awaiting reserve crew", {"own_strike"}),
    ("CVR 251 bird strike on short final BUD, eng 1 borescope inspection required", {"bird"}),
    ("Extra section / replacement flight", set()),
    ("Crew shortage", set()),
])
def test_reading_occ_notes(text, expected):
    assert families(text) == expected


def test_no_real_note_conflicts_with_its_code_except_the_known_correction():
    """Every OCC note since July 2026 must be readable, or hidden claims would go to an officer for nothing."""
    con = sqlite3.connect(f"file:{DATA}/ops/corvia_ops.sqlite?mode=ro", uri=True)
    rows = con.execute(
        "select f.flight_no, f.dep_date_local, f.remarks, d.iata_code, max(d.minutes) from flights f join delay_codes d using (flight_id)"
        " where f.remarks <> '' and f.dep_date_local >= '2026-07-01' group by f.flight_id").fetchall()
    corrected = [r[:2] for r in rows if cause.CORRECTION.search(r[2])]
    conflicts = [r[:2] for r in rows if r[:2] not in corrected and families(r[2]) and cause.FAMILY.get(r[3]) not in families(r[2])]
    assert len(rows) >= 18 and corrected == [("CVR 271", "2026-11-24")] and conflicts == []


def test_the_duty_log_can_contradict_the_station_on_its_own(judge, monkeypatch):
    monkeypatch.setattr(cause, "log_notes", lambda *_: ["CVR 121 VIE-CDG (OE-CVA): code 71 VIE fog."])
    with pytest.raises(Unresolved, match="disagree"):
        judge("CVR 121", "2026-11-03")
