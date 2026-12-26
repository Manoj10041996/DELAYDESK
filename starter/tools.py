"""DelayDesk tools. Three are done as examples; the rest are yours to build.

Rules of thumb (Agent Builder, Class 2 at 56:00 and Class 9 at 1:15:07):
- A tool does ONE job, has a clear name, typed arguments and a docstring the model can act on.
- Tools return facts, not opinions. Arithmetic, dates and lookups belong in code, not in the model's head.
- Return compact JSON-able dicts. Say clearly when nothing was found.
- Tools that MOVE MONEY or SEND LETTERS are the ones a human must be able to stop (Class 17, Class 22).
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from langchain.tools import tool

from starter import sources
from starter.calculations import check_payout
from starter.evidence import search_occ_log
from starter.policy import search_policy
from starter.sources import INBOX, flight_number, open_db  # INBOX is also imported by run_batch


# ------------------------------------------------------------------ examples (done)
@tool
def get_claim(claim_id: str) -> dict:
    """Load a claim from the claims inbox: the form fields, the claimant's message and the names of attached files."""
    path = sources.file_in(sources.INBOX, f"{claim_id}.json")
    if path is None:
        return {"error": f"No claim {claim_id} in the inbox"}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


@tool
def find_booking(pnr: str) -> dict:
    """Look up a booking (PNR) in reservations: ticket type, passengers, flight segments, boarding records,
    rebookings (reaccommodation), messages we sent (notifications) and ticket refunds.
    first_cancellation_notice_utc is when we first told the passenger about a cancellation, or null if we never did.
    An empty list means nothing is recorded.
    Returns {"found": false} when the booking reference does not exist."""
    con = open_db("res")
    b = con.execute("select * from bookings where pnr = ?", (pnr.strip().upper(),)).fetchone()
    if b is None:
        return {"found": False, "pnr": pnr}
    pax = [dict(r) for r in con.execute("select pax_no, first_name, last_name, ptc from passengers where pnr = ? order by pax_no", (b["pnr"],))]
    segs = [dict(r) for r in con.execute("select * from segments where pnr = ? order by seg_no", (b["pnr"],))]
    boarding = [dict(r) for r in con.execute("select * from boarding where pnr = ? order by dep_date, checked_in_utc, pax_no", (b["pnr"],))]
    moved = [dict(r) for r in con.execute("select * from reaccommodation where pnr = ? order by issued_utc, pax_no", (b["pnr"],))]
    sent = [dict(r) for r in con.execute("select sent_utc, channel, template from notifications where pnr = ? order by sent_utc", (b["pnr"],))]
    refunds = [dict(r) for r in con.execute("select refunded_utc, amount_eur, reason from refunds where pnr = ? order by refunded_utc", (b["pnr"],))]
    notice = next((n["sent_utc"] for n in sent if n["template"].startswith("FLIGHT_CANCELLED_")), None)
    return {"found": True, "booking": dict(b), "passengers": pax, "segments": segs, "boarding": boarding, "reaccommodation": moved,
            "notifications": sent, "first_cancellation_notice_utc": notice, "refunds": refunds}


def _minutes(start: str | None, end: str | None) -> int | None:
    """Whole minutes from one UTC timestamp to another (None if either is missing)."""
    if not start or not end:
        return None
    a, b = (datetime.fromisoformat(x.replace("Z", "+00:00")) for x in (start, end))
    return round((b - a).total_seconds() / 60)


@tool
def get_flight(flight_no: str, dep_date_local: str) -> dict:
    """Flight operations record for one flight (flight_no like "CVR 131" or "CVR131", local departure date YYYY-MM-DD).

    Returns the schedule, status, aircraft, OCC remarks, delay codes, and the delays already computed in minutes:
    departure_delay_min (off-block vs scheduled departure) and arrival_delay_at_door_min (first door open vs scheduled
    arrival: the arrival time EU261 uses). touchdown_delay_min is included only so you can see why it must NOT be used.
    Returns {"found": false} when there is no ops record (the archive starts in January 2025)."""
    fn = flight_number(flight_no)
    f = open_db("ops").execute("select * from flights where flight_no = ? and dep_date_local = ?", (fn, dep_date_local)).fetchone()
    if f is None:
        return {"found": False, "flight_no": fn, "dep_date_local": dep_date_local}
    codes = [dict(r) for r in open_db("ops").execute("select iata_code, minutes, remark from delay_codes where flight_id = ? order by seq", (f["flight_id"],))]
    return {"found": True, **{k: f[k] for k in ("flight_id", "flight_no", "dep_date_local", "origin", "destination", "operating_carrier",
                                                "aircraft_reg", "status", "sched_dep_utc", "sched_arr_utc", "off_block_utc",
                                                "first_door_open_utc", "cancel_decided_utc", "remarks")},
            "departure_delay_min": _minutes(f["sched_dep_utc"], f["off_block_utc"]),
            "arrival_delay_at_door_min": _minutes(f["sched_arr_utc"], f["first_door_open_utc"]),
            "touchdown_delay_min": _minutes(f["sched_arr_utc"], f["touchdown_utc"]),
            "delay_codes": codes}


# ------------------------------------------------------------------ facts tools
_AMOUNT_LINE = re.compile(r"^(?P<description>\S.*?)\s{2,}(?P<amount>\d+\.\d{2})$")
_TOTAL_LINE = re.compile(r"^TOTAL\s+(?P<currency>[A-Z]{3})\s+(?P<amount>\d+\.\d{2})$")
_NIGHTS = re.compile(r"\bNights:\s*(\d+)")


def _parse_receipt(text: str) -> dict | None:
    """Items, total and currency of a scanned receipt (None if there is no total line)."""
    lines, total = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if total := _TOTAL_LINE.match(line):
            break
        if item := _AMOUNT_LINE.match(line):
            lines.append({"description": item["description"], "amount": float(item["amount"])})
    if total is None:
        return None
    nights = _NIGHTS.search(text)
    return {"currency": total["currency"], "total": float(total["amount"]), "nights": int(nights[1]) if nights else None,
            "lines_match_total": round(sum(x["amount"] for x in lines), 2) == float(total["amount"]), "lines": lines}


@tool
def read_attachment(file_name: str) -> dict:
    """Read one file listed in the claim's attachments: a receipt, power of attorney or boarding pass (OCR text).

    For a receipt, "receipt" holds the itemized lines, total, currency and hotel nights. If lines_match_total is false,
    a line could not be read: check the text. Returns {"found": false} when the file does not exist."""
    path = sources.file_in(sources.ATTACH, file_name)
    if path is None:
        return {"found": False, "file_name": file_name}
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    return {"found": True, "file_name": file_name, "text": text, "receipt": _parse_receipt(text)}


def compensation_status(statuses: list[str | None]) -> str:
    """One answer from the statuses of a passenger's compensation payments. An unknown status is never read as unpaid."""
    if "SETTLED" in statuses:
        return "SETTLED"
    return "RETURNED" if all(s == "RETURNED" for s in statuses) else "UNCERTAIN"


@tool
def check_payment_history(pnr: str, flight_no: str, flight_date: str) -> dict:
    """Past payments for a booking, and whether EU261 compensation for one flight (local date YYYY-MM-DD) was already paid.

    compensation_for_flight has one entry per passenger: SETTLED (already paid), RETURNED (the money came back, so it is
    not paid) or UNCERTAIN (ask an officer). Empty means no compensation is recorded. CARE and GOODWILL are not compensation.
    payments lists every payment for the booking, including other flights."""
    pnr, flight = pnr.strip().upper(), flight_number(flight_no)
    rows = [dict(r) for r in open_db("fin").execute(
        "select payment_id, claim_ref, pax_first_name, pax_last_name, flight_no, flight_date, amount_eur, type, paid_utc, status "
        "from compensation_payments where pnr = ? order by paid_utc", (pnr,))]
    statuses: dict[tuple, list] = {}
    for row in rows:
        if row["type"] == "EU261_COMP" and (row["flight_no"], row["flight_date"]) == (flight, flight_date):
            statuses.setdefault((row["pax_first_name"], row["pax_last_name"]), []).append(row["status"])
    return {"pnr": pnr, "flight_no": flight, "flight_date": flight_date, "payments": rows,
            "compensation_for_flight": [{"first_name": first, "last_name": last, "status": compensation_status(found)}
                                        for (first, last), found in statuses.items()]}


@tool
def validate_payout_details(claim_id: str) -> dict:
    """Check the claim's payout details: the IBAN checksum for SEPA, or the BIC and account number for SWIFT.

    Reads the claim itself, so no account number has to be copied. valid is false when problem is set."""
    claim = get_claim.invoke({"claim_id": claim_id})
    return claim if "error" in claim else check_payout(claim.get("payout"))


# ------------------------------------------------------------------ yours to build
# Suggested set. Rename, merge or split them as you see fit, but keep the money-moving tools separate.
#
#  get_delay_causes(flight_id)                 delay codes + remarks, and the previous sector of the same aircraft
#  check_atfm(locations, start_utc, end_utc)   ATFM regulations from data/external/atfm_regulations.csv
#  get_metar(station, start_utc, end_utc)      weather reports from data/external/metar_archive.csv
#  great_circle_km(origin, destination)        haversine from the airports table, R = 6371 km
#  fx_rate(currency, month)                    finance.fx_rates
#  ask_officer(question)                       pause and ask the Claims Officer (interrupt)        <- human in the loop
#  submit_decision(...)                        the officer gate: approval matrix A1 to A4           <- human in the loop
#  issue_payment(...)                          corvia.services.send_payment, with an idempotency key
#  send_letter(...)                            corvia.services.send_letter


TOOLS = [get_claim, read_attachment, find_booking, get_flight, search_occ_log, check_payment_history, validate_payout_details,
         search_policy]
