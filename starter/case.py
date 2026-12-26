"""One claim and its records, as the rules read them. Nothing here is a tool.

A rule never guesses. When the records are missing or contradict each other it calls case.ask(...), which stops the review with a
question for a Claims Officer. Some questions have a fallback: what the handbook or BACKLOG.md says to do when the officer has
nothing to add. That path is taken only when the topic is listed in `unanswered`."""
from __future__ import annotations

import re
import unicodedata

from starter.sources import load_claim
from starter.tools import find_booking, get_flight


class Unresolved(Exception):
    """The records don't settle the claim: a Claims Officer must be asked."""

    def __init__(self, topic: str, question: str, has_fallback: bool):
        super().__init__(question)
        self.topic, self.question, self.has_fallback = topic, question, has_fallback


class Case:
    def __init__(self, claim_id: str, unanswered: frozenset[str] = frozenset()):
        self.claim = load_claim(claim_id)
        self.error = self.claim.get("error")
        self.unanswered = unanswered
        self.facts: list[str] = []
        if self.error:
            return
        self.agency = self.claim.get("agency")
        self.claimants = self.claim.get("passengers") or []
        self.booking = find_booking.invoke({"pnr": self.claim.get("booking_reference") or ""})
        self.segments = self.booking.get("segments", [])
        self._flights: dict[tuple, dict] = {}

    def ask(self, topic: str, question: str, has_fallback: bool = False) -> None:
        """Stop with a question, unless an officer was already asked and the approved fallback applies."""
        if has_fallback and topic in self.unanswered:
            self.note(f"Officer had nothing to add, so the fallback applies: {question}")
            return
        raise Unresolved(topic, question, has_fallback)

    def note(self, fact: str) -> None:
        if fact not in self.facts:
            self.facts.append(fact)

    def flight(self, flight_no: str, date: str) -> dict:
        """The operations record. A flight without one can't be judged."""
        key = (flight_no, date)
        if key not in self._flights:
            self._flights[key] = get_flight.invoke({"flight_no": flight_no, "dep_date_local": date})
        if not self._flights[key]["found"]:
            self.ask("no_flight_record", f"There is no operations record for {flight_no} on {date}. What happened to this flight?")
        return self._flights[key]


# ------------------------------------------------------------------ names
def plain(text: str) -> str:
    """Lower case, without accents or punctuation, so that "Novák" equals "NOVAK"."""
    letters = unicodedata.normalize("NFKD", text or "").casefold()
    return " ".join(re.findall(r"\w+", "".join(c for c in letters if not unicodedata.combining(c))))


def same_person(first_a: str, last_a: str, first_b: str, last_b: str) -> bool:
    """Handbook section 10: the last name matches and the first name starts with the same three letters."""
    if not plain(last_a) or plain(last_a) != plain(last_b):
        return False
    a, b = plain(first_a), plain(first_b)
    return bool(a) and (a == b or (len(a) >= 3 and a[:3] == b[:3]))


def full_name(person: dict) -> str:
    return f"{person.get('first_name') or ''} {person.get('last_name') or ''}".strip()
