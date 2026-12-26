"""OCC duty logs: matching entries, or an explicit reason why there are none."""
import pytest

from starter.evidence import search_occ_log


def search(date, text=""):
    return search_occ_log.invoke({"date": date, "text": text})


@pytest.mark.parametrize("text", ["CVR 181", "cvr181"])
def test_entries_for_a_flight(text):
    result = search("2026-12-01", text)
    assert result["status"] == "FOUND"
    assert result["entries"][0].startswith("04:05Z CVR 181 VIE-FCO (OE-CVA) CANCELLED")
    assert all("CVR 181" in e for e in result["entries"] + result["handover_notes"])


def test_a_flight_number_does_not_match_a_longer_one():
    assert not any("CVR 181" in e for e in search("2026-12-01", "CVR 18")["entries"])


def test_no_text_returns_the_whole_day():
    assert len(search("2026-12-01")["entries"]) > len(search("2026-12-01", "ATFM")["entries"]) > 0


def test_no_matching_entry_differs_from_no_log():
    assert search("2026-12-01", "volcano") == {"date": "2026-12-01", "status": "NO_MATCHING_ENTRY", "entries": [], "handover_notes": []}
    assert search("2026-12-06")["status"] == "NO_LOG_FOR_DATE"


@pytest.mark.parametrize("date", ["../route_airspace", "x/../../route_airspace", ""])
def test_a_bad_date_reads_nothing(date):
    assert search(date)["status"] == "NO_LOG_FOR_DATE"
