"""Evidence about the cause of a disruption: air traffic regulations, weather reports and the OCC duty log.

These tools report what the records show. Whether that proves extraordinary circumstances (Claims Handbook section 6) is
decided elsewhere."""
from __future__ import annotations

import csv
import os
import re
from contextlib import closing
from datetime import timedelta
from functools import cache

from langchain.tools import tool

from starter.sources import DATA, find_flight, format_utc, open_db, parse_utc

HOUR = timedelta(hours=1)
VIENNA_ACC = "LOVV"  # every Corvia flight starts or ends here (route_airspace.md)
ATFM_REASONS = {  # delay_code_guide.md
    "C": "ATC capacity", "S": "ATC staffing", "I": "ATC industrial action", "W": "Weather",
    "G": "Aerodrome capacity", "E": "Aerodrome services", "T": "ATC equipment", "P": "Special event",
}


@cache
def _csv(name: str) -> list[dict]:
    with open(os.path.join(DATA, "external", name), encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def evidence_window(flight: dict) -> dict:
    """When evidence counts (section 6): one hour before scheduled departure to one hour after actual off-block.

    A cancelled flight has no off-block time and the handbook doesn't cover it. BACKLOG.md, provisional assumption 4: look
    around the cancellation time."""
    if flight["off_block_utc"]:
        start, end, basis = flight["sched_dep_utc"], flight["off_block_utc"], "1 h before scheduled departure to 1 h after off-block"
    elif flight["cancel_decided_utc"]:
        start = end = flight["cancel_decided_utc"]
        basis = "1 h either side of the cancellation decision (provisional: the handbook doesn't define this)"
    else:
        start = end = flight["sched_dep_utc"]
        basis = "1 h either side of scheduled departure (no off-block or cancellation time on record)"
    return {"start_utc": format_utc(parse_utc(start) - HOUR), "end_utc": format_utc(parse_utc(end) + HOUR), "basis": basis}


def _icao(iata: str) -> str | None:
    with closing(open_db("ops")) as con:
        row = con.execute("select icao from airports where iata = ?", (iata,)).fetchone()
    return row["icao"] if row else None


# ------------------------------------------------------------------ ATFM
def route_centres(outstation: str) -> list[str]:
    """The en-route control centres between Vienna and an outstation, from the table in route_airspace.md."""
    centres = {VIENNA_ACC}
    with open(os.path.join(DATA, "docs", "ops", "route_airspace.md"), encoding="utf-8") as fh:
        for line in fh:
            cells = line.split("|")
            if len(cells) == 4 and outstation in re.findall(r"\b[A-Z]{3}\b", cells[1]):
                centres.update(re.findall(r"\b[A-Z]{4}\b", cells[2]))
    return sorted(centres)


def feed_covers(start_utc: str, end_utc: str) -> bool:
    rows = _csv("atfm_regulations.csv")
    return min(r["start_utc"] for r in rows) <= start_utc and end_utc <= max(r["end_utc"] for r in rows)


@tool
def check_atfm(flight_no: str, dep_date_local: str) -> dict:
    """Air traffic flow (ATFM) regulations that could have affected one flight, during its evidence window.

    The window and the places to check are worked out from the flight: origin, destination and the en-route centres it
    crosses. Each regulation has a reason_code (W weather; C, S, I air traffic control; others are not ATC) and "where".
    An empty list means none was in force. If feed_covers_window is false, the feed ends too early to know.
    Returns {"found": false} when there is no such flight."""
    flight = find_flight(flight_no, dep_date_local)
    if not flight["found"]:
        return flight
    window = evidence_window(flight)
    origin, destination = flight["origin"], flight["destination"]
    locations = {"origin": _icao(origin), "destination": _icao(destination),
                 "en_route": route_centres(destination if origin == "VIE" else origin)}
    where = {**dict.fromkeys(locations["en_route"], "en_route"), locations["destination"]: "destination", locations["origin"]: "origin"}
    regulations = [
        {**r, "reason": ATFM_REASONS.get(r["reason_code"], "Unknown"), "where": where[r["location"]]}
        for r in _csv("atfm_regulations.csv")
        if r["location"] in where and r["start_utc"] < window["end_utc"] and r["end_utc"] > window["start_utc"]
    ]
    return {"found": True, "flight_id": flight["flight_id"], "window": window, "locations": locations, "regulations": regulations,
            "feed_covers_window": feed_covers(window["start_utc"], window["end_utc"])}


# ------------------------------------------------------------------ METAR
_WEATHER = re.compile(r"(?:\+|-|VC)?((?:MI|PR|BC|DR|BL|SH|TS|FZ|DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|PO|SQ|FC|SS|DS)+)")


def phenomena(raw: str) -> list[str]:
    """Which of fog (FG), snow (SN) and thunderstorms (TS) a report observed. The forecast after BECMG or TEMPO doesn't count."""
    observed = re.split(r"\b(?:BECMG|TEMPO|NOSIG|RMK)\b", raw)[0].split()[2:]
    codes = set()
    for group in observed:
        if match := _WEATHER.fullmatch(group):
            codes.update(re.findall("..", match[1]))
    return sorted(codes & {"FG", "SN", "TS"})


def coverage(times: list[str], start_utc: str, end_utc: str) -> str:
    """"full" when hourly reports span the window, "partial" when some are missing, "none" without any."""
    if not times:
        return "none"
    points = [parse_utc(t) for t in (start_utc, *sorted(times), end_utc)]
    longest = max(b - a for a, b in zip(points, points[1:]))
    return "full" if longest <= HOUR else "partial"


@tool
def get_metar(flight_no: str, dep_date_local: str) -> dict:
    """Weather reports (METAR) at the origin and destination of one flight, during its evidence window.

    phenomena lists what the reports observed: FG fog, SN snow, TS thunderstorm. coverage is "full", "partial" (hours are
    missing) or "none". With coverage "none", phenomena is null: the weather is UNKNOWN, which never means it was good.
    Returns {"found": false} when there is no such flight."""
    flight = find_flight(flight_no, dep_date_local)
    if not flight["found"]:
        return flight
    window = evidence_window(flight)
    airports = []
    for role in ("origin", "destination"):
        station = _icao(flight[role])
        rows = sorted((r["obs_utc"], r["raw"]) for r in _csv("metar_archive.csv")
                      if r["station"] == station and window["start_utc"] <= r["obs_utc"] <= window["end_utc"])
        airports.append({
            "role": role, "airport": flight[role], "station": station,
            "coverage": coverage([t for t, _ in rows], window["start_utc"], window["end_utc"]),
            "phenomena": sorted({p for _, raw in rows for p in phenomena(raw)}) if rows else None,
            "reports": [raw for _, raw in rows],
        })
    return {"found": True, "flight_id": flight["flight_id"], "window": window, "airports": airports}


# ------------------------------------------------------------------ OCC duty log
def mentions(text: str, number: str) -> bool:
    """Whole flight numbers only: "CVR 18" is not in "CVR 181"."""
    return re.search(rf"\b{re.escape(number)}\b", text) is not None


def _log_entries(day: str) -> list[dict] | None:
    """The timed entries of one day's log, or None when that day has no log.

    Entries only show a time, but a log follows its flights past midnight: a time earlier than the one before it belongs to
    the next day. Cancellations are the exception. They are listed on the day of the flight even when they were decided days
    earlier, so their date comes from the operations record."""
    path = os.path.join(DATA, "docs", "ops", "occ_logs", f"occ_log_{day}.md")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        found = [re.match(r"- \*\*(\d\d:\d\d)Z\*\* (.+)", line) for line in fh]
    entries, date, previous = [], parse_utc(f"{day}T00:00Z"), ""
    for time, text in (m.groups() for m in found if m):
        if cancelled := re.match(r"(CVR \d+) .*\bCANCELLED\b", text):
            decided = find_flight(cancelled[1], day).get("cancel_decided_utc")
            entries.append({"time_utc": f"{decided[:10] if decided else day}T{time}Z", "text": text.strip()})
            continue
        if time < previous:
            date += timedelta(days=1)
        previous = time
        entries.append({"time_utc": f"{date:%Y-%m-%d}T{time}Z", "text": text.strip()})
    return entries


@tool
def search_occ_log(flight_no: str, dep_date_local: str, text: str = "") -> dict:
    """What the Operations Control Centre (OCC) wrote in its duty log about one flight. The OCC is the authority on the cause.

    entries are the ones naming the flight, from shortly before departure (or the cancellation decision) until arrival, even
    when that crosses midnight. Give text (for example "fog", "strike" or an aircraft registration) to also get text_matches:
    every entry on those days containing it. found is false when nothing matched. days_without_log lists days that have no
    log at all: only disrupted days have one."""
    flight = find_flight(flight_no, dep_date_local)
    if not flight["found"]:
        return flight
    if flight["cancel_decided_utc"]:
        start, end = parse_utc(flight["cancel_decided_utc"]) - 3 * HOUR, parse_utc(flight["sched_dep_utc"]) + 3 * HOUR
        days = sorted({flight["cancel_decided_utc"][:10], flight["sched_dep_utc"][:10]})
    else:
        start = parse_utc(flight["sched_dep_utc"]) - 3 * HOUR
        end = parse_utc(flight["first_door_open_utc"] or flight["sched_arr_utc"]) + HOUR
        days = [(start + timedelta(days=n)).strftime("%Y-%m-%d") for n in range((end.date() - start.date()).days + 1)]
    logs = {day: _log_entries(day) for day in days}
    everything = [entry for entries in logs.values() for entry in entries or []]
    entries = [e for e in everything if mentions(e["text"], flight["flight_no"]) and start <= parse_utc(e["time_utc"]) <= end]
    wanted = text.strip().casefold()
    matches = [e for e in everything if wanted in e["text"].casefold()] if wanted else []
    return {"found": bool(entries or matches), "flight_id": flight["flight_id"], "entries": entries, "text_matches": matches,
            "days_searched": days, "days_without_log": [day for day, found in logs.items() if found is None]}
