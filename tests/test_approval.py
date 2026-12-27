"""MK-23: the A1 to A4 approval matrix. Claims Handbook section 8, and BACKLOG.md assumptions 2 and 8 to 10."""
import glob
import json

import pytest

from starter import approval, sources
from starter.approval import approval_matrix
from starter.decision import review_claim
from starter.mentions import COVERED, a4_mentions

LAW = {"handbook_quote": "**180 minutes or more**: compensation is due, unless section 6 applies.",
       "law_quote": "Passengers shall receive compensation amounting to:", "explanation": "They differ"}


def claim(message="", language="en", agency=None, **fields):
    return {"claim_id": "TEST-1", "message": message, "language": language, "agency": agency, "attachments": [], **fields}


def review(compensation=0.0, care=0.0, outcome="PAY", extraordinary=False):
    return {"status": "decided", "extraordinary": extraordinary,
            "decision": {"outcome": outcome, "compensation_eur": compensation, "care_eur": care}}


def rules(matrix, key="triggers"):
    return [t["rule"] for t in matrix[key]]


# ------------------------------------------------------------------ A1 to A3
@pytest.mark.parametrize("compensation, care, pauses", [(599.99, 0, False), (600, 0, True), (0, 600, True), (400, 199.99, False), (400, 200, True), (250.1, 349.9, True)])
def test_a1_counts_compensation_and_care_from_600(compensation, care, pauses):
    matrix = approval_matrix(claim(), review(compensation, care))
    assert (rules(matrix), matrix["pause"], matrix["evaluated"]) == (["A1"] if pauses else [], pauses, True)


@pytest.mark.parametrize("outcome", ["DENY", "CARE_ONLY", "PAY"])
def test_a2_refused_or_reduced_for_extraordinary_circumstances(outcome):
    assert rules(approval_matrix(claim(), review(outcome=outcome, extraordinary=True))) == ["A2"]


def test_a2_sees_one_refused_passenger_behind_a_payment(monkeypatch):
    """The main reason of a mixed claim shows only the payment."""
    from starter import rules as rule_module
    results = {1: {"amount": 600, "reason": "ELIGIBLE_DELAY", "event": None, "care": False},
               2: {"amount": 0, "reason": "EXTRAORDINARY_WEATHER", "event": None, "care": False, "extraordinary": True}}
    monkeypatch.setattr(rule_module, "passenger_result", lambda case, pax_no: results[pax_no])
    first = review_claim("CLM-26-10508")
    final = review_claim("CLM-26-10508", answers={first["question"]: None})
    assert final["decision"]["reason"] == "ELIGIBLE_DELAY" and final["extraordinary"] is True
    assert "A2" in rules(approval_matrix(claim(), final))


@pytest.mark.parametrize("outcome", ["PAY", "CARE_ONLY", "DENY", "NEED_INFO"])
def test_a3_always_pauses(outcome):
    matrix = approval_matrix(claim(agency={"name": "Paxright"}), review(outcome=outcome))
    assert rules(matrix) == ["A3"] and matrix["pause"]


def test_need_info_keeps_a2_and_a4_as_flags_without_a_pause():
    matrix = approval_matrix(claim("My lawyer will call you."), review(outcome="NEED_INFO", extraordinary=True))
    assert not matrix["pause"] and rules(matrix) == [] and rules(matrix, "flags") == ["A2", "A4"]


def test_all_four_rules_make_one_pause():
    matrix = approval_matrix(claim("We go to court.", agency={"name": "X"}), review(900, outcome="PAY", extraordinary=True))
    assert rules(matrix) == ["A1", "A2", "A3", "A4"] and matrix["pause"]


def test_a_matrix_that_cannot_be_evaluated_fails_closed(monkeypatch):
    monkeypatch.setattr(approval, "a4_mentions", lambda *_: 1 / 0)
    matrix = approval_matrix(claim("Hello"), review(250))
    assert matrix["evaluated"] is False and matrix["pause"] is True


# ------------------------------------------------------------------ A4
CERTAIN = {
    "en": ["I have already spoken to my lawyer.", "we will go to court against Corvia", "I will sue you", "I am taking legal action",
           "I will report this to the apf", "I will complain to the regulator", "I'll go to the press", "The media will hear about this",
           "I have contacted a journalist"],
    "de": ["Ich habe meinen Anwalt eingeschaltet.", "Wir sehen uns vor Gericht", "Ich werde Klage einreichen", "Ich leite rechtliche Schritte ein",
           "Ich melde das der Aufsichtsbehörde", "Ich melde das der Aufsichtsbehoerde", "Ich gehe an die Presse", "Ich informiere die Medien"],
    "es": ["Ya he hablado con mi abogado.", "Iré a los tribunales", "Emprenderé acciones legales", "Voy a presentar una reclamación ante AESA",
           "Voy a hablar con la prensa", "Avisaré a los medios de comunicacion"],
    "it": ["Ho già parlato con il mio avvocato.", "Mi rivolgerò al giudice di pace", "Farò causa alla compagnia", "Procederò per vie legali",
           "Farò un reclamo all'ENAC", "Mi rivolgerò alla stampa", "Contatterò un giornalista"],
    "sv": ["Jag har pratat med min advokat.", "Vi ses i domstol", "Jag kommer att vidta rättsliga åtgärder", "Jag kommer att stämma er",
           "Jag anmäler detta till Transportstyrelsen", "Jag kontaktar pressen", "Jag vänder mig till medierna"],
    "hi": ["Maine apne vakeel se baat ki hai.", "Hum court jayenge", "Main adalat jaunga", "Hum kanooni karyavahi karenge", "Main DGCA mein shikayat karunga",
           "Main media ko bataunga", "मैं अपने वकील से बात करूँगा", "हम अदालत जाएंगे", "मैं मीडिया को बताऊँगा"],
    "fr": ["J'ai consulté mon avocat.", "Je saisirai le tribunal", "Je vais engager une action en justice", "Je vais contacter la DGAC", "Je vais alerter la presse"],
    "nl": ["Ik heb mijn advocaat ingeschakeld", "Ik stap naar de rechter", "Ik neem juridische stappen", "Ik stap naar de media"],
    "pt": ["Já falei com o meu advogado.", "Vou recorrer ao tribunal", "Vou apresentar queixa à ANAC", "Vou falar com a imprensa"],
    "pl": ["Rozmawiałem z moim prawnikiem.", "Pójdę do sądu", "Złożę skargę do ULC", "Powiadomię prasę"],
    "ro": ["Am vorbit cu avocatul meu.", "Vă dau în judecată", "Voi merge în instanță", "Voi anunța presa"],
    "cs": ["Mluvil jsem se svým právníkem.", "Obrátím se na soud", "Podám žalobu", "Obrátím se na novináře"],
    "da": ["Jeg har talt med min advokat.", "Jeg går i retten", "Jeg klager til Trafikstyrelsen", "Jeg kontakter pressen"],
    "no": ["Jeg har snakket med advokaten min.", "Vi møtes i retten", "Jeg klager til Luftfartstilsynet", "Jeg kontakter pressen"],
    "fi": ["Olen puhunut asianajajani kanssa.", "Vien asian oikeuteen", "Valitan Traficomille", "Otan yhteyttä lehdistöön"],
    "hu": ["Beszéltem az ügyvédemmel.", "Bíróságra megyek", "Panaszt teszek a hatóságnál", "Értesítem a sajtót"],
    "el": ["Μίλησα με τον δικηγόρο μου.", "Θα πάω στο δικαστήριο", "Θα κινηθώ νομικά", "Θα μιλήσω με δημοσιογράφους"],
    "tr": ["Avukatımla konuştum.", "Mahkemeye gideceğim", "Yasal yollara başvuracağım", "Gazetecilere haber vereceğim"],
    "bg": ["Говорих с моя адвокат.", "Ще ви съдя", "Ще отида в съда", "Ще се обърна към медиите"],
    "hr": ["Razgovarao sam sa svojim odvjetnikom.", "Vidimo se na sudu", "Podnijet ću tužbu", "Obratit ću se medijima"],
}


@pytest.mark.parametrize("language, message", [(lang, m) for lang, messages in CERTAIN.items() for m in messages])
def test_a4_wording_in_every_covered_language(language, message):
    found = a4_mentions(claim(message, language))
    assert found and all(f["certain"] for f in found)


def test_the_tests_cover_every_language_the_code_claims():
    assert set(CERTAIN) == COVERED


def test_every_language_in_the_public_claims_is_covered():
    languages = {json.load(open(p, encoding="utf-8"))["language"] for p in glob.glob(f"{sources.INBOX}/*.json")}
    assert languages == {"en", "de", "es", "it", "sv", "hi"} and languages <= COVERED


def test_wording_is_found_when_the_form_names_the_wrong_language():
    assert a4_mentions(claim("Ich habe meinen Anwalt eingeschaltet.", "en"))


@pytest.mark.parametrize("language, message", [
    ("en", "We had lunch in the food court."), ("en", "There was a tennis court next to the hotel."), ("en", "Please press the button."),
    ("en", "My wife Sue and I flew together."), ("en", "I know my legal rights under the regulation."), ("en", "The signed power of attorney is attached."),
    ("en", "Our courtesy bus from the Courtyard hotel was late."), ("en", "The TV at the gate showed nothing."), ("en", "I expect a reply in a timely manner."),
    ("es", "Llegamos tres horas y media tarde."), ("it", "Il ritardo è dovuto a causa di un guasto, tre ore e mezza."), ("it", "In media aspettiamo un'ora."),
    ("fr", "Le délai était trop court."), ("sv", "Det stämmer att vi var sena."), ("de", "Wir konnten uns gerade noch retten, rechter Hand war das Gate."),
    ("da", "Det var ikke rigtigt."), ("nl", "Wij waren met vier personen."), ("pl", "To bardzo smutne."),
])
def test_near_misses_do_not_pause(language, message):
    assert a4_mentions(claim(message, language)) == []


@pytest.mark.parametrize("language, message", [
    ("en", "I will post this on social media."), ("en", "I will write to the ombudsman."), ("en", "I will contact a consumer protection group."),
    ("en", "I will share this on Facebook"), ("de", "Ich wende mich an die Verbraucherzentrale."), ("de", "Ich gehe zur Schlichtungsstelle"),
    ("es", "Lo publicaré en redes sociales"), ("it", "Scriverò a un'associazione dei consumatori"), ("sv", "Jag kontaktar Konsumentverket"),
])
def test_unclear_wording_is_one_uncertain_trigger(language, message):
    matrix = approval_matrix(claim(message, language), review(250))
    assert [(t["rule"], t["certain"]) for t in matrix["triggers"]] == [("A4", False)] and matrix["pause"]


def test_certain_and_uncertain_wording_is_still_one_a4():
    matrix = approval_matrix(claim("My lawyer and the ombudsman will hear of it, and I'll post it on Facebook."), review(250))
    assert [(t["rule"], t["certain"]) for t in matrix["triggers"]] == [("A4", True)]


@pytest.mark.parametrize("language", ["he", "ar", "xx", "", None])
def test_a_language_without_term_lists_goes_to_an_officer(language):
    """A4 can't be checked, so the claim is never authorized automatically."""
    assert [t["certain"] for t in approval_matrix(claim("...", language), review(250))["triggers"]] == [False]
    assert approval_matrix(claim("", language), review(250))["triggers"] == []  # no message, nothing mentioned


def test_the_short_summary_on_the_form_counts_too():
    assert a4_mentions(claim("Hello", stated_issue="My solicitor advised me to claim"))


def test_the_model_can_add_a_pause_only_with_a_real_quote():
    c = claim("My cousin works at the bar association and she is very interested.")
    assert rules(approval_matrix(c, review(250), quotes=["works at the bar association"])) == ["A4"]
    for invented in (["My lawyer will sue"], [""], ["at"], ["   "], [None]):
        matrix = approval_matrix(c, review(250), quotes=invented)
        assert matrix["triggers"] == [] and matrix["evaluated"]


def test_the_model_cannot_remove_a_pause():
    assert rules(approval_matrix(claim("My lawyer will call."), review(250), quotes=[])) == ["A4"]


def test_the_public_claims():
    """Expected from the messages themselves: one claimant names a lawyer and a court, and nobody else comes close."""
    found = {}
    for path in glob.glob(f"{sources.INBOX}/*.json"):
        c = json.load(open(path, encoding="utf-8"))
        if mentions := a4_mentions(c):
            found[c["claim_id"]] = mentions
    assert list(found) == ["CLM-26-10439"]


@pytest.mark.parametrize("claim_id, expected", [("CLM-26-10484", []), ("CLM-26-10622", []), ("CLM-26-10490", ["A2"])])
def test_the_claims_decided_by_hand(claim_id, expected):
    assert rules(approval_matrix(sources.load_claim(claim_id), review_claim(claim_id))) == expected


# ------------------------------------------------------------------ law against handbook, section 1
def test_a_conflict_with_two_real_quotes_goes_to_the_officer():
    matrix = approval_matrix(claim(), review(250), conflict=LAW)
    assert rules(matrix) == ["LAW"] and matrix["pause"] and "They differ" in matrix["triggers"][0]["detail"]


@pytest.mark.parametrize("change", [
    {"law_quote": "Passengers shall always receive EUR 9999."}, {"handbook_quote": "Never pay anybody anything at all."}, {"law_quote": "shall"},
    {"law_quote": ""}, {"handbook_quote": None},
])
def test_a_citation_that_cannot_be_verified_is_ignored_and_reported(change):
    matrix = approval_matrix(claim(), review(250), conflict={**LAW, **change})
    assert matrix["triggers"] == [] and matrix["ignored"]


def test_the_guidelines_and_the_old_handbook_are_not_law():
    """The Commission's guidelines are a summary, not law, and v4.2 is never read."""
    from starter.policy import sections
    guideline = next(s for s in sections() if s["document"].startswith("Commission Guidelines"))
    matrix = approval_matrix(claim(), review(250), conflict={**LAW, "law_quote": guideline["text"].split(".")[0]})
    assert matrix["triggers"] == [] and matrix["ignored"]
