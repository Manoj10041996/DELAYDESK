"""The decision letter: templates T1 to T5 of letter_templates.md, filled in from the decision and the records.

The model writes none of it. A number appears only when the records gave it for the reason in the decision, so an officer's edit can't
put a wrong figure in a letter. Internal reason codes are never quoted. Letters are in German or English, as the templates ask."""
from __future__ import annotations

import re
from contextlib import closing

from starter.case import Case, Unresolved, full_name
from starter.rules import match_claimants
from starter.sources import is_date, open_db

APF = {
    "en": "If you disagree, you may contact the apf (Agentur für Passagier- und Fahrgastrechte, www.apf.gv.at), the Austrian body that handles "
          "complaints about Austrian airlines.",
    "de": "Wenn Sie nicht einverstanden sind, können Sie sich an die apf (Agentur für Passagier- und Fahrgastrechte, www.apf.gv.at) wenden, die "
          "österreichische Stelle für Beschwerden über österreichische Fluggesellschaften.",
}
CLOSING = {"en": "Kind regards,\nPassenger Claims Unit, Corvia Airways", "de": "Mit freundlichen Grüßen\nPassenger Claims Unit, Corvia Airways"}
ONLY_ENGLISH = "We can only write in German or English, so this letter is in English."
REGULATION = {"en": "Regulation (EC) No 261/2004", "de": "Verordnung (EG) Nr. 261/2004"}

# The airports table names the town an airport stands in, which passengers don't always recognise. German names where they differ.
PLACES = {
    "en": {"ATH": "Athens", "BRU": "Brussels", "MXP": "Milan", "OTP": "Bucharest"},
    "de": {"ATH": "Athen", "BRU": "Brüssel", "MXP": "Mailand", "OTP": "Bukarest", "CAI": "Kairo", "CPH": "Kopenhagen", "DEL": "Neu-Delhi", "FCO": "Rom",
           "LIS": "Lissabon", "LCA": "Larnaka", "MUC": "München", "PRG": "Prag", "TFS": "Teneriffa", "VIE": "Wien", "WAW": "Warschau", "ZRH": "Zürich"},
}
MONTHS = {"en": "January February March April May June July August September October November December".split(),
          "de": "Jänner Februar März April Mai Juni Juli August September Oktober November Dezember".split()}

SUBJECTS = {
    "T1": {"en": "Your claim {claim_id}: compensation approved", "de": "Ihr Antrag {claim_id}: Ausgleichszahlung genehmigt"},
    "T2": {"en": "Your claim {claim_id}: our decision", "de": "Ihr Antrag {claim_id}: unsere Entscheidung"},
    "T4": {"en": "Your claim {claim_id}: we need one more thing", "de": "Ihr Antrag {claim_id}: Wir brauchen noch etwas"},
    "T5": {"en": "Your claim {claim_id}", "de": "Ihr Antrag {claim_id}"},
}
SUBJECTS["T3"] = SUBJECTS["T2"]

# T2: the reason in plain words, then the article.
REFUSALS = {
    "DELAY_UNDER_3H": {
        "en": "{arrival} Compensation starts at a delay of 3 hours at arrival. (Articles 5 and 7 of {regulation}, as interpreted by the Court of Justice in "
              "joined cases C-402/07 and C-432/07.)",
        "de": "{arrival} Eine Ausgleichszahlung gibt es erst ab einer Verspätung von 3 Stunden bei der Ankunft. (Artikel 5 und 7 der {regulation} in der "
              "Auslegung des Gerichtshofs in den verbundenen Rechtssachen C-402/07 und C-432/07.)"},
    "CANCELLATION_NOTICE_14D": {
        "en": "We told you about the cancellation at least 14 days before the scheduled departure. (Article 5(1)(c)(i) of {regulation}.)",
        "de": "Wir haben Sie mindestens 14 Tage vor dem geplanten Abflug über die Annullierung informiert. (Artikel 5 Absatz 1 Buchstabe c Ziffer i der "
              "{regulation}.)"},
    "REROUTE_WITHIN_LIMITS": {
        "en": "Your flight was cancelled, but the replacement flight we offered left and arrived within the time limits set by law. (Article 5(1)(c) of "
              "{regulation}.)",
        "de": "Ihr Flug wurde annulliert, aber der angebotene Ersatzflug lag bei Abflug und Ankunft innerhalb der gesetzlichen Zeitgrenzen. (Artikel 5 "
              "Absatz 1 Buchstabe c der {regulation}.)"},
    "VOLUNTARY_DENIED_BOARDING": {
        "en": "You gave up your seat voluntarily in exchange for benefits. Those agreed benefits apply instead. (Article 4(1) of {regulation}.)",
        "de": "Sie haben freiwillig gegen eine Gegenleistung auf Ihren Platz verzichtet. Es gilt die vereinbarte Gegenleistung. (Artikel 4 Absatz 1 der "
              "{regulation}.)"},
    "DENIED_BOARDING_DOCUMENTS": {
        "en": "You could not board because a valid travel document, such as a passport, visa or entry permit, was missing. (Article 2(j) of {regulation}.)",
        "de": "Sie konnten nicht einsteigen, weil ein gültiges Reisedokument wie Reisepass, Visum oder Einreisegenehmigung fehlte. (Artikel 2 Buchstabe j der "
              "{regulation}.)"},
    "NOT_PRESENTED": {
        "en": "Our records show that you reached the gate after it had closed. (Articles 2(j) and 3(2) of {regulation}.)",
        "de": "Nach unseren Aufzeichnungen waren Sie erst am Gate, als es bereits geschlossen war. (Artikel 2 Buchstabe j und Artikel 3 Absatz 2 der "
              "{regulation}.)"},
    "NOT_ON_FLIGHT": {
        "en": "Our records show that you did not check in for this flight. (Article 3(2) of {regulation}.)",
        "de": "Nach unseren Aufzeichnungen haben Sie für diesen Flug nicht eingecheckt. (Artikel 3 Absatz 2 der {regulation}.)"},
    "STAFF_TICKET": {
        "en": "You travelled on a staff or industry ticket, which is not available to the public and is not covered. (Article 3(3) of {regulation}.)",
        "de": "Sie sind mit einem Mitarbeiter- oder Branchenticket gereist. Es ist nicht öffentlich erhältlich und daher nicht erfasst. (Artikel 3 Absatz 3 "
              "der {regulation}.)"},
    "NOT_IN_SCOPE": {
        "en": "This flight to the EU was operated by an airline from outside the EU, so the Regulation does not cover it. (Article 3(1)(b) of {regulation}.)",
        "de": "Diesen Flug in die EU hat eine Fluggesellschaft von außerhalb der EU durchgeführt, daher ist er nicht erfasst. (Artikel 3 Absatz 1 Buchstabe b "
              "der {regulation}.)"},
    "ALREADY_PAID": {
        "en": "Our records show that compensation for this flight was already paid, and it is due only once. (Article 7(1) of {regulation}.)",
        "de": "Nach unseren Aufzeichnungen wurde die Ausgleichszahlung für diesen Flug bereits geleistet. Sie steht nur einmal zu. (Artikel 7 Absatz 1 der "
              "{regulation}.)"},
    "TIME_LIMIT_EXPIRED": {
        "en": "Your claim reached us more than 3 years after the scheduled flight date. (Claims under Articles 5 and 7 of {regulation} are subject to national "
              "time limits: Court of Justice, C-139/11.)",
        "de": "Ihr Antrag ist mehr als 3 Jahre nach dem geplanten Flugdatum bei uns eingegangen. (Für Ansprüche nach Artikel 5 und 7 der {regulation} gelten "
              "nationale Fristen: Gerichtshof, C-139/11.)"},
    "SEPARATE_BOOKINGS": {
        "en": "Your connecting flight was on a separate booking. We are responsible only for the flights on our booking, and these did not reach their final "
              "destination 3 hours or more late. (Articles 2(h) and 7 of {regulation}.)",
        "de": "Ihr Anschlussflug war getrennt gebucht. Wir sind nur für die Flüge in unserer Buchung verantwortlich, und diese kamen nicht 3 Stunden oder mehr "
              "verspätet am Endziel an. (Artikel 2 Buchstabe h und Artikel 7 der {regulation}.)"},
}
# T3: the event in plain words.
EVENTS = {
    "EXTRAORDINARY_WEATHER": {"en": "bad weather", "de": "schlechten Wetters"},
    "EXTRAORDINARY_ATC": {"en": "restrictions imposed by air traffic control", "de": "von der Flugsicherung angeordneter Beschränkungen"},
    "EXTRAORDINARY_SECURITY": {"en": "a security incident", "de": "eines Sicherheitsvorfalls"},
    "EXTRAORDINARY_BIRD_STRIKE": {"en": "a bird strike and the safety inspection it required", "de": "eines Vogelschlags und der dadurch nötigen Sicherheitsprüfung"},
    "EXTRAORDINARY_KNOCK_ON": {"en": "the late arrival of the aircraft, whose earlier flight was itself affected by an extraordinary event",
                               "de": "der verspäteten Ankunft des Flugzeugs, dessen vorheriger Flug selbst von einem außergewöhnlichen Ereignis betroffen war"},
}
DISRUPTED = {"delay": {"en": "delayed", "de": "war verspätet"}, "cancellation": {"en": "cancelled", "de": "wurde annulliert"},
             None: {"en": "disrupted", "de": "war beeinträchtigt"}}
# T1: what happened, and what else explains the amount.
HAPPENED = {
    "cancellation": {"en": "Your flight was cancelled.", "de": "Ihr Flug wurde annulliert."},
    "denied_boarding": {"en": "You were denied boarding against your will.", "de": "Ihnen wurde die Beförderung gegen Ihren Willen verweigert."},
    None: {"en": "Your journey was disrupted.", "de": "Ihre Reise war beeinträchtigt."},
}
EXPLAINED = {
    "REDUCED_50_LONGHAUL_3_4H": {"en": "Because the delay was under 4 hours on a journey of more than 3,500 km, the amount is reduced by half (Article 7(2)(c)).",
                                 "de": "Weil die Verspätung auf einer Strecke von mehr als 3.500 km unter 4 Stunden lag, wird der Betrag um die Hälfte gekürzt "
                                       "(Artikel 7 Absatz 2 Buchstabe c)."},
    "REDUCED_50_REROUTE": {"en": "Because your replacement flight arrived within the time limits of Article 7(2), the amount is reduced by half.",
                           "de": "Weil Ihr Ersatzflug innerhalb der Zeitgrenzen des Artikels 7 Absatz 2 ankam, wird der Betrag um die Hälfte gekürzt."},
    "NOT_EXTRAORDINARY_TECHNICAL": {"en": "Our records do not show extraordinary circumstances that would release us from paying.",
                                    "de": "Unsere Aufzeichnungen zeigen keine außergewöhnlichen Umstände, die uns von der Zahlung befreien würden."},
    "NOT_EXTRAORDINARY_OWN_STRIKE": {"en": "The cause was a strike by our own staff, which does not release us from paying.",
                                     "de": "Ursache war ein Streik unserer eigenen Beschäftigten. Er befreit uns nicht von der Zahlung."},
}
KIND = {"ELIGIBLE_DELAY": "delay", "REDUCED_50_LONGHAUL_3_4H": "delay", "ELIGIBLE_CANCELLATION": "cancellation", "ELIGIBLE_DENIED_BOARDING": "denied_boarding"}
# T4: what exactly is missing.
NEEDED = {
    "MISSING_POA": {"en": "a power of attorney signed by every passenger you represent", "de": "eine Vollmacht, die alle von Ihnen vertretenen Fluggäste unterschrieben haben"},
    "BOOKING_NOT_FOUND": {"en": "your booking reference (6 characters) and the names exactly as on the booking",
                          "de": "Ihre Buchungsnummer (6 Zeichen) und die Namen genau wie in der Buchung"},
    "INVALID_BANK_DETAILS": {"en": "a valid IBAN; the one you gave does not pass the bank check", "de": "eine gültige IBAN; die angegebene besteht die Bankprüfung nicht"},
    "SWIFT": {"en": "a valid BIC and account number; the ones you gave are incomplete or not valid",
              "de": "einen gültigen BIC und eine gültige Kontonummer; die angegebenen sind unvollständig oder ungültig"},
}


# ------------------------------------------------------------------ small pieces
def _money(amount: float, lang: str) -> str:
    text = f"{amount:.2f}".removesuffix(".00")
    return f"EUR {text.replace('.', ',') if lang == 'de' else text}"


def _date(day: str, lang: str) -> str:
    if not is_date(day):
        return day
    year, month, number = day.split("-")
    return f"{int(number)}{'.' if lang == 'de' else ''} {MONTHS[lang][int(month) - 1]} {year}"


def _duration(minutes: int, lang: str) -> str:
    parts = zip(divmod(minutes, 60), (("hour", "hours"), ("minute", "minutes")) if lang == "en" else (("Stunde", "Stunden"), ("Minute", "Minuten")))
    return (" and " if lang == "en" else " und ").join(f"{n} {words[n != 1]}" for n, words in parts if n)


def _place(iata: str, lang: str) -> str:
    with closing(open_db("ops")) as con:
        row = con.execute("select city from airports where iata = ?", (iata,)).fetchone()
    return PLACES[lang].get(iata) or (row["city"] if row else iata)


def recipient(case: Case) -> tuple[str | None, str | None]:
    """(address, None), or (None, why there is none). The claim form has no address, and the booking's belongs to the passenger: it is
    never used for an intermediary or for someone who isn't on the booking (BACKLOG.md, assumption 3)."""
    if case.agency:
        return None, "The claim came from an intermediary, and there is no address for it"
    try:
        _, problem = match_claimants(case)
    except Unresolved as doubt:
        problem = doubt.question
    if problem:
        return None, f"There is no address for a claimant who can't be matched to a booking: {problem}"
    address = (case.booking["booking"]["contact_email"] or "").strip()
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", address):
        return None, "The booking has no usable email address"
    return address, None


# ------------------------------------------------------------------ the letter
class _Letter:
    def __init__(self, case: Case, decision: dict, owed: list[dict], payments: list[dict]):
        self.case, self.decision, self.owed = case, decision, owed
        self.lang = "de" if case.claim.get("language") == "de" else "en"
        self.compensation = [p for p in payments if p["kind"] == "COMPENSATION"]
        self.total = sum(p["amount_eur"] for p in payments)
        booked, form = case.segments, case.claim
        self.flight = " / ".join(s["flight_no"] for s in booked) or form.get("flight_number") or ""
        self.day = _date(booked[0]["dep_date"] if booked else form.get("flight_date") or "", self.lang)
        self.ends = [_place(iata, self.lang) for iata in (booked[0]["origin"], booked[-1]["destination"])] if booked else None

    def say(self, texts: dict, **values) -> str:
        return texts[self.lang].format(regulation=REGULATION[self.lang], **values)

    def fact(self, reason: str) -> dict:
        """What the records say about a passenger with this reason. Empty when the reason came from an officer's edit."""
        return next((p for p in self.owed if p["reason"] == reason), {})

    def arrival(self, reason: str) -> str:
        late, place = self.fact(reason).get("late"), self.ends[1] if self.ends else ""
        in_time = reason == "DELAY_UNDER_3H"
        if late is not None and late > 0 and (late < 180) == in_time:
            return self.say({"en": "You reached {place} {late} after the scheduled arrival.", "de": "Sie sind {late} nach der geplanten Ankunftszeit in {place} angekommen."},
                            place=place, late=_duration(late, self.lang))
        if in_time:
            return self.say({"en": "You arrived less than 3 hours after the scheduled arrival.", "de": "Sie sind weniger als 3 Stunden nach der geplanten Ankunftszeit angekommen."})
        return self.say({"en": "You arrived 3 hours or more after the scheduled arrival.", "de": "Sie sind 3 Stunden oder mehr nach der geplanten Ankunftszeit angekommen."})

    def refusal(self, reason: str) -> str:
        if reason in EVENTS:
            return f"{self.event(reason)} {self.not_avoidable()}"
        return self.say(REFUSALS[reason], arrival=self.arrival(reason) if reason == "DELAY_UNDER_3H" else "")

    def event(self, reason: str) -> str:
        fact = self.fact(reason)
        flight, day = fact.get("flight") or (None, None)
        kind = fact.get("event") if fact.get("event") in DISRUPTED else None
        return self.say({"en": "Flight {flight} on {day} was {what} because of {event}.", "de": "Flug {flight} am {day} {what} wegen {event}."},
                        flight=flight or self.flight, day=_date(day, self.lang) if day else self.day, what=DISRUPTED[kind][self.lang], event=EVENTS[reason][self.lang])

    def not_avoidable(self) -> str:
        return self.say({
            "en": "This is an extraordinary circumstance under Article 5(3) of {regulation} that could not have been avoided even with all reasonable measures, so "
                  "compensation is not due.",
            "de": "Das ist ein außergewöhnlicher Umstand nach Artikel 5 Absatz 3 der {regulation}, der sich auch mit allen zumutbaren Maßnahmen nicht hätte "
                  "vermeiden lassen. Eine Ausgleichszahlung steht daher nicht zu."})

    def care(self) -> list[str]:
        if not self.decision["care_eur"]:
            return []
        return [self.say({"en": "We will reimburse {care} of your meal and accommodation costs.", "de": "Wir erstatten Ihnen {care} Ihrer Kosten für Verpflegung und Unterkunft."},
                         care=_money(self.decision["care_eur"], self.lang))]

    def approved(self) -> list[str]:
        reason, amounts, lang = self.decision["reason"], [p["amount_eur"] for p in self.compensation], self.lang
        kind = KIND.get(reason) or self.fact(reason).get("event")
        happened = self.arrival(reason) if kind == "delay" else HAPPENED[kind if kind in HAPPENED else None][lang]
        total, people = _money(sum(amounts), lang), len(amounts)
        if len(set(amounts)) == 1:
            who = f"{people} passenger{'s' if people > 1 else ''}" if lang == "en" else f"{people} {'Fluggäste' if people > 1 else 'Fluggast'}"
            right = self.say({"en": "Under {regulation}, Article 7, you are entitled to compensation of {each} per passenger ({who}, {total} in total).",
                              "de": "Nach Artikel 7 der {regulation} steht Ihnen eine Ausgleichszahlung von {each} pro Fluggast zu ({who}, insgesamt {total})."},
                             each=_money(amounts[0], lang), who=who, total=total)
        else:
            listed = ", ".join(f"{p['passenger']}: {_money(p['amount_eur'], lang)}" for p in self.compensation)
            right = self.say({"en": "Under {regulation}, Article 7, you are entitled to this compensation: {listed} ({total} in total).",
                              "de": "Nach Artikel 7 der {regulation} steht Ihnen diese Ausgleichszahlung zu: {listed} (insgesamt {total})."}, listed=listed, total=total)
        care = self.decision["care_eur"]
        extra = self.say({"en": "We will also reimburse {care} of your expenses, as set out below.", "de": "Außerdem erstatten wir {care} Ihrer Auslagen, wie unten angeführt."},
                         care=_money(care, lang)) if care else ""
        sums = [self.say({"en": "Compensation: {total}\nExpenses: {care}\nTotal: {all}", "de": "Ausgleichszahlung: {total}\nAuslagen: {care}\nGesamt: {all}"},
                         total=total, care=_money(care, lang), all=_money(self.total, lang))] if care else []
        payout = self.case.claim.get("payout") or {}
        account = (payout.get("iban") or payout.get("account_number") or "")[-4:]
        checked = {"en": "We have checked our operational records.", "de": "Wir haben unsere Betriebsaufzeichnungen geprüft."}[lang]
        return [" ".join(filter(None, [checked, happened, EXPLAINED.get(reason, {}).get(lang), right, extra])), *self.unpaid(), *sums,
                self.say({"en": "We will transfer {all} to the account ending in {account} within 7 working days.",
                          "de": "Wir überweisen {all} innerhalb von 7 Werktagen auf das Konto mit den Endziffern {account}."}, all=_money(self.total, lang), account=account)]

    def unpaid(self) -> list[str]:
        """Handbook section 11 holds for a passenger who is refused within a claim that pays the others."""
        paid = {p["pax_no"] for p in self.compensation}
        refused = [p for p in self.owed if p["pax_no"] not in paid and not p["amount"]]
        names = {p["pax_no"]: full_name(p) for p in self.case.booking["passengers"]}
        lines = [self.say({"en": "We cannot pay compensation for {name}, for this reason: {why}", "de": "Für {name} können wir keine Ausgleichszahlung leisten. Der Grund: {why}"},
                          name=names[p["pax_no"]], why=self.refusal(p["reason"])) for p in refused]
        return [*lines, APF[self.lang]] if lines else []

    def compose(self) -> dict:
        outcome, reason, lang = self.decision["outcome"], self.decision["reason"], self.lang
        thanks = self.say({"en": "Thank you for your claim about flight {flight} on {day}{route}.", "de": "vielen Dank für Ihren Antrag zu Flug {flight} am {day}{route}."},
                          flight=self.flight, day=self.day,
                          route=(f", {self.ends[0]} to {self.ends[1]}" if lang == "en" else f" von {self.ends[0]} nach {self.ends[1]}") if self.ends and outcome == "PAY" else "")
        if outcome == "PAY":
            template, body = "T1", [thanks, *self.approved()]
        elif outcome == "NEED_INFO":
            swift = reason == "INVALID_BANK_DETAILS" and (self.case.claim.get("payout") or {}).get("method") == "SWIFT"
            template, body = "T4", [
                self.say({"en": "To decide your claim we need: {what}.", "de": "um über Ihren Antrag zu entscheiden, brauchen wir: {what}."}, what=NEEDED["SWIFT" if swift else reason][lang]),
                self.say({"en": "Please reply to this email. We will decide within 14 days of receiving it.",
                          "de": "Bitte antworten Sie auf diese E-Mail. Wir entscheiden innerhalb von 14 Tagen nach Eingang."})]
        elif reason in EVENTS:
            receipts = {"en": "If you paid for meals or a hotel while you waited, please send us the receipts.",
                        "de": "Wenn Sie während der Wartezeit Mahlzeiten oder ein Hotel bezahlt haben, senden Sie uns bitte die Belege."}
            template, body = "T3", [self.refusal(reason), " ".join([
                {"en": "Your right to care still applies.", "de": "Ihr Anspruch auf Betreuungsleistungen besteht weiterhin."}[lang], *(self.care() or [receipts[lang]])]), APF[lang]]
        elif reason == "OPERATED_BY_PARTNER":  # Handbook section 11 wants the apf in every refusal letter; the template leaves it out
            template, body = "T5", [self.say({
                "en": "Flight {flight} on {day} was sold by Corvia Airways but operated by Tejaswi Airlines. Under Article 3(5) of {regulation}, the operating airline is "
                      "responsible for compensation. Please send your claim to Tejaswi Airlines: customer.relations@tejaswi-air.example.",
                "de": "Flug {flight} am {day} wurde von Corvia Airways verkauft, aber von Tejaswi Airlines durchgeführt. Nach Artikel 3 Absatz 5 der {regulation} ist die "
                      "ausführende Fluggesellschaft für die Ausgleichszahlung verantwortlich. Bitte senden Sie Ihren Antrag an Tejaswi Airlines: "
                      "customer.relations@tejaswi-air.example."}, flight=self.flight, day=self.day), *self.care(), APF[lang]]
        else:
            template, body = "T2", [thanks, self.say({"en": "We are sorry, but we cannot pay compensation, for this reason: {why}",
                                                      "de": "Leider können wir keine Ausgleichszahlung leisten. Der Grund: {why}"}, why=self.refusal(reason)), *self.care(), APF[lang]]
        name = full_name((self.case.claimants or [{}])[0])
        greeting = f"Dear {name or 'passenger'}," if lang == "en" else f"Guten Tag{f' {name}' if name else ''},"
        notice = [ONLY_ENGLISH] if self.case.claim.get("language") not in ("en", "de") else []
        return {"template": template, "subject": SUBJECTS[template][lang].format(claim_id=self.decision["claim_id"]),
                "body": "\n\n".join([greeting, *notice, *body, CLOSING[lang]])}


def compose(case: Case, decision: dict, owed: list[dict], payments: list[dict]) -> dict:
    """{"to", "problem", "template", "subject", "body"}. Without a recipient there is no letter: to, subject and body are None and problem says why.

    owed: what each passenger is entitled to by the rules. payments: what is really paid, after an officer's edit."""
    to, problem = recipient(case)
    if problem:
        return {"to": None, "problem": problem, "template": None, "subject": None, "body": None}
    return {"to": to, "problem": None, **_Letter(case, decision, owed, payments).compose()}
