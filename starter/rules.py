"""The decision rules of Claims Handbook v5, in code. The model can call them, but it can't change what they return.

Each tool takes a claim id and reads every fact itself, so a wrong number from the model has nowhere to go."""
from __future__ import annotations

import re
from contextlib import closing

from langchain.tools import ToolRuntime, tool

from starter.case import Case, Unresolved, full_name, plain, same_person
from starter.cause import disruption_cause
from starter.finance import EU_EEA_CH, calculate_care_cap, calculate_compensation_band, check_payment_history, great_circle_km
from starter.sources import is_date, load_attachment, minutes_between, open_db
from starter.tools import calculate_delay_minutes


def _answer(claim_id: str, rule, runtime: ToolRuntime | None = None) -> dict:
    """Run one rule for the model: its result, a question for the officer, or an error. Uses what the officer said about this claim."""
    state = runtime.state if runtime else {}
    answers = {q: a["value"] for q, a in (state.get("answers") or {}).items()} if state.get("claim_id") == claim_id else {}
    case = Case(claim_id, answers)
    if case.error:
        return {"error": case.error}
    try:
        return {"claim_id": case.claim["claim_id"], **rule(case), "facts": case.facts}
    except Unresolved as doubt:
        return {"claim_id": case.claim["claim_id"], "held" if doubt.question in answers else "needs_officer": True, "question": doubt.question,
                "facts": case.facts}


# ------------------------------------------------------------------ steps 2 and 3: who is claiming
def power_of_attorney_problem(case: Case) -> str | None:
    """Step 2. What is missing, or None when the power of attorney covers this claim."""
    if not case.agency:
        return None
    agency, problems, unclear = case.agency.get("name") or "", [], []
    for name in case.claim.get("attachments") or []:
        document = load_attachment(name)
        if document.get("found") and not document["readable"]:
            unclear.append(f"{name}: {document['error']}")
            continue
        text = document.get("text", "")
        if not re.search(r"power of attorney|vollmacht", text, re.IGNORECASE):
            continue
        words = f" {plain(text)} "
        missing = [full_name(p) for p in case.claimants if f" {plain(full_name(p))} " not in words]
        if not plain(agency) or f" {plain(agency)} " not in words:
            missing.append(f"the intermediary {agency}")
        if f" {plain(case.claim.get('booking_reference'))} " not in words:
            missing.append("the booking reference")
        if missing:
            problems.append(f"{name} doesn't name {', '.join(missing)}")
        elif not re.search(r"^\W*(?:signed|signature|unterschrieben|unterschrift)\b", text, re.IGNORECASE | re.MULTILINE):
            unclear.append(f"{name}: no signature found")
        else:
            case.note(f"{name} authorises {agency}")
            return None
    if unclear:
        if case.ask("power_of_attorney", f"Is there a valid power of attorney for {agency}? It can't be confirmed from {'; '.join(unclear)}", yes_no=True):
            return None
    return "; ".join(problems) or f"{agency} sent no power of attorney"


def match_claimants(case: Case) -> tuple[list[dict], str | None]:
    """Step 3. The booked passenger behind each claimant, or the problem. One stranger stops the claim (BACKLOG.md, assumption 6)."""
    if not case.booking["found"]:
        return [], f"Booking {case.claim.get('booking_reference')!r} doesn't exist"
    if not case.claimants:
        return [], "The claim names no passenger"
    free, matched = list(case.booking["passengers"]), []
    exact_first = sorted(case.claimants, key=lambda c: plain(full_name(c)) not in [plain(full_name(p)) for p in free])
    for claimant in exact_first:
        found = [p for p in free if plain(full_name(p)) == plain(full_name(claimant))][:1] or [
            p for p in free if same_person(claimant.get("first_name"), claimant.get("last_name"), p["first_name"], p["last_name"])]
        if not found:
            return [], f"{full_name(claimant)} isn't on booking {case.booking['booking']['pnr']}"
        if len(found) > 1:
            case.ask("which_passenger", f"Which passenger is {full_name(claimant)}: {' or '.join(full_name(p) for p in found)}?")
        free.remove(found[0])
        matched.append(found[0])
    return matched, None


def authorization(case: Case) -> dict:
    if problem := power_of_attorney_problem(case):
        return {"authorized": False, "outcome": "NEED_INFO", "reason": "MISSING_POA", "why": problem}
    passengers, problem = match_claimants(case)
    if problem:
        return {"authorized": False, "outcome": "NEED_INFO", "reason": "BOOKING_NOT_FOUND", "why": problem}
    return {"authorized": True, "outcome": None, "reason": None, "why": None, "pax_no": sorted(p["pax_no"] for p in passengers)}


@tool
def validate_claimant_authorization(claim_id: str, runtime: ToolRuntime = None) -> dict:
    """Rule check: may this person or company claim (Claims Handbook section 2, steps 2 and 3)?

    Checks an intermediary's power of attorney, then matches every claimant to a passenger on the booking.
    authorized false gives the outcome and reason to use. needs_officer true means the records don't settle it."""
    return _answer(claim_id, authorization, runtime)


# ------------------------------------------------------------------ steps 1 and 4 to 6: is the claim in scope?
DAY = 24 * 60


def time_limit_passed(case: Case) -> bool:
    """Step 1. Three years from the scheduled flight date. The booking, not the form, says which flight it is."""
    flown = case.segments[0]["dep_date"] if case.segments else case.claim.get("flight_date") or ""
    received = (case.claim.get("received_utc") or "")[:10]
    if not is_date(flown) or not is_date(received):
        return not case.ask("dates", f"The claim's dates can't be read (flight {flown!r}, received {received!r}). Was it filed within three years?", yes_no=True)
    deadline = f"{int(flown[:4]) + 3}{flown[4:]}"
    case.note(f"Flight on {flown}, claim received on {received}")
    return received > deadline


def payments(pnr: str) -> list[dict]:
    history = check_payment_history.invoke({"pnr": pnr})
    return history["settled"] + history["returned"] + history["uncertain"]


def payments_for_this_flight(case: Case) -> list[dict]:
    flights = {(s["flight_no"], s["dep_date"]) for s in case.segments} | {(r["new_flight"], r["new_date"]) for r in case.booking["rebookings"]}
    return [p for p in payments(case.booking["booking"]["pnr"]) if (p["flight_no"], p["flight_date"]) in flights and p["status"] != "RETURNED"]


def already_compensated(case: Case) -> set[int]:
    """Step 5. The passengers whose compensation for this flight has arrived. A returned payment never did."""
    paid = set()
    for payment in payments_for_this_flight(case):
        if payment["type"] != "EU261_COMP":
            continue
        who = [p for p in case.booking["passengers"]
               if same_person(payment["pax_first_name"], payment["pax_last_name"], p["first_name"], p["last_name"])]
        label = f"Payment {payment.get('payment_id', '')} of EUR {payment['amount_eur']} ({payment['status']})"
        if payment["status"] != "SETTLED" or len(who) != 1:
            case.ask("past_payment", f"{label} on this booking is unclear. Was compensation for this flight already received, and by whom?")
        case.note(f"{label} already compensated {full_name(who[0])}")
        paid.add(who[0]["pax_no"])
    return paid


def country(iata: str) -> str | None:
    with closing(open_db("ops")) as con:
        row = con.execute("select country from airports where iata = ?", (iata,)).fetchone()
    return row["country"] if row else None


def out_of_scope(case: Case) -> str | None:
    """Step 6 and section 3.2. The reason when another carrier operated the flight."""
    carriers = {case.flight(s["flight_no"], s["dep_date"])["operating_carrier"] for s in case.segments}
    if carriers == {"CVR"}:
        return None
    if "CVR" in carriers or len(carriers) != 1:
        case.ask("mixed_carriers", "Corvia operated only part of this journey. Which carrier is responsible for the disruption?")
    case.note(f"Operated by {carriers.pop()}, not by Corvia")
    return "OPERATED_BY_PARTNER" if country(case.segments[0]["origin"]) in EU_EEA_CH else "NOT_IN_SCOPE"


# ------------------------------------------------------------------ steps 7 and 8: what happened to one passenger
def arrival_delay(case: Case, pax_no: int) -> dict:
    return calculate_delay_minutes.invoke({"pnr": case.booking["booking"]["pnr"], "pax_no": pax_no})


def _delay_on_the_original_flight(case: Case, pax_no: int) -> int | None:
    """The passenger chose another flight, yet the boarding record says they boarded the original one. If an officer confirms the
    boarding record, section 4.1 applies as usual. If not, no rule says which schedule to measure against (BACKLOG.md, Known risk)."""
    key = (case.segments[-1]["flight_no"], case.segments[-1]["dep_date"])
    move = _rebooking(case, pax_no, key, "VOLUNTARY_CHANGE")
    if not move:
        return None
    question = (f"Passenger {pax_no} chose to change from {' '.join(key)} to {move['new_flight']} {move['new_date']}, but the boarding record says "
                f"they boarded {' '.join(key)}. Did they fly on {' '.join(key)} after all?")
    if not case.ask("voluntary_change", question, yes_no=True):
        case.hold("voluntary_change", question)
    flight = case.flight(*key)
    return minutes_between(flight["sched_arr_utc"], flight["first_door_open_utc"])


def _rebooking(case: Case, pax_no: int, flight: tuple, reason: str) -> dict | None:
    return next((r for r in case.booking["rebookings"]
                 if (r["pax_no"], r["orig_flight"], r["orig_date"], r["reason"]) == (pax_no, *flight, reason)), None)


SECTION_4_4 = {  # the handbook's table: the only reasons for not boarding that it has a rule for
    "INVOLUNTARY": "section 4.4: oversold, no seat",
    "VOLUNTARY": "section 4.4: volunteer who accepted an offer",
    "DOCS": "section 4.4: no valid visa, passport or entry permit",
    "GATE_CLOSED": "section 4.4: reached the gate after it closed",
}


def _refused(reason: str) -> dict:
    return {"kind": "refused", "reason": reason, "cause_flight": None}


def passenger_event(case: Case, pax_no: int) -> dict:
    """What disrupted this passenger's journey, taken from the boarding record of each booked flight in turn.

    kind is refused, cancellation, denied_boarding or delay. cause_flight is the flight whose cause matters."""
    previous = None
    for segment in case.segments:
        key = (segment["flight_no"], segment["dep_date"])
        name = " ".join(key)
        flight = case.flight(*key)
        record = next((b for b in case.booking["boarding"] if b["pax_no"] == pax_no and (b["flight_no"], b["dep_date"]) == key), None)
        if record is None:
            case.ask("boarding_record", f"There is no boarding record for passenger {pax_no} on {name}. Were they on the flight?")
        cancelled, boarded, note = flight["status"] == "CANCELLED", record["boarded"], record["note"] or ""
        if cancelled != (boarded == "-") or boarded not in ("Y", "N", "-"):
            case.ask("boarding_record", f"{name} is {flight['status']} in operations, but the boarding record says {boarded!r}. Which is right?")
        if cancelled:
            return {"kind": "cancellation", "cause_flight": key}
        if boarded == "Y":
            previous = key
            continue
        denied = record["denied_boarding"]
        unexplained = f"Passenger {pax_no} did not board {name}, and the record doesn't say why" \
                      f"{f' ({note})' if note else ', although they had checked in'}. What happened?"
        if unexplained in case.answers:
            denied = case.ask("boarding_record", unexplained, options=SECTION_4_4)
        if denied == "INVOLUNTARY":
            return {"kind": "denied_boarding", "cause_flight": key}
        if denied in ("VOLUNTARY", "DOCS", "GATE_CLOSED"):
            return _refused({"VOLUNTARY": "VOLUNTARY_DENIED_BOARDING", "DOCS": "DENIED_BOARDING_DOCUMENTS", "GATE_CLOSED": "NOT_PRESENTED"}[denied])
        if denied == "NONE" and previous and _rebooking(case, pax_no, key, "MISSED_CONNECTION"):
            case.note(f"Missed the connection {name} after {' '.join(previous)}")
            return {"kind": "delay", "cause_flight": previous, "missed": key}
        if denied == "NONE" and re.search(r"gate.*\bclosed\b", note, re.IGNORECASE):
            case.note(f"{name}: {note}")
            return _refused("NOT_PRESENTED")
        if denied == "NONE" and not note and not record["checked_in_utc"]:
            case.note(f"Passenger {pax_no} never checked in for {name}")
            return _refused("NOT_ON_FLIGHT")
        case.ask("boarding_record", unexplained, options=SECTION_4_4)
    return {"kind": "delay", "cause_flight": previous}


def notice_minutes(case: Case, flight: dict) -> int | None:
    return minutes_between(case.booking["first_cancellation_notice_utc"], flight["sched_dep_utc"])


def replacement(case: Case, pax_no: int, original: tuple, reason: str) -> dict | None:
    """The replacement flight's actual times against the original schedule, or None when nothing was offered."""
    move, last, seen = _rebooking(case, pax_no, original, reason), case.segments[-1], set()
    while move:
        key = (move["new_flight"], move["new_date"])
        flight = case.flight(*key)
        if flight["status"] != "CANCELLED" or key in seen:
            break
        seen.add(key)
        move = _rebooking(case, pax_no, key, "CANCELLATION")
    if not move:
        return None
    planned_departure = case.flight(*original)["sched_dep_utc"]
    planned_arrival = case.flight(last["flight_no"], last["dep_date"])["sched_arr_utc"]
    early, late = minutes_between(flight["off_block_utc"], planned_departure), minutes_between(planned_arrival, flight["first_door_open_utc"])
    if early is None or late is None:
        case.ask("replacement_times", f"The replacement {' '.join(key)} has no recorded departure or arrival time. When did it arrive?")
    return {"flight": " ".join(key), "departed_early_min": early, "arrived_late_min": late,
            "same_destination": flight["destination"] == last["destination"]}


# ------------------------------------------------------------------ steps 8 to 10: compensation for one passenger
def _amount(case: Case, event: str, late: int | None) -> dict:
    ends = {"origin": case.segments[0]["origin"], "destination": case.segments[-1]["destination"]}
    distance = great_circle_km.invoke(ends)
    if not distance["found"]:
        case.ask("distance", f"The distance can't be calculated: {distance['error']}. Which amount applies?")
    case.note(f"{ends['origin']} to {ends['destination']}: {distance['distance_km']} km")
    return calculate_compensation_band.invoke({**ends, "distance_km": distance["distance_km"], "event": event, "arrival_delay_min": late})


def _within_limits(notice: int, new: dict) -> bool:
    """Section 4.3. Fourteen days or more is decided before this."""
    if notice >= 7 * DAY:
        return new["departed_early_min"] <= 120 and new["arrived_late_min"] <= 240
    return new["departed_early_min"] <= 60 and new["arrived_late_min"] < 120


def passenger_result(case: Case, pax_no: int) -> dict:
    """{"amount", "reason", "event", "care", "late"}: what this passenger is owed. care says whether section 7 is worth checking.
    late: minutes behind the original arrival, or None when it wasn't measured."""
    event = passenger_event(case, pax_no)
    kind, late = event["kind"], None

    def none(reason: str, care: bool = True) -> dict:
        return {"amount": 0, "reason": reason, "event": event, "care": care, "late": late}

    if kind == "refused":
        return none(event["reason"], care=False)

    if kind == "delay":
        measured = arrival_delay(case, pax_no)
        late = measured["arrival_delay_min"]
        if late is None and "missed" not in event:
            late = _delay_on_the_original_flight(case, pax_no)
        if late is None:
            case.ask("arrival_delay", f"The arrival delay can't be measured. {measured['problem']}. How late did the passenger arrive?")
        case.note(f"Arrived {late} minutes after the original schedule at {case.segments[-1]['destination']}")
        if late < 180:
            own_connection = case.claim.get("issue_type") == "missed_connection" and len(case.segments) == 1
            return none("SEPARATE_BOOKINGS" if own_connection else "DELAY_UNDER_3H")  # BACKLOG.md, assumption 1
        if late == 180:  # section 4.1, and BACKLOG.md, assumption 5
            question = "The arrival delay is exactly 180 minutes. Is compensation due?"
            if case.ask("exactly_180", question, has_fallback=True, yes_no=True) is False:
                case.hold("exactly_180", question)  # no reason code in section 10 fits this refusal
    else:
        original = event["cause_flight"]
        new = replacement(case, pax_no, original, "CANCELLATION" if kind == "cancellation" else "DENIED_BOARDING")
        if new:
            late = new["arrived_late_min"]
            case.note(f"Replacement {new['flight']} left {abs(new['departed_early_min'])} minutes "
                      f"{'before' if new['departed_early_min'] > 0 else 'after'} the original departure and arrived {late} minutes late")
        exempt = False
        if kind == "cancellation":
            notice = notice_minutes(case, case.flight(*original))
            if notice is None:
                case.ask("notice", f"{' '.join(original)} was cancelled, but no notice to the passenger is on file. When were they told?")
            case.note(f"Cancellation notice {notice} minutes ({notice / DAY:.1f} days) before departure")
            if notice >= 14 * DAY:
                return none("CANCELLATION_NOTICE_14D")
            exempt = bool(new) and _within_limits(notice, new)
        if new and not new["same_destination"]:
            if exempt or _amount(case, kind, late)["reduction"]:
                case.ask("replacement_destination", f"The replacement {new['flight']} went to a different destination. How did the passenger get there, and when?")
            case.note(f"Replacement {new['flight']} went to a different destination; its times would change nothing")
        if exempt:
            return none("REROUTE_WITHIN_LIMITS")

    failed_defence = None
    if kind != "denied_boarding":  # section 6 excuses delays and cancellations only
        cause = disruption_cause(case, *event["cause_flight"])
        if cause["extraordinary"]:
            return {**none(cause["reason"]), "extraordinary": True}
        failed_defence = cause["reason"]
    band = _amount(case, kind, late)
    eligible = {"delay": "ELIGIBLE_DELAY", "cancellation": "ELIGIBLE_CANCELLATION", "denied_boarding": "ELIGIBLE_DENIED_BOARDING"}[kind]
    return {"amount": band["amount_per_passenger_eur"], "event": event, "care": True, "late": late,
            "reason": failed_defence or band["reduction"] or eligible}  # BACKLOG.md, assumption 7


def compensation(case: Case) -> dict:
    """Steps 1 to 10 in the handbook's order. The first check that decides the claim gives the reason."""
    def stop(outcome: str, reason: str) -> dict:
        return {"outcome": outcome, "reason": reason, "compensation_eur": 0, "passengers_compensated": 0, "care_event": None, "extraordinary": False,
                "passengers": []}

    if time_limit_passed(case):
        return stop("DENY", "TIME_LIMIT_EXPIRED")
    who = authorization(case)
    if not who["authorized"]:
        case.note(who["why"])
        return stop(who["outcome"], who["reason"])
    ticket = case.booking["booking"]["ticket_type"]
    if ticket.startswith("STAFF"):
        return stop("DENY", "STAFF_TICKET")
    if ticket not in ("REVENUE", "AWARD"):
        if not case.ask("ticket_type", f"Is a ticket of type {ticket!r} available to the public?", yes_no=True):
            return stop("DENY", "STAFF_TICKET")  # section 3.3
    paid = already_compensated(case)
    if paid >= set(who["pax_no"]):
        return stop("DENY", "ALREADY_PAID")
    if reason := out_of_scope(case):
        return stop("DENY", reason)

    results = [{"amount": 0, "reason": "ALREADY_PAID", "event": None, "care": False} if pax_no in paid else passenger_result(case, pax_no)
               for pax_no in who["pax_no"]]
    if len({(r["amount"], r["reason"]) for r in results}) > 1:
        listed = ", ".join(f"passenger {n}: EUR {r['amount']} {r['reason']}" for n, r in zip(who["pax_no"], results))
        question = f"The passengers have different results ({listed}). Should each get their own amount?"
        # Expenses aren't split per passenger, so they can't be divided when only some passengers are owed care.
        divisible = len({r["care"] for r in results}) == 1 or not case.claim.get("expenses")
        if case.ask("mixed_passengers", question, has_fallback=divisible, yes_no=divisible) is False:
            case.hold("mixed_passengers", question)  # no rule says what they should get instead
    main = max(results, key=lambda r: r["amount"])
    total = sum(r["amount"] for r in results)
    care = next((r["event"] for r in results if r["care"]), None)
    return {"outcome": "PAY" if total else "DENY", "reason": main["reason"], "compensation_eur": total,
            "passengers_compensated": sum(r["amount"] > 0 for r in results), "care_event": care,
            "extraordinary": any(r.get("extraordinary") for r in results),  # for A2: the main reason can hide one refused passenger
            "passengers": [{"pax_no": n, "amount": r["amount"], "reason": r["reason"], "late": r.get("late"),
                            "event": (r["event"] or {}).get("kind"), "flight": list((r["event"] or {}).get("cause_flight") or [])}
                           for n, r in zip(who["pax_no"], results)]}  # who gets what, for the payments and the letter


# ------------------------------------------------------------------ section 7: care
def care_amount(case: Case, event: str, delay: int | None, alcohol: tuple[str, ...]) -> float:
    """What the receipts add up to if care is owed, after the caps."""
    result = calculate_care_cap.invoke({"claim_id": case.claim["claim_id"], "event": event, "departure_delay_min": delay,
                                        "flight_date": case.segments[0]["dep_date"], "alcohol_items": list(alcohol)})
    if "error" in result:
        case.ask("care", f"Care can't be calculated: {result['error']}. What is owed?")
    if result["needs_review"]:
        problems = "; ".join(f"{r['receipt']}: {r['problem']}" for r in result["needs_review"])
        case.ask("receipts", f"Some receipts can't be used ({problems}). How much of them should be reimbursed?")
    return result["total_eur"]


def _departure_delays(case: Case, event: dict) -> list[int | None]:
    """How late the passenger departed, once for each flight they waited for."""
    flown = [(s["flight_no"], s["dep_date"]) for s in case.segments]
    missed = event.get("missed")
    if not missed:
        return [case.flight(*key)["departure_delay_min"] for key in flown]
    move = next(r for r in case.booking["rebookings"] if (r["orig_flight"], r["orig_date"], r["reason"]) == (*missed, "MISSED_CONNECTION"))
    onward = case.flight(move["new_flight"], move["new_date"])
    return [*(case.flight(*key)["departure_delay_min"] for key in flown[:flown.index(missed)]),
            minutes_between(case.flight(*missed)["sched_dep_utc"], onward["off_block_utc"])]


def care(case: Case, event: dict | None, alcohol: tuple[str, ...] = ()) -> dict:
    """Section 7. event comes from compensation(); None means the claim was refused before care could arise."""
    if event is None:
        return {"care_owed": False, "care_eur": 0.0}
    kind, claimed = event["kind"], bool(case.claim.get("expenses"))
    delays, threshold = [None], None
    if kind == "delay":
        delays = _departure_delays(case, event)
        threshold = _amount(case, "delay", 0)["article_7_2_window_min"]  # section 7 uses the same 2, 3 and 4 hours as section 5
        if not claimed:
            return {"care_owed": any(d is not None and d >= threshold for d in delays), "care_eur": 0.0}
        if None in delays:
            case.ask("departure_delay", "The departure delay isn't on record, and the care claimed depends on it. How late did the flight leave?")
    elif not claimed:
        return {"care_owed": True, "care_eur": 0.0}

    def total(names: tuple[str, ...]) -> float:
        amounts = {care_amount(case, kind, d, names) if threshold is None or d >= threshold else 0.0 for d in delays}
        if len(amounts) > 1:  # no answer settles this until a mentor gives a rule: no approved text says which delay counts (BACKLOG.md, Known risk)
            case.ask("care_connection", f"With a connection, the handbook doesn't say which departure delay counts for care ({delays} minutes). "
                                        "Which one should, and why? Your answer is kept for a mentor, and the claim stays on hold.")
        return amounts.pop()

    amount = total(())
    if alcohol and (without := total(tuple(alcohol))) != amount:
        if case.ask("alcohol", f"Are these alcoholic drinks: {', '.join(alcohol)}? They were not recognised automatically, and alcohol is never "
                               "reimbursed.", yes_no=True):
            amount = without
    if amount and any(p["type"] == "CARE" for p in payments_for_this_flight(case)):
        if not case.ask("past_care", f"Care for this flight was already paid or is being paid. Is another EUR {amount:.2f} owed?", yes_no=True):
            amount = 0.0
    if threshold is not None:
        case.note(f"Departure delay {'/'.join(map(str, delays))} minutes; care is owed from {threshold}")
    return {"care_owed": threshold is None or max(delays) >= threshold, "care_eur": amount}


@tool
def evaluate_disruption_cause(claim_id: str, runtime: ToolRuntime = None) -> dict:
    """Rule check: what caused the disruption, and does it excuse Corvia from compensation (Claims Handbook section 6)?

    Finds the flight that matters, lets the OCC overrule the station, demands evidence and follows a late inbound aircraft back.
    extraordinary true means no compensation; care may still be owed. flight is null when no cause has to be judged.
    needs_officer true means the records don't settle it."""
    def rule(case: Case) -> dict:
        who = authorization(case)
        if not who["authorized"]:
            return {"flight": None, "extraordinary": None, "why": [who["why"]]}
        event = passenger_event(case, who["pax_no"][0])
        if event["kind"] in ("refused", "denied_boarding"):
            return {"flight": None, "extraordinary": None, "why": ["Section 6 doesn't apply to this passenger's situation"]}
        return disruption_cause(case, *event["cause_flight"])

    return _answer(claim_id, rule, runtime)


@tool
def evaluate_compensation_eligibility(claim_id: str, runtime: ToolRuntime = None) -> dict:
    """Rule check: is compensation owed, and how much (Claims Handbook sections 2 to 6)?

    Runs the checks in the handbook's order and stops at the first that decides the claim. compensation_eur is the total for all
    passengers. Care is separate: use evaluate_care_eligibility. needs_officer true means the records don't settle it."""
    def rule(case: Case) -> dict:
        return {k: v for k, v in compensation(case).items() if k not in ("care_event", "passengers")}

    return _answer(claim_id, rule, runtime)


@tool
def evaluate_care_eligibility(claim_id: str, alcohol_items: list[str] | None = None, runtime: ToolRuntime = None) -> dict:
    """Rule check: are meals, hotel and transport reimbursed, and how much (Claims Handbook section 7)?

    Care is decided separately and can be owed when compensation is not. alcohol_items: names of alcoholic drinks you see on the
    receipts, such as a brand of beer. An officer confirms any that weren't recognised automatically.
    needs_officer true means the records don't settle it."""
    return _answer(claim_id, lambda case: care(case, compensation(case)["care_event"], tuple(alcohol_items or ())), runtime)


RULE_TOOLS = [validate_claimant_authorization, evaluate_disruption_cause, evaluate_compensation_eligibility, evaluate_care_eligibility]
