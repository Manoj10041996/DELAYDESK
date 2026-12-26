"""Money facts and arithmetic: past payments, exchange rates, distance, compensation amounts, care caps and payout details.

These tools calculate. Whether anything is owed is decided elsewhere. Amounts use Decimal, so cents are exact."""
from __future__ import annotations

import math
import re
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from langchain.tools import tool

from starter.sources import is_date, load_attachment, load_claim, open_db

Event = Literal["delay", "cancellation", "denied_boarding"]


# ------------------------------------------------------------------ past payments
@tool
def check_payment_history(pnr: str) -> dict:
    """Payments already made on a booking, one row per payment with the passenger, flight, type and amount.

    settled: the money arrived. returned: the bank sent it back, so it was not received. uncertain: any other status.
    type is EU261_COMP (compensation), CARE or GOODWILL. compensation_settled looks at EU261_COMP only: true, false, or null
    when that is uncertain. If needs_officer is true, don't pay or refuse before an officer has checked.
    Compare flight_no, flight_date and the names with the claim: a payment for another flight doesn't count.
    Returns {"found": false} with empty lists when nothing was ever paid."""
    pnr = pnr.strip().upper()
    with closing(open_db("fin")) as con:
        rows = [dict(r) for r in con.execute(
            "select payment_id, claim_ref, pax_first_name, pax_last_name, flight_no, flight_date, amount_eur, type, paid_utc, status"
            " from compensation_payments where pnr = ? order by paid_utc", (pnr,))]
    settled = [r for r in rows if r["status"] == "SETTLED"]
    returned = [r for r in rows if r["status"] == "RETURNED"]
    uncertain = [r for r in rows if r["status"] not in ("SETTLED", "RETURNED")]
    paid = any(r["type"] == "EU261_COMP" for r in settled)
    if not paid and any(r["type"] == "EU261_COMP" for r in uncertain):
        paid = None
    return {"found": bool(rows), "pnr": pnr, "settled": settled, "returned": returned, "uncertain": uncertain,
            "compensation_settled": paid, "needs_officer": bool(uncertain)}


# ------------------------------------------------------------------ exchange rates
def units_per_eur(currency: str, month: str) -> Decimal | None:
    """The Treasury rate for a month (YYYY-MM), or None when there is no rate."""
    if currency == "EUR":
        return Decimal(1)
    with closing(open_db("fin")) as con:
        row = con.execute("select units_per_eur from fx_rates where currency = ? and month = ?", (currency, month)).fetchone()
    return Decimal(str(row["units_per_eur"])) if row else None


@tool
def fx_rate(amount: float, currency: str, flight_date: str) -> dict:
    """Convert an amount to EUR at the Treasury rate for the month of the FLIGHT (flight_date YYYY-MM-DD), not of the receipt.

    amount_eur is not rounded: round only the final total. Returns {"found": false} when there is no rate."""
    if not is_date(flight_date):
        return {"found": False, "error": f"{flight_date!r} is not a date written as YYYY-MM-DD"}
    currency, month = currency.strip().upper(), flight_date[:7]
    rate = units_per_eur(currency, month)
    if rate is None:
        return {"found": False, "currency": currency, "month": month}
    return {"found": True, "currency": currency, "month": month, "units_per_eur": float(rate), "amount_eur": float(Decimal(str(amount)) / rate)}


# ------------------------------------------------------------------ distance
EARTH_RADIUS_KM = 6371  # Handbook section 5


@tool
def great_circle_km(origin: str, destination: str) -> dict:
    """Great-circle distance for the compensation band, in km.

    Give the booking's FIRST origin and FINAL destination (IATA codes such as DEL and BCN), even with a connection: never add
    up the legs. Returns {"found": false} with an "error" for an unknown airport."""
    ends = [origin.strip().upper(), destination.strip().upper()]
    with closing(open_db("ops")) as con:
        places = {r["iata"]: (math.radians(r["latitude"]), math.radians(r["longitude"]))
                  for r in con.execute("select iata, latitude, longitude from airports where iata in (?, ?)", ends)}
    if unknown := [a for a in ends if a not in places]:
        return {"found": False, "error": f"Unknown airport: {', '.join(unknown)}"}
    if ends[0] == ends[1]:
        return {"found": False, "error": "Origin and final destination are the same airport"}
    (lat1, lon1), (lat2, lon2) = (places[a] for a in ends)
    haversine = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return {"found": True, "origin": ends[0], "destination": ends[1],
            "distance_km": round(2 * EARTH_RADIUS_KM * math.asin(math.sqrt(haversine)), 1)}


# ------------------------------------------------------------------ compensation
# Handbook 3.1 and 5: the EU, the EEA (Norway, Iceland) and Switzerland count as inside. The UK doesn't.
EU_EEA_CH = frozenset(
    "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split() + ["NO", "IS", "LI", "CH"])


@tool
def calculate_compensation_band(origin: str, destination: str, distance_km: float, event: Event, arrival_delay_min: int | None = None) -> dict:
    """Compensation per passenger IF it is owed (Claims Handbook section 5). It doesn't decide whether it is owed.

    origin and destination are the booking's FIRST origin and FINAL destination (IATA codes); distance_km comes from
    great_circle_km. arrival_delay_min comes from calculate_delay_minutes: required for a delay; for a cancellation or denied
    boarding, how late the replacement arrived, or null without a replacement. reduction names the 50 % rule that was applied."""
    with closing(open_db("ops")) as con:
        country = {r["iata"]: r["country"] for r in con.execute("select iata, country from airports")}
    ends = [origin.strip().upper(), destination.strip().upper()]
    if unknown := [a for a in ends if a not in country]:
        return {"error": f"Unknown airport: {', '.join(unknown)}"}
    if distance_km <= 0:
        return {"error": "distance_km must be positive"}
    if event == "delay" and arrival_delay_min is None:
        return {"error": "A delay needs arrival_delay_min from calculate_delay_minutes"}
    inside = all(country[a] in EU_EEA_CH for a in ends)
    if distance_km <= 1500:
        base, window = 250, 120
    elif inside or distance_km <= 3500:
        base, window = 400, 180
    else:
        base, window = 600, 240
    reduction = None
    if event == "delay":
        if base == 600 and 180 <= arrival_delay_min < 240:
            reduction = "REDUCED_50_LONGHAUL_3_4H"
    elif arrival_delay_min is not None and arrival_delay_min <= window:
        reduction = "REDUCED_50_REROUTE"
    return {"amount_per_passenger_eur": base // 2 if reduction else base, "base_eur": base, "reduction": reduction,
            "within_eu_eea_ch": inside, "article_7_2_window_min": window}


# ------------------------------------------------------------------ care
HOTEL_CAP, RIDE_CAP = Decimal(160), Decimal(50)  # per room per night, per ride (Handbook section 7)
_ALCOHOL = re.compile(
    r"\b(?:beers?|\w*bier|bi[eè]re|birra|cerveza|pivo|lager|ale|stout|cider|cidre|radler|wine|(?:\w*(?<!sch))wein|vin|vino|sekt|prosecco|"
    r"champagne|champagner|cava|spritz|aperol|gin|rum|vodka|wodka|whiske?y|tequila|brandy|cognac|schnaps|liqueur|lik[öo]r|sangria|"
    r"cocktail|martini|mojito|negroni|sake)\b", re.IGNORECASE)
_NOT_ALCOHOL = re.compile(
    r"alcohol[- ]?free|non[- ]?alcoholic|alkoholfrei|sans alcool|sin alcohol|analcolic|\b0[.,]0\s?%|(?:ginger|root) (?:beer|ale)|"
    r"(?:prawn|shrimp) cocktail|battered", re.IGNORECASE)


def _is_alcohol(item: str, named: list[str]) -> bool:
    if any(n.strip() and n.strip().casefold() in item.casefold() for n in named):
        return True
    return bool(_ALCOHOL.search(item)) and not _NOT_ALCOHOL.search(item)


def _parse_receipt(text: str) -> dict | None:
    """Items, currency, nights and rooms of a receipt. None unless every line is understood and the items add up to the total."""
    parts = re.split(r"^-{5,}\s*$", text, flags=re.MULTILINE)
    total = re.search(r"^TOTAL\s+([A-Z]{3})\s+(\d+\.\d\d)\s*$", text, flags=re.MULTILINE)
    if len(parts) != 3 or not total:
        return None
    lines = [line for line in parts[1].splitlines() if line.strip()]
    matches = [re.fullmatch(r"\s*(.+?)\s+(\d+\.\d\d)\s*", line) for line in lines]
    if not matches or None in matches:
        return None
    items = [(m[1], Decimal(m[2])) for m in matches]
    if sum(amount for _, amount in items) != Decimal(total[2]):
        return None
    nights, rooms = re.search(r"Nights:\s*(\d+)", text), re.search(r"(\d+)\s+rooms\b", text, re.IGNORECASE)
    return {"items": items, "currency": total[1], "total": Decimal(total[2]),
            "nights": int(nights[1]) if nights else 1, "rooms": int(rooms[1]) if rooms else 1}


@tool
def calculate_care_cap(claim_id: str, event: Event, departure_delay_min: int | None = None, flight_date: str = "",
                       alcohol_items: list[str] | None = None) -> dict:
    """Care reimbursement for a claim IF care is owed (Claims Handbook section 7). It doesn't decide whether it is owed.

    Reads the claim's receipts, removes alcohol, converts to EUR at the flight month's rate, applies the meal, hotel and
    transport caps and rounds the total. departure_delay_min comes from get_flight and is required for a delay.
    flight_date: give the booking's date when the claim form has it wrong. alcohol_items: names of alcoholic items on the
    receipts that receipts[].alcohol_excluded missed, such as a brand of beer.
    needs_review lists expenses that were left OUT because a receipt couldn't be understood: check them, don't ignore them."""
    claim = load_claim(claim_id)
    if "error" in claim:
        return claim
    if event == "delay" and departure_delay_min is None:
        return {"error": "A delay needs departure_delay_min from get_flight"}
    flight_date = flight_date or claim["flight_date"]
    if not is_date(flight_date):
        return {"error": f"{flight_date!r} is not a date written as YYYY-MM-DD"}
    long_wait = event != "delay" or departure_delay_min >= 240
    meal_cap = Decimal(25 if long_wait else 12) * len(claim["passengers"])

    meals = hotel = transport = Decimal(0)
    receipts, needs_review, seen = [], [], set()
    for expense in claim["expenses"]:
        kind, name = expense["type"], expense.get("receipt")
        entry = {"type": kind, "receipt": name}
        receipts.append(entry)
        if not name:
            entry["problem"] = "no receipt, so nothing is reimbursed"
            continue
        if name in seen:
            entry["problem"] = "this receipt was already counted"
            continue
        seen.add(name)
        attachment = load_attachment(name)
        parsed = _parse_receipt(attachment["text"]) if attachment.get("readable") else None
        rate = units_per_eur(parsed["currency"], flight_date[:7]) if parsed else None
        if not parsed:
            entry["problem"] = attachment.get("error") or "the receipt's lines and total couldn't be matched"
        elif rate is None:
            entry["problem"] = f"no {parsed['currency']} rate for {flight_date[:7]}"
        elif kind not in ("meal", "hotel", "taxi", "transport"):
            entry["problem"] = f"no care rule for expense type {kind!r}"
        if "problem" in entry:
            needs_review.append(entry)
            continue
        alcohol = [(item, amount) for item, amount in parsed["items"] if _is_alcohol(item, alcohol_items or [])]
        allowed = [amount / rate for item, amount in parsed["items"] if (item, amount) not in alcohol]
        if kind == "meal":
            meals += sum(allowed)
        elif kind == "hotel":
            hotel += min(sum(allowed), HOTEL_CAP * parsed["nights"] * parsed["rooms"])
        else:
            transport += sum(min(ride, RIDE_CAP) for ride in allowed)  # one line per ride
        entry.update(currency=parsed["currency"], receipt_total=float(parsed["total"]), eur_before_caps=round(float(sum(allowed)), 2),
                     alcohol_excluded=[{"item": item, "amount": float(amount)} for item, amount in alcohol])
        if Decimal(str(expense["amount"])) != parsed["total"]:
            entry["note"] = f"the form says {expense['amount']}; the receipt was used"
    total = (min(meals, meal_cap) + hotel + transport).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"claim_id": claim["claim_id"], "total_eur": float(total), "meal_cap_eur": float(meal_cap), "passengers": len(claim["passengers"]),
            "receipts": receipts, "needs_review": needs_review}


# ------------------------------------------------------------------ payout details
def iban_checksum_ok(iban: str) -> bool:
    """ISO 13616: move the first four characters to the end, turn letters into numbers (A=10 ... Z=35), divide by 97: remainder 1."""
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", iban):
        return False
    return int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1


@tool
def validate_payout_details(claim_id: str) -> dict:
    """Check the bank details on a claim (Claims Handbook section 9): the IBAN checksum for SEPA, or the BIC and account number for SWIFT.

    valid is true, false (problems says what is wrong: ask the claimant, never correct it yourself) or null when a person must
    look. It checks the details only, not whether the account holder may be paid."""
    claim = load_claim(claim_id)
    if "error" in claim:
        return claim
    payout = claim.get("payout")
    payout = payout if isinstance(payout, dict) else {}

    def field(name: str) -> str:
        return re.sub(r"\s", "", str(payout.get(name) or "")).upper()

    method, problems = field("method"), []
    if method == "SEPA":
        account = field("iban")
        if not account:
            problems.append("The IBAN is missing")
        elif not iban_checksum_ok(account):
            problems.append("The IBAN fails its checksum")
    elif method == "SWIFT":
        account = field("account_number")
        if not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", field("swift_bic")):
            problems.append("The BIC is missing or not 8 or 11 characters in the right format")
        if not re.fullmatch(r"[A-Z0-9]+", account):
            problems.append("The account number is missing or has invalid characters")
    elif method:
        return {"claim_id": claim["claim_id"], "method": method, "valid": None,
                "problems": [f"{method} can't be checked here. A voucher needs the passenger's written consent (Handbook section 9)"]}
    else:
        return {"claim_id": claim["claim_id"], "method": None, "valid": False, "problems": ["There are no payout details"]}
    return {"claim_id": claim["claim_id"], "method": method, "valid": not problems, "problems": problems,
            "account_holder": payout.get("account_holder"), "account_ending": account[-4:] or None}
