"""check_atfm, get_metar and search_occ_log. Expected values come from docs/hand-decisions.md and the source files."""
import pytest

from starter import evidence
from starter.evidence import check_atfm, get_metar, search_occ_log


def ask(tool, flight_no, date, **more):
    return tool.invoke({"flight_no": flight_no, "dep_date_local": date, **more})


# The evidence window
def test_window_runs_from_an_hour_before_departure_to_an_hour_after_off_block():
    window = ask(check_atfm, "CVR 271", "2026-11-24")["window"]
    assert (window["start_utc"], window["end_utc"]) == ("2026-11-24T12:10:00Z", "2026-11-24T17:36:00Z")


def test_window_of_a_cancelled_flight_surrounds_the_cancellation():
    window = ask(check_atfm, "CVR 181", "2026-12-01")["window"]
    assert (window["start_utc"], window["end_utc"]) == ("2026-12-01T03:05:00Z", "2026-12-01T05:05:00Z")
    assert "cancel" in window["basis"]


@pytest.mark.parametrize("tool", [check_atfm, get_metar, search_occ_log])
def test_unknown_and_invalid_flights(tool):
    assert ask(tool, "CVR 121", "2020-01-01")["found"] is False
    assert "error" in ask(tool, "LH 1", "2026-11-03")


# ATFM
def test_atfm_finds_the_fog_regulation_at_the_origin():
    [regulation] = [r for r in ask(check_atfm, "CVR 181", "2026-12-01")["regulations"] if r["regulation_id"] == "LOWW01A"]
    assert (regulation["reason_code"], regulation["where"]) == ("W", "origin")


def test_atfm_ignores_a_regulation_that_ended_before_the_window():
    """The morning fog regulation LOWW24K can't excuse an afternoon flight."""
    result = ask(check_atfm, "CVR 271", "2026-11-24")
    assert "LOWW24K" not in [r["regulation_id"] for r in result["regulations"]]
    assert result["feed_covers_window"] is True


def test_atfm_includes_the_en_route_centres_in_both_directions():
    for flight in ("CVR 121", "CVR 122"):  # Vienna to Paris and back
        locations = ask(check_atfm, flight, "2026-11-03")["locations"]
        assert locations["en_route"] == ["EDUU", "LFEE", "LFFF", "LOVV"]
        assert {locations["origin"], locations["destination"]} == {"LOWW", "LFPG"}


def test_atfm_route_table_lists_two_outstations_on_one_row():
    assert evidence.route_centres("MXP") == evidence.route_centres("FCO") == ["LIMM", "LOVV"]
    assert evidence.route_centres("SOF") == ["LOVV"]


def test_atfm_says_when_the_feed_ends_before_the_window():
    assert evidence.feed_covers("2026-12-12T12:00:00Z", "2026-12-12T18:00:00Z") is False


# METAR
def test_metar_shows_the_fog_and_admits_missing_stations():
    airports = {a["role"]: a for a in ask(get_metar, "CVR 181", "2026-12-01")["airports"]}
    assert airports["origin"]["phenomena"] == ["FG"]
    assert airports["destination"]["coverage"] == "none"
    assert airports["destination"]["phenomena"] is None  # unknown, never "good weather"


def test_metar_shows_good_weather_when_the_station_blamed_weather():
    origin = ask(get_metar, "CVR 271", "2026-11-24")["airports"][0]
    assert len(origin["reports"]) == 5 and all("CAVOK" in r for r in origin["reports"])
    assert origin["coverage"] == "full" and origin["phenomena"] == []


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("LOWW 010650Z 00000KT 0100 R29/0150N FG VV001 M02/M02 Q1031 NOSIG", ["FG"]),
        ("VIDP 010650Z 00000KT 2000 +TSRA BKN020 22/20 Q1001", ["TS"]),
        ("KJFK 010650Z 00000KT 2SM -SN BKN020 M01/M02 A3001", ["SN"]),
        ("LOWW 010650Z 00000KT 0300 FZFG VV001 M02/M02 Q1031", ["FG"]),
        ("EFHK 010650Z 00000KT 9999 FEW040 M03/M04 Q1009 BECMG 2000 -SN", []),  # a forecast, not an observation
        ("LOWW 010650Z 00000KT 9999 -RA BKN020 05/02 Q1010 NOSIG", []),
    ],
)
def test_metar_phenomena(raw, expected):
    assert evidence.phenomena(raw) == expected


@pytest.mark.parametrize(
    "times, coverage",
    [([], "none"), (["12:50", "13:50", "14:50"], "full"), (["12:50", "14:50"], "partial"), (["12:50"], "partial")],
)
def test_metar_coverage(times, coverage):
    stamps = [f"2026-11-24T{t}:00Z" for t in times]
    assert evidence.coverage(stamps, "2026-11-24T12:10:00Z", "2026-11-24T15:20:00Z") == coverage


# OCC log
def test_occ_log_returns_the_confirmed_cause():
    result = ask(search_occ_log, "CVR271", "2026-11-24")
    assert any("actual cause AOG" in e["text"] for e in result["entries"])
    assert all("CVR 271" in e["text"] for e in result["entries"])


def test_occ_log_follows_a_flight_over_midnight():
    """Delhi flights leave on the previous UTC day, so their story is split over two logs."""
    result = ask(search_occ_log, "CVR 402", "2026-11-24")
    assert [e["time_utc"] for e in result["entries"]] == ["2026-11-23T20:58Z", "2026-11-23T23:37Z", "2026-11-24T07:40Z"]


def test_occ_log_dates_an_early_cancellation_without_shifting_the_rest_of_the_day():
    """The log of 12 November opens with a cancellation decided on 13 October, at a later time of day than the next entry."""
    [cancelled] = ask(search_occ_log, "CVR 211", "2026-11-12")["entries"]
    assert cancelled["time_utc"] == "2026-10-13T08:30Z"
    assert ask(search_occ_log, "CVR 231", "2026-11-12")["entries"][-1]["time_utc"] == "2026-11-12T12:41Z"


def test_occ_log_does_not_mix_up_similar_flight_numbers():
    assert ask(search_occ_log, "CVR 18", "2026-12-01")["found"] is False
    assert evidence.mentions("CVR 181 VIE-FCO CANCELLED", "CVR 18") is False


def test_occ_log_searches_words_separately():
    result = ask(search_occ_log, "CVR 181", "2026-12-01", text="fog")
    assert any("LOWW01A" in e["text"] for e in result["text_matches"])


def test_occ_log_separates_no_log_from_no_entry():
    quiet = ask(search_occ_log, "CVR 121", "2026-08-03")
    assert quiet["entries"] == [] and quiet["days_without_log"] == ["2026-08-03"]
    logged = ask(search_occ_log, "CVR 121", "2026-12-01")
    assert logged["entries"] == [] and logged["days_without_log"] == []
