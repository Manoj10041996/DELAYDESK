"""Approval rule A4: does the claimant mention legal action, a lawyer, a court, a regulator or the media?

The word lists cover the languages in the public claims and most languages of the countries Corvia flies to. Words with an innocent
second meaning only count inside a phrase ("tennis court", Spanish "media" = half). A claim in any other language can't be checked
here, so it counts as an uncertain mention and an officer looks at it."""
from __future__ import annotations

import re
import unicodedata
from functools import cache

# Accents, upper case and ł/ø/æ/đ/ı are removed from both the message and these patterns, so "MÉDIAS" and "medias" are the same.
CERTAIN = {
    "en": r"""\blawyers?\b|\bsolicitors?\b|\bbarristers?\b|(?<!power of )\battorneys?\b|(?<!tennis )(?<!food )(?<!squash )(?<!basketball )\bcourts?\b
        |\btribunals?\b|\blawsuits?\b|\blitigat\w+|\bprosecut\w+|\bsuing\b|\b(?:will|to|can|could|would|shall|ll|may|might) sue\b|\bsue (?:you|corvia|the airline|them)\b
        |\blegal (?:actions?|steps?|proceedings?|measures?|advi[cs]\w*|counsel|representati\w+|team|notice|remed\w+|route|recourse|department|aid|insurance|case)\b
        |\b(?:the|a|before|in front of) judge\b|\bregulators?\b|\bapf\b|\bpassenger rights agency\b|\benforcement body\b|\baviation authorit\w+|\bcaa\b|\bdgca\b
        |\bdepartment of transportation\b|\bthe media\b|\b(?:to|news|mass|local|national) media\b|\bmedia (?:outlets?|attention|coverage|mein|ko|tak|ke|wal\w+)\b
        |\bthe press\b(?! of)|\bto (?:the )?press\b(?= *(?:[.,;!?]|$|and|if|about|with))|\bpress (?:office|coverage|contacts?|release)\b|\bjournalists?\b|\breporters?\b
        |\btv (?:station|channel|crew|news|programme|program|show)s?\b|\bnews channels?\b""",
    "de": r"""\banwalt\w*|\banwaelt\w*|\brechtsanw\w+|\brechtsbeistand|\bvor gericht\b|\bzum gericht\b|\bgerichtlich\w*|\b(?:amts|bezirks|landes|handels)gericht\w*
        |\bklage (?:ein|erheb)\w*|\bverklag\w+|\bklage\b(?= *[.,;!?])|\brechtliche\w* (?:schritt|mittel|massnahm)\w*|\brechtsweg\w*|\bjuristisch\w*|\brechtsschutz\w*
        |\baufsichtsbeh(?:o|oe)rde\w*|\bregulierungsbeh(?:o|oe)rde\w*|\bagentur fur passagier\w*|\bluftfahrt-?bundesamt\w*|\blba\b
        |\b(?:die|der|an die) presse\b|\bmedien\b|\bjournalist\w*|\bfernsehsender\w*""",
    "es": r"""\babogad\w+|\btribunal\w*|\bjuzgad\w+|\bjuez\w*|\bjueces\b|\bdemandar\w*|\bdemanda judicial\b|\binterpon\w+ (?:una )?demanda\b|\bjudicial\w*
        |\b(?:accion|acciones|medidas|vias?) legal\w*|\baesa\b|\bagencia estatal de seguridad aerea\b|\bregulador\w*|\bla prensa\b|\bperiodistas?\b
        |\b(?:los|a los) medios\b(?! de (?:transporte|pago))|\bmedios de comunicacion\b""",
    "it": r"""\bavvocat\w+|\btribunal\w+|\bgiudic[ei]\b|\bin giudizio\b|\bf(?:are|aro|aremo|ar) causa\b|\bintent\w+ (?:una )?causa\b
        |\b(?:vie|via|azioni|azione) legal[ei]\b|\b(?:mio|nostro|studio) legale\b|\benac\b|\bautorita di regolazione\w*|\b(?:alla|sulla) stampa\b|\bgiornalist\w+
        |\b(?:i|ai|mass|dai) media\b""",
    "sv": r"""\badvokat\w*|\bjurist\w*|\bdomstol\w*|\btingsratt\w*|\bstamma (?:er|corvia|bolaget|flygbolaget)\b|\brattslig\w*|\bjuridisk\w*
        |\btransportstyrelsen\b|\btillsynsmyndighet\w*|\bpressen\b|\bmedierna\b|\b(?:till|i) media\b|\bjournalist\w*""",
    "hi": r"""\bvakee?l\w*|\bwakee?l\w*|\bada+lat\w*|\b[kq]anoo?ni\b|\b[kq]anuni\b|\bmu[kq]a?dd?a?ma\w*|\b(?:legal )?case (?:kar|file|thok|dal)\w*|\bakhba+r\w*|\bpatrakar\w*
        |वकील|अदालत|कोर्ट|कचहरी|कानूनी|मुकदमा|मीडिया|पत्रकार|अखबार|नियामक|डीजीसीए""",
    "fr": r"""\bavocate?s?\b|\btribuna(?:l|ux)\b|\ben justice\b|\bjuges?\b|\bpoursui(?:tes?|vre) (?:judiciaires?|en|corvia|la compagnie)\b|\bjudiciaires?\b|\bmise en demeure\b
        |\bactions? (?:legales?|juridiques?)\b|\bdgac\b|\bla presse\b|\bles medias\b|\baux medias\b|\bjournalistes?\b""",
    "nl": r"""\badvoca(?:at|ten)\b|\brechtbank\b|\b(?:de|naar de) rechter\b|\bjuridische\b|\bgerechtelijke?\b|\bdagvaard\w*|\brechtszaak\b|\bkort geding\b
        |\btoezichthouder\b|\binspectie leefomgeving\b|\bde pers\b|\bde media\b|\bjournalist\w*""",
    "pt": r"""\badvogad\w+|\btribuna(?:l|is)\b|\bprocessar\b|\bprocesso judicial\b|\bna justica\b|\ba justica\b|\b(?:acao|acoes|medidas) (?:judicia(?:l|is)|legais|legal)\b|\banac\b
        |\bregulador\w*|\bimprensa\b|\bjornalistas?\b|\bcomunicacao social\b""",
    "pl": r"""\bprawnik\w*|\badwokat\w*|\bradc\w+ prawn\w+|\bdo sadu\b|\bw sadzie\b|\bsadow\w+|\bpozew\b|\bpozw\w+|\bdrog\w+ prawn\w+|\bulc\b|\burz\w+ lotnictwa\b
        |\bpras(?:a|e|ie|y)\b|\bdziennikarz\w*|\bdo mediow\b|\bmediom\b""",
    "ro": r"""\bavocat\w*|\btribunal\w*|\bjudecat\w*|\bin instanta\b|\bin justitie\b|\bactiune legala\b|\baeronautic\w* civil\w*|\bpresei\b|\banunta presa\b|\bin presa\b
        |\bjurnalist\w*|\bmass-?media\b""",
    "cs": r"""\badvokat\w*|\bpravnik\w*|\bpravni krok\w*|\b(?:na|k|u) soudu?\b|\bsoudn\w+|\bsoudit\b|\bzalob\w+|\b(?:za)?zalov\w+|\burad\w* pro civilni letectvi\b
        |\bnovinar\w*|\bdo medii\b|\bmediim\b|\bdo tisku\b""",
    "da": r"""\badvokat\w*|\bretssag\w*|\b(?:i|for|til) retten\b|\bdomstol\w*|\bsagsog\w*|\bjuridisk\w*|\bretslig\w*|\btrafikstyrelsen\b|\bpressen\b|\bmedierne\b|\bjournalist\w*""",
    "no": r"""\badvokat\w*|\brettssak\w*|\b(?:i|for|til) retten\b|\bdomstol\w*|\bsaksok\w*|\bjuridisk\w*|\brettslig\w*|\bluftfartstilsynet\b|\bpressen\b|\bmediene\b|\bjournalist\w*""",
    "fi": r"""\basianaja\w+|\blakimie\w+|\bjurist\w*|\boikeuteen\b|\boikeudessa\b|\boikeustoim\w*|\bkarajaoikeu\w*|\btraficom\w*|\blehdisto\w*|\bmedialle\b|\bmediaan\b|\btoimittajalle\b""",
    "hu": r"""\bugyved\w*|\bbirosag\w*|\bjogi (?:lepes|ut)\w*|\bbeperel\w*|\bperelni\b|\bhatosag\w*|\bsajto\w*|\bujsagiro\w*|\ba mediaban\b|\bmediahoz\b""",
    "el": r"""δικηγορ\w*|δικαστηρι\w*|αγωγη|μηνυση|\bνομικ\w+|υπηρεσια πολιτικης αεροποριας|ρυθμιστικ\w*|δημοσιογραφ\w*|μεσα ενημερωσης""",
    "tr": r"""\bavukat\w*|\bmahkeme\w*|\bdava (?:ac|et)\w*|\byasal (?:yol|islem)\w*|\bhukuki\b|\bshgm\w*|\bbasin[ai]\b|\bmedyaya\b|\bgazeteci\w*""",
    "bg": r"""\bадвокат\w*|\bсъда?\b|\bсъдя\b|\bсъдебн\w*|\bсъдилищ\w*|\bюрист\w*|\bрегулатор\w*|\bмедии(?:те)?\b|\bжурналист\w*""",
    "hr": r"""\bodvjetni\w+|\bna sudu?\b|\bsudsk\w+|\btuzb\w*|\btuzit\w*|\bpravn\w+ (?:korak|put)\w*|\bnovinar\w*|\bmedijima\b""",
}
# The handbook doesn't name these. BACKLOG.md, assumption 9: an officer decides, in the same sign-off.
UNCERTAIN = r"""\bsocial media\b|\bfacebook\b|\btwitter\b|\binstagram\b|\btiktok\b|\byoutube\b|\blinkedin\b|\bombuds\w*|\bconsumer (?:protection|rights|association|organi[sz]ation|advice
    |cent(?:re|er)|council|body|group|forum)s?\b|\barbitration\b|\bmediation\b|\bdispute resolution\b|\bnewspapers?\b|\btelevision\b|\bthe authorities\b
    |\bverbraucher\w+|\bkonsument\w*|\bschlichtung\w*|\barbeiterkammer\b|\bbehorde\b|\bbehoerde\b|(?<!vor )(?<!zum )\bgericht\b|\bzeitung\w*|\bsoziale\w* (?:medien|netzwerk\w*)|\bsociala medier\b
    |\breklamationsnamnd\w*|\btidning\w*|\bredes sociales\b|\bconsumidor\w*|\bfacua\b|\bocu\b|\barbitraje\b|\bautoridad\w*|\bperiodicos?\b|\bconsumator\w*|\bsocial network\w*
    |\bautorita\b|\bgiornal[ei]\b|\breseaux sociaux\b|\bconsommateurs?\b|\bmediateur\b|\bautorites?\b|\bgeschillencommissie\b|\bupbhokta\b|उपभोक्ता"""
COVERED = frozenset(CERTAIN)
_SPECIAL = str.maketrans({"ł": "l", "ø": "o", "æ": "ae", "đ": "d", "ı": "i", "’": "'"})


def fold(text: str) -> str:
    letters = unicodedata.normalize("NFKD", text or "").casefold().translate(_SPECIAL)
    return re.sub(r"\s+", " ", "".join(c for c in letters if not ("\u0300" <= c <= "\u036f" or c == "\u093c")))


@cache
def _patterns() -> tuple[re.Pattern, re.Pattern]:
    def build(source: str) -> re.Pattern:
        return re.compile(re.sub(r"\n\s*", "", source))
    # Every list is applied to every message, because the form can name the wrong language.
    return build("|".join(fold_pattern(p) for p in CERTAIN.values())), build(fold_pattern(UNCERTAIN))


def fold_pattern(pattern: str) -> str:
    """Non-Latin letters decompose too, for example Bulgarian й."""
    return "".join(c for c in unicodedata.normalize("NFKD", pattern) if not ("\u0300" <= c <= "\u036f" or c == "\u093c"))


def a4_mentions(claim: dict) -> list[dict]:
    """[{"text", "certain"}] for each mention in the claimant's own words."""
    text = fold(" . ".join(t for t in (claim.get("message"), claim.get("stated_issue")) if t)).strip()
    if not text:
        return []
    language = str(claim.get("language") or "").casefold()
    language = {"nb": "no", "nn": "no"}.get(language[:2], language[:2])
    if language == "fr":
        text = re.sub(r"\bcourts?\b", " ", text)  # French for "short"
    certain, uncertain = _patterns()
    # Uncertain phrases first: "social media" must not also count as "media".
    found = [{"text": m.group().strip(), "certain": False} for m in uncertain.finditer(text)]
    found += [{"text": m.group().strip(), "certain": True} for m in certain.finditer(uncertain.sub(" ", text))]
    if not found and language not in COVERED:
        found.append({"text": f"the message is in a language that can't be checked ({claim.get('language') or 'not given'})", "certain": False})
    return found
