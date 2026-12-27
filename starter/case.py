"""One claim and its records, as the rules read them. Nothing here is a tool.

A rule never guesses. When the records are missing or contradict each other it calls case.ask(...), which stops the review with a
question for a Claims Officer. `answers` holds what the officer said, by question: True, False, the option they chose, or None when the
answer settled nothing. A yes, a no or an option counts only for questions that offer it. Otherwise the fallback applies, if the
handbook or BACKLOG.md has one; if not, the question stays open and the claim is held."""
from __future__ import annotations

import re
import unicodedata

from starter.sources import load_claim
from starter.tools import find_booking, get_flight


class Unresolved(Exception):
    """The records don't settle the claim: a Claims Officer must be asked."""

    def __init__(self, topic: str, question: str, has_fallback: bool, yes_no: bool = False, options: dict[str, str] | None = None,
                 needs_rule: bool = False):
        super().__init__(question)
        self.topic, self.question, self.has_fallback, self.yes_no = topic, question, has_fallback, yes_no
        self.options, self.needs_rule = options, needs_rule


class Case:
    def __init__(self, claim_id: str, answers: dict[str, bool | str | None] | None = None):
        self.claim = load_claim(claim_id)
        self.error = self.claim.get("error")
        self.answers = answers or {}
        self.facts: list[str] = []
        if self.error:
            return
        self.agency = self.claim.get("agency")
        self.claimants = self.claim.get("passengers") or []
        self.booking = find_booking.invoke({"pnr": self.claim.get("booking_reference") or ""})
        self.segments = self.booking.get("segments", [])
        self._flights: dict[tuple, dict] = {}

    def ask(self, topic: str, question: str, has_fallback: bool = False, yes_no: bool = False, options: dict[str, str] | None = None,
            needs_rule: bool = False) -> bool | str | None:
        """Stop with a question, unless an officer already settled it: their yes or no, their option, or None when the approved
        fallback applies. options: what a rule or the records allow, by name. needs_rule: the officer must also quote the rule that
        makes it so. Keep amounts that depend on the model out of the question: it identifies the answer."""
        answer = self.answers.get(question)
        if options and answer in options:
            self.note(f"Officer answered {answer} ({options[answer]}): {question}")
            return answer
        if yes_no and answer is not None:
            self.note(f"Officer answered {'yes' if answer else 'no'}: {question}")
            return answer
        if has_fallback and question in self.answers:
            self.note(f"Officer had nothing to add, so the fallback applies: {question}")
            return None
        raise Unresolved(topic, question, has_fallback, yes_no, options, needs_rule)

    def hold(self, topic: str, question: str) -> None:
        """The officer answered, but no rule says what follows from that answer."""
        raise Unresolved(topic, question, False)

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
