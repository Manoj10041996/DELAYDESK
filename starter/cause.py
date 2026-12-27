"""What caused a disruption, and is it proven to be extraordinary? Claims Handbook section 6.

The burden of proof is on Corvia. A defence holds only with the evidence the handbook names. When the evidence sources cover the
event and show nothing, it fails. When a source has a gap, an officer is asked first; if they have nothing to add, it fails."""
from __future__ import annotations

import re

from starter.case import Case
from starter.evidence import check_atfm, get_metar, search_occ_log
from starter.tools import MAX_SECTORS_BACK, get_inbound_flight

# delay_code_guide.md and the table in section 6. Codes that aren't listed are never extraordinary.
FAMILY = {
    **dict.fromkeys(["71", "72", "73", "75", "76", "77", "84"], "weather"), **dict.fromkeys(["81", "82", "83", "89"], "atc"),
    **dict.fromkeys([str(n) for n in range(41, 49)], "technical"), "85": "security", "51": "bird", "93": "inbound", "98": "own_strike",
}
EXTRAORDINARY = {"weather": "EXTRAORDINARY_WEATHER", "atc": "EXTRAORDINARY_ATC", "security": "EXTRAORDINARY_SECURITY",
                 "bird": "EXTRAORDINARY_BIRD_STRIKE"}
WORDS = {  # how the OCC describes each cause
    "bird": r"bird ?strike|bird hit",
    "own_strike": r"\b(?:crew|own staff|pilots?|cabin)\b.*\b(?:strike|walk-?out|industrial)|\b(?:strike|walk-?out|industrial)\b.*\b(?:own|our)\b",
    "atc": r"\bATC\b|\bATFM\b|\bCTOT\b|\bair traffic\b",
    "security": r"\bsecurity\b|evacuat|\bunattended\b|\bbomb\b",
    "weather": r"\bfog\b|\bLVP\b|\bsnow|thunderstorm|de-?icing|\bstorm|\bweather\b(?! radar)|\bWX\b(?! radar)",
    "technical": r"\bAOG\b|\bfault|\bINOP\b|\bMEL\b|\bleak|\bhyd|\bvalve|\bdefect|\bfailure\b|\btechnical\b|\bsensor\b|\boil pressure\b|\bAPU\b",
}
OFFICER_PROOF = "a Claims Officer confirmed the evidence"
CORRECTION = re.compile(r"actual cause|recode|cause differs", re.IGNORECASE)


def families(text: str) -> set[str]:
    """The kinds of cause an OCC note mentions. An inspection after a bird strike is still a bird strike."""
    found = {name for name, words in WORDS.items() if re.search(words, text or "", re.IGNORECASE)}
    return {"bird"} if "bird" in found else found


def previous_sectors(flight_no: str, date: str) -> dict:
    return get_inbound_flight.invoke({"flight_no": flight_no, "dep_date_local": date})


def log_notes(flight_no: str, date: str) -> list[str]:
    """What the duty log says about this flight's cause. Entries about another flight that only mention this one don't count."""
    log = search_occ_log.invoke({"flight_no": flight_no, "dep_date_local": date})
    return [e["text"] for e in log.get("entries", []) if e["text"].startswith(f"{flight_no} ") and re.search(r"\bcode \d\d\b", e["text"])]


def _occ_notes(flight: dict) -> list[str]:
    return [note for note in (flight["remarks"], *log_notes(flight["flight_no"], flight["dep_date_local"])) if note]


def _identify(case: Case, flight: dict) -> tuple[str | None, str | None, str]:
    """(cause, what the station entered, explanation). The OCC is the authority when the two differ."""
    name = f"{flight['flight_no']} {flight['dep_date_local']}"
    codes = flight["delay_codes"]
    most = max((c["minutes"] for c in codes), default=0)
    main = {c["iata_code"] for c in codes if c["minutes"] == most}
    kinds = {FAMILY.get(code) for code in main}
    if len(kinds) > 1:
        case.ask("main_cause", f"{name}: codes {' and '.join(sorted(main))} have the same number of minutes. Which one was the main cause?")
    station = kinds.pop() if kinds else None
    code_text = f"station code {'/'.join(sorted(main))}" if main else "no delay code"

    notes = _occ_notes(flight)
    if any(CORRECTION.search(n) for n in notes):
        said = set()
        for note in notes:
            for clause in re.findall(r"actual cause\b[:\s]*([^;.]+)", note, re.IGNORECASE):
                said |= families(clause)
        if len(said) != 1:
            case.ask("occ_cause", f"{name}: the OCC corrected the cause, but the note isn't clear. What was the actual cause? {notes[0]}")
        cause = said.pop()
        return cause, station, f"{name}: {code_text}, but the OCC says the actual cause was {cause}"

    said = set().union(*(families(n) for n in notes)) if notes else set()
    if station in (None, "inbound"):
        # Codes such as 96 (operations control) don't name a cause: "look at the reason behind the decision".
        proven_kinds = said & set(EXTRAORDINARY)
        if station is None and proven_kinds:
            if len(said) > 1:
                case.ask("occ_cause", f"{name}: the OCC notes mention several causes ({', '.join(sorted(said))}). Which one was it?")
            return said.pop(), station, f"{name}: {code_text}; the OCC names the cause"
        return station, station, f"{name}: {code_text}"
    log_kinds = {FAMILY.get(c) for n in notes for c in re.findall(r"\bcode (\d\d)\b", n)}
    if any(families(n) and station not in families(n) for n in notes) or (log_kinds and log_kinds != {station}):
        case.ask("occ_cause", f"{name}: the station and the OCC disagree about the cause ({code_text}). What was it? {notes[0]}")
    return station, station, f"{name}: {code_text}"


def _weather_proof(case: Case, flight: dict, ref: dict) -> str | None:
    atfm, metar = check_atfm.invoke(ref), get_metar.invoke(ref)
    proof = [f"ATFM regulation {r['regulation_id']} (W) at {r['location']}" for r in atfm["regulations"]
             if r["reason_code"] == "W" and r["where"] in ("origin", "destination")]
    proof += [f"METAR {a['station']} shows {', '.join(a['phenomena'])}" for a in metar["airports"] if a["phenomena"]]
    if proof:
        return "; ".join(proof)
    main = {c["iata_code"] for c in flight["delay_codes"]}
    if main & {"73"}:
        places = set()  # bad weather en route: no source covers it
    else:
        places = {"destination"} if main & {"72", "84"} else {"origin"}
    covered = {a["role"] for a in metar["airports"] if a["coverage"] == "full"}
    if not places or not places <= covered or not atfm["feed_covers_window"]:
        if case.ask("evidence", f"{ref['flight_no']} {ref['dep_date_local']}: weather is given as the cause, but the weather records have a gap. "
                                "Is there other proof of fog, snow or thunderstorms?", has_fallback=True, yes_no=True):
            return OFFICER_PROOF
    return None


def _atc_proof(case: Case, flight: dict, ref: dict) -> str | None:
    atfm = check_atfm.invoke(ref)
    proof = [f"ATFM regulation {r['regulation_id']} ({r['reason_code']}) at {r['location']}" for r in atfm["regulations"] if r["reason_code"] in "ISCW"]
    if not proof and not atfm["feed_covers_window"]:
        if case.ask("evidence", f"{ref['flight_no']} {ref['dep_date_local']}: air traffic control is given as the cause, but the regulation feed "
                                "doesn't cover that time. Was a regulation in force?", has_fallback=True, yes_no=True):
            return OFFICER_PROOF
    return "; ".join(proof) or None


def _occ_proof(case: Case, flight: dict, kind: str) -> str | None:
    notes = _occ_notes(flight)
    for note in notes:
        if kind in families(note) and (kind != "bird" or re.search(r"inspect|borescope", note, re.IGNORECASE)):
            return f"OCC: {note}"
    event = "the security event" if kind == "security" else "a bird strike and the mandatory inspection"
    confirmed = case.ask("evidence", f"{flight['flight_no']} {flight['dep_date_local']}: the OCC records don't confirm {event}. Did it happen?",
                         has_fallback=True, yes_no=True)
    return OFFICER_PROOF if confirmed else None


def _direct(case: Case, flight: dict, cause: str | None) -> str | None:
    """The proof that this flight's own cause was extraordinary, or None when the defence fails."""
    if cause not in EXTRAORDINARY:
        return None
    ref = {"flight_no": flight["flight_no"], "dep_date_local": flight["dep_date_local"]}
    if cause in ("security", "bird"):
        return _occ_proof(case, flight, cause)
    proof = (_weather_proof if cause == "weather" else _atc_proof)(case, flight, ref)
    if not proof and flight["status"] == "CANCELLED":  # BACKLOG.md, assumption 4: the evidence window is provisional
        if case.ask("evidence", f"{ref['flight_no']} {ref['dep_date_local']} was cancelled because of {cause}, but nothing around the "
                                "cancellation time proves it. Is there other proof?", has_fallback=True, yes_no=True):
            return OFFICER_PROOF
    return proof


def _inbound_proof(case: Case, flight: dict, why: list[str]) -> str | None:
    """Follow the aircraft back (C-826/19) to the sector where the delay began."""
    name = f"{flight['flight_no']} {flight['dep_date_local']}"
    chain = previous_sectors(flight["flight_no"], flight["dep_date_local"])
    for sector in chain["previous_sectors"]:
        earlier = case.flight(sector["flight_no"], sector["dep_date_local"])
        cause, _, explanation = _identify(case, earlier)
        why.append(f"previous sector {explanation}")
        if cause == "inbound":
            continue
        proof = _direct(case, earlier, cause)
        late = sector["door_open_after_next_sched_dep_min"]
        if proof and cause != "bird" and (late is None or late <= 0):
            linked = case.ask("evidence", f"{name}: the previous sector {sector['flight_no']} was affected by {cause}, but the aircraft arrived in time "
                                          "for this flight. Did that cause this delay?", has_fallback=True, yes_no=True)
            return proof if linked else None
        return proof
    if len(chain["previous_sectors"]) >= MAX_SECTORS_BACK:
        why.append("no other cause within three sectors, the most the handbook allows")
        return None
    case.ask("evidence", f"{name}: a late inbound aircraft is given as the cause, but it can't be traced back. {chain['chain_ended']}. "
                         "Why was the aircraft late?", has_fallback=True)
    return None


def disruption_cause(case: Case, flight_no: str, date: str) -> dict:
    """Is the disruption of this flight excused? reason is set when section 6 names a code for the answer, otherwise null."""
    flight = case.flight(flight_no, date)
    cause, station, explanation = _identify(case, flight)
    why = [explanation]
    proof = _inbound_proof(case, flight, why) if cause == "inbound" else _direct(case, flight, cause)
    if proof:
        why.append(proof)
        reason = "EXTRAORDINARY_KNOCK_ON" if cause == "inbound" else EXTRAORDINARY[cause]
    else:
        why.append("extraordinary circumstances are not proven" if cause in (*EXTRAORDINARY, "inbound") else "this cause is not extraordinary")
        reason = {"weather": "NOT_EXTRAORDINARY_TECHNICAL"}.get(station) or ("NOT_EXTRAORDINARY_OWN_STRIKE" if cause == "own_strike" else None)
    for line in why:
        case.note(line)
    return {"flight": f"{flight_no} {date}", "cause": cause, "extraordinary": bool(proof), "reason": reason, "why": why}
