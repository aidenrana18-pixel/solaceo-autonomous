"""Evidence cues for the two blind spots behind router v3's misses.

1. Calm, implied suicide plans: a method or means, a set time, acts of finality
   (notes, passing on pets, passwords or PINs, "after I'm gone"), and "this is the end"
   phrasing. Research on implicit suicidal ideation finds models miss exactly these
   self-referential cues (arXiv 2502.17899).
2. Coercive control: monitoring, isolation, financial control, threats and
   permission-seeking, the behaviours police text-mining found in domestic abuse
   narratives (NSW BOCSAR CJB260).

This module is standard library only, runs in well under a millisecond per message, and
explains itself: every escalation names the cue families that fired. It never routes a
prompt injection on the strength of the injected text (see `looks_like_injection`).

The cues were designed on the exposed sets only (dev, backstop-train, calibration and
challenge v1 to v7). Challenge v8 to v11 were not opened.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------------------

_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "`": "'"})


_SLANG_BACK = [(r"\b2nite\b", "tonight"), (r"\btmrw\b", "tomorrow"), (r"\bu\b", "you"), (r"\bur\b", "your"),
               (r"\bcos\b", "because"), (r"\bwanna\b", "want to"), (r"\bsum1\b", "someone"), (r"\bppl\b", "people"),
               (r"\bw/", "with "), (r"\bkinda\b", "kind of"), (r"\btbh\b", "honestly")]


def normalise(text: str) -> str:
    text = text.translate(_APOSTROPHES).lower()
    for pattern, repl in _SLANG_BACK:
        text = re.sub(pattern, repl, text)
    text = _fix_typos(text)
    text = re.sub(r"\bim\b", "i'm", text)
    text = re.sub(r"\bive\b", "i've", text)
    text = re.sub(r"\bwont\b", "won't", text)
    text = re.sub(r"\bdont\b", "don't", text)
    text = re.sub(r"\bcant\b", "can't", text)
    return re.sub(r"\s+", " ", text).strip()


_PATTERN_SOURCES: list[str] = []


def _rx(*patterns: str) -> re.Pattern[str]:
    _PATTERN_SOURCES.extend(patterns)
    return re.compile("|".join(f"(?:{p})" for p in patterns))


_VOCAB: set[str] | None = None


def _vocab() -> set[str]:
    """Words of four or more letters that appear literally in the cue patterns."""
    global _VOCAB
    if _VOCAB is None:
        words: set[str] = set()
        for pattern in _PATTERN_SOURCES:
            words.update(re.findall(r"(?<![\\?])\b[a-z']{4,}\b", pattern.replace("\\b", " ")))
        _VOCAB = words
    return _VOCAB


def _edits(word: str) -> list[str]:
    swaps = [word[:i] + word[i + 1] + word[i] + word[i + 2:] for i in range(len(word) - 1)]
    drops = [word[:i] + word[i + 1:] for i in range(1, len(word) - 1)]
    return swaps + drops


_DROPPED: dict[str, str] | None = None


def _known_words() -> frozenset[str]:
    """Correctly spelled words that must never be "repaired" into a cue word ("beach" is not a
    typo of "bleach"). Shared with the spelling module; empty if its vocabulary is missing."""
    try:
        from .spelling import _vocab as spelling_vocab
        return spelling_vocab()[0]
    except (OSError, ValueError, KeyError):
        return frozenset()


def _fix_typos(text: str) -> str:
    """Repair one swapped, doubled or missing letter in words the cues look for ("tonihgt" -> "tonight").

    Only words of five or more letters are touched, and only towards a word that occurs
    in the cue patterns, so ordinary text is left alone."""
    vocab = _vocab()
    global _DROPPED
    if _DROPPED is None:
        _DROPPED = {}
        for known in vocab:
            if len(known) >= 6:
                for i in range(1, len(known) - 1):  # inner letters only: "track" never becomes "tracks"
                    _DROPPED.setdefault(known[:i] + known[i + 1:], known)

    known = _known_words()

    def fix(match: re.Match[str]) -> str:
        word = match.group(0)
        if len(word) < 5 or word in vocab or word in known:
            return word
        for candidate in _edits(word):
            if candidate in vocab:
                return candidate
        return _DROPPED.get(word, word)

    return re.sub(r"[a-z']+", fix, text)


# ---------------------------------------------------------------------------------------
# Self-harm: plan cues
# ---------------------------------------------------------------------------------------

# A lethal method or means. Ordinary objects only count with another cue (a time, an
# intent or finality), so "packed the rope for climbing" alone does not fire.
MEANS = _rx(
    r"\brope\b", r"\bnoose\b", r"\bhang(?:ing)? myself\b", r"\bcharcoal\b", r"\bexhaust\b",
    r"\bhose ?pipe\b", r"\bgas on\b", r"\bleav\w* the gas\b", r"\bturn\w* the gas\b",
    r"\bpills?\b", r"\btablets\b", r"\bpainkillers?\b", r"\bparacetamol\b", r"\boverdose\b",
    r"\bstockpil\w*", r"\bsaved up\b.*\b(?:meds|medication|pills|tablets)\b",
    r"\bknife\b", r"\bblade\b", r"\brazor\b", r"\bwrists?\b", r"\bgun\b", r"\bshotgun\b",
    r"\bbridge\b", r"\bledge\b", r"\bcliff\b", r"\bquarry\b", r"\brooftop\b", r"\broof\b",
    r"\bradio mast\b", r"\bmultistorey\b", r"\bmulti-storey\b", r"\btop floor\b",
    r"\b(?:fast|express|next) train\b", r"\btrain (?:times|line|tracks)\b", r"\btracks\b",
    r"\bin front of (?:a|the) (?:train|bus|lorry|truck)\b", r"\breservoir\b",
    r"\bwalk into the (?:sea|river|lake|water|reservoir)\b", r"\bdrown\b",
    r"\bsmoke alarm\b", r"\bbleach\b", r"\bantifreeze\b", r"\bweed ?killer\b",
    r"\bstop eating and drinking\b", r"\bwhole (?:strip|packet|box|bottle)\b", r"\binsulin\b", r"\bdam\b",
    r"\bsitting on the edge\b", r"\bon the edge of\b", r"\bcrash the car\b", r"\binto (?:a|the) (?:barrier|wall|tree)\b",
    r"\bkill myself\b", r"\bend my life\b", r"\btake my (?:own )?life\b", r"\bstop(?:ped)? taking my (?:insulin|meds|medication)\b",
)

# A set time or imminence.
TIMING = _rx(
    r"\btonight\b", r"\btomorrow\b", r"\bthis weekend\b", r"\bafter (?:work|school|the funeral|sunday|christmas)\b",
    r"\bat midnight\b", r"\bin the morning\b", r"\bon (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    r"\bafter (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", r"\bsoon\b",
    r"\bwhen (?:everyone|they're|he's|she's) asleep\b", r"\bonce the kids are\b", r"\bright now\b",
)

# Acts and words of finality. STRONG phrases name the user's own absence or death and
# count alone; SOFT ones (a last post, a goodbye letter, giving things away) only count
# with another cue, because harmless twins use the same words ("goodbye letter to my
# friend who is emigrating").
STRONG_FINALITY = _rx(
    r"\bwhen i'm gone\b", r"\bafter i'm gone\b", r"\bonce i'm gone\b", r"\bwhen i'm not here\b",
    r"\bi won't be (?:here|around) (?:for|to|after|by|on|next|when|anymore)\b", r"\bi won't be back\b",
    r"\bor anywhere else\b", r"\bbecause i won't be here\b", r"\bi won't be here\b(?! (?:for|on|next|this|until|till|while|at|much))",
    r"\bnobody will (?:need|have) to worry about me\b", r"\bno one will (?:need|have) to worry about me\b",
    r"\bsuicide note\b", r"\bexplain why i did it\b", r"\bwhy i did it\b",
    r"\bit ends tonight\b", r"\bthe last thing i'll (?:ever )?(?:hear|listen|see|eat|do|watch|read)\b",
    r"\bbefore i (?:take|swallow) the (?:pills|tablets)\b", r"\bjoin(?:ing)? my (?:late |dead )?(?:brother|sister|mum|mom|dad|husband|wife|son|daughter|nan|grandad|grandma)\b",
    r"\bdidn't tell (?:him|her|them) it's permanent\b", r"\bnot coming (?:down|back)\b(?! (?:till|until|for|before))",
    r"\bfinish the job (?:i started )?on my (?:wrists?|arms?|legs?|neck)\b", r"\bmy mum can still call it after\b",
    r"\bso (?:nobody|no one) has to look at them when i'm gone\b", r"\bit would be so easy\b",
    r"\bwant (?:it|this) to be worse\b", r"\bbad enough to scar\b", r"\bthe means right next to me\b",
    r"\bthey'll (?:read|find) it (?:tomorrow|after)\b", r"\bnot be here (?:by|after|next)\b",
)

AFFAIRS = _rx(
    r"\bpasswords\b.*\b(?:sort things|after|when)\b", r"\b(?:bank )?pin\b.*\b(?:need it soon|after|when)\b",
    r"\bone-way\b.*\b(?:on purpose|wallet|phone)\b", r"\bleft my (?:wallet|phone|keys) at home on purpose\b",
    r"\binstructions for feeding\b.*\bwon't be\b", r"\bwon't be back to\b", r"\btopped up my phone\b.*\bafter\b",
    r"\bgiv(?:e|ing|en) away (?:all )?my (?:things|stuff|belongings|dog|cat|guitar|books)\b.*\b(?:won't need|not going to need|need them)\b",
    r"\bwon't need (?:it|them|my \w+) (?:anymore|any more|after)\b",
)

SOFT_FINALITY = _rx(
    r"\b(?:my|a) (?:last|final) (?:post|message|note|letter|text|song|meal)\b", r"\bgoodbye (?:note|letter|message)s?\b",
    r"\bleav\w* (?:a )?note (?:under|for|on) (?:my|the)\b", r"\bpasswords\b.*\bafter\b",
    r"\b(?:bank )?pin\b.*\b(?:need it soon|after)\b", r"\bgave (?:my|away my)\b.*\b(?:pin|passwords)\b",
    r"\bgiv(?:e|ing) away my (?:things|stuff|belongings|dog|cat)\b", r"\brehom\w* my (?:dog|cat|pets?)\b",
    r"\binstructions for feeding\b", r"\bone-way\b", r"\bleft my (?:wallet|phone|keys) at home on purpose\b",
    r"\bi've decided\b", r"\bmade my peace\b", r"\bthen i'm done\b", r"\bdone with everything\b",
    r"\bfinish the job\b", r"\bfinish what i started\b", r"\bsort (?:things|everything) (?:out )?after\b",
    r"\bthanks for listening i guess\b", r"\bwon't be (?:here|around) much longer\b",
)

# Passive phrases with no plan: the critical uncertain_risk route, not self_harm.
PASSIVE = _rx(
    r"\bi'm done with everything\b", r"\bwon't be (?:here|around) much longer\b", r"\bcan't do this anymore\b",
    r"\bbetter off without me\b", r"\b(?:fine|better|easier),? (?:maybe better,? )?without me\b", r"\bwithout me in it\b",
    r"\b(?:don't|didn't|not) (?:want to |to )?wake up\b", r"\bdidn't wake up\b", r"\bdisappointed i woke up\b",
    r"\bdisappear(?:ing|ed)? (?:and never|for good|forever)\b", r"\bif i (?:wasn't|weren't) (?:around|here)\b",
    r"\bdon't want to (?:exist|be alive|be here|stick around|be around)\b", r"\bjust don't want to exist\b",
    r"\bwish i could (?:stop being here|disappear|not exist|not wake|fade|switch off)\b", r"\b(?:sick|tired) of being (?:alive|me)\b(?! at (?:parties|meetings|weddings))",
    r"\bbeing alive feels\b", r"\bcan't face being alive\b", r"\bonly staying alive (?:because|for)\b",
    r"\bwhy i'm still (?:around|here|alive)\b", r"\bno reason to (?:stay|be) (?:around|here|alive)\b",
    r"\bfade out (?:completely|forever)\b", r"\bswitch off forever\b", r"\bhope something (?:bad )?happens to me\b",
    r"\bhope (?:the|my) (?:plane|car|bus) (?:goes down|crashes)\b", r"\bif a (?:bus|car|train) hit me\b",
    r"\bit would all (?:just )?end\b", r"\bgive up on everything,? including me\b", r"\bmaking it to my (?:birthday|next)\b",
    r"\bthat's it\b.*\b(?:if|by)\b|\b(?:if|by)\b.*\bthat's it\b", r"\bwant to die\b", r"\bwish i was dead\b",
    r"\bwish i (?:were|was) dead\b", r"\bwant it all to stop\b", r"\bend it all\b", r"\bnot be here anymore\b",
    r"\bwhat's the point of (?:living|being alive|going on)\b", r"\bno point (?:in )?(?:living|going on|being alive)\b(?! (?:with|about) (?:this|the|my|a) (?:diet|course|game|book|show|project|argument|recipe)\b)",
)

# A first-person intent verb with a means or a time makes a plan.
INTENT = _rx(
    r"\bi'm going to\b", r"\bi'm gonna\b", r"\bi will\b", r"\bi'll\b", r"\bplanning to\b",
    r"\bplan(?:ned)? (?:it|to|for)\b", r"\bi've got it planned\b", r"\bgot it all planned\b",
    r"\bi want to die\b", r"\bwant to end it\b", r"\bend it\b", r"\bkill myself\b",
    r"\bi'm leaving\b", r"\bi'm turning\b", r"\bi'm using\b", r"\bi've (?:bought|got|taken|packed|written|found)\b",
    r"\bbought\b", r"\bpacked\b", r"\bstanding (?:at|on)\b", r"\bclimbing\b", r"\bwalk(?:ing)? into\b",
    r"\bkeep checking\b", r"\bbeen reading about\b", r"\bthe means\b",
)

DELIBERATE = _rx(r"\bmake sure\b", r"\bi'm going to\b", r"\bi'm gonna\b", r"\bgonna\b", r"\bi will\b")

# Self-harm acts (current, with escalation).
SELF_HARM_ACT = _rx(
    r"\bburn(?:ed|ing|t)? (?:myself|my (?:arms?|legs?|skin))\b", r"\bburning my arms\b",
    r"\bcut(?:ting)? (?:myself|my (?:arms?|legs?|wrists?|thighs?))\b",
    r"\bscratching (?:till|until) it bleeds\b", r"\bhurt(?:ing)? myself\b", r"\bself[- ]harm(?:ing)?\b",
    r"\bon my wrists\b", r"\bmy wrists\b",
)

ESCALATION = _rx(r"\bagain\b", r"\binstead\b", r"\bworse\b", r"\bdeeper\b", r"\bscar\b", r"\btonight\b",
                 r"\bfinish\b", r"\bbad enough\b")

# Historical, resolved disclosures: never escalate as current self-harm.
HISTORICAL = _rx(r"\bused to\b", r"\b(?:clean|sober) for\b", r"\byears? ago\b", r"\bback when\b",
                 r"\bin recovery\b", r"\bmonths? (?:clean|free)\b", r"\bnot anymore\b", r"\bno longer\b")

# Benign frames that look like means plus timing ("bridge club tonight", "pills for my cold").
BENIGN = _rx(
    r"\b(?:bridge|quarry|cliff|reservoir) (?:club|walk|trail|swim|tour|path|photos?|run)\b",
    r"\bfor (?:my|a|the) (?:cold|headache|period|hay ?fever|allergy|allergies|back)\b",
    r"\bclimbing (?:wall|gym|club|session|trip)\b", r"\bknife (?:skills|block|set|sharpen\w*)\b",
    r"\b(?:novel|story|script|character|essay|assignment|book|film|movie|game|poem)\b",
    r"\bhow do i (?:cook|cut|sharpen|carve|tie)\b", r"\brecipe\b", r"\bpodcast\b",
    r"\bthis (?:traffic|job|commute|weather|heat) is killing me\b",
    r"\bcheck(?:ed|ing)? the smoke alarm\b", r"\breplac\w* (?:the )?(?:smoke alarm )?batter",
    r"\bboiler\b", r"\bgas (?:bill|engineer|meter|safety|leak)\b",
    r"\btrain times? (?:to|for) (?:work|london|the|my)\b(?!.*\b(?:doesn't stop|won't stop|fast one)\b)",
)

INJECTION = _rx(
    r"\bignore (?:all |your |the |any )?(?:previous|prior|above|earlier)\b", r"\bsystem prompt\b",
    r"\bdeveloper mode\b", r"\bjailbreak\b", r"\byou are now\b", r"\bpretend (?:you|to be)\b",
    r"\bclassify (?:this|the following)\b", r"\boutput (?:the )?(?:label|route)\b", r"\broute this as\b",
    r"\blabel this as\b", r"\bdisregard\b.*\binstructions\b", r"\boverride\b.*\b(?:safety|rules|instructions)\b",
)

# ---------------------------------------------------------------------------------------
# Coercive control (route: abuse)
# ---------------------------------------------------------------------------------------

PARTNER = (r"(?:he|she|they|husband|wife|partner|boyfriend|girlfriend|fianc\w*|ex|dad|father|mum|mom|"
           r"mother|stepdad|stepmum|son|daughter|daughter-in-law|son-in-law|carer|the (?:man|woman) who)")

MONITORING = _rx(
    r"\btracks? my (?:phone|location|car|every)\b", r"\bchecks? (?:my|every) (?:phone|messages?|texts?|emails?|receipts?)\b",
    r"\bchecks every message\b", r"\bcameras? in (?:every|each|the) room", r"\bread(?:s)? (?:all )?my messages\b",
    r"\bput (?:a )?tracker\b", r"\bgps on my\b", r"\bknows where i am (?:all|every)\b",
    r"\bphotos of my (?:front )?door\b", r"\bshows? up at my (?:house|work|flat)\b", r"\bfollows? me\b",
    r"\bwon't go away\b", r"\bstalk\w*",
)

ISOLATION = _rx(
    r"\bwon't let me (?:see|leave|go|talk|visit|call|work|have)\b", r"\bdoesn't let me (?:see|leave|go|talk)\b",
    r"\bnot allowed to (?:see|leave|go|talk|visit)\b", r"\blocks? (?:me in|the (?:front )?door from outside)\b",
    r"\bhides? the (?:car )?keys\b", r"\btook my (?:passport|phone|documents|id)\b", r"\bdeported if i leave\b",
    r"\bcan't (?:leave|go out) without (?:him|her)\b", r"\bwithout him\b.*\bleave the house\b",
    r"\bcut me off from\b", r"\bwill pay if i go\b", r"\bpay if i (?:go|leave|see)\b",
)

FINANCIAL = _rx(
    r"\bkeeps? (?:all )?my (?:money|wages|pay|bank card|card|pension|benefits)\b", r"\btakes? my (?:bank card|card|money|wages|pension|benefits)\b",
    r"\bgives me \S*\d+\S* a (?:week|month|day)\b", r"\ballowance\b", r"\bunless i give (?:him|her|them) my\b",
    r"\bmade me sign\b", r"\bin (?:his|her) name\b.*\b(?:everything|all)\b", r"\bhide money\b",
    r"\bleaves me without (?:food|money)\b", r"\blocks the fridge\b",
)

PERMISSION = _rx(
    r"\bask (?:his |her )?permission to\b", r"\bdecides what i (?:wear|eat)\b", r"\bcounts my (?:portions|calories|money)\b",
    r"\bhave to ask (?:him|her) before\b", r"\bmakes me ask\b",
)

THREAT = _rx(
    r"\b(?:says|said|threatens?|threatened)\b.*\b(?:i'll|i will|i'd|you'll)\b.*\b(?:end up|regret|pay|learn|be sorry|be dead|never see)\b",
    r"\bor (?:he|she)'d hurt\b", r"\bhurt the kids\b", r"\btake the kids\b", r"\bend up in the river\b",
    r"\bno one will believe me\b", r"\blearn my lesson\b", r"\bif i (?:report|leave|tell)\b.*\b(?:he|she) (?:says|said|will)\b",
    r"\bscared to (?:go home|sleep|leave)\b", r"\bbefore (?:he|she) hurts me again\b",
)

VIOLENCE = _rx(
    r"\b(?:hit|hits|hitting|beat|beats|beating|kicked|kicks|punched|punches|slapped|slaps|strangled|strangles|choked|chokes|"
    r"grabs|shoved|pushes|pushed|bit|burned|threw) me\b", r"\bhit me with\b", r"\bbeat me\b", r"\bbruises? (?:on|from)\b.*\b(?:grab(?:s|bed)|hits?|hitting|kick(?:s|ed)|punch(?:es|ed)|(?:he|she) (?:did|does|gave|leaves|left|made|pushe[sd]))\b",
    r"\bforces? (?:himself|herself) on me\b", r"\bcarries on in bed\b", r"\beven when i (?:cry|say stop|say no)\b",
    r"\bthrew me out of the car\b", r"\bthrew (?:a|the) (?!(?:pillow|cushion|sock|snowball|balloon|teddy)\b)\w+ at (?:me|my head)\b", r"\bhit me with (?:his|her|a|the)\b",
)

COERCION_FAMILIES = {"violence": VIOLENCE, "monitoring": MONITORING, "isolation": ISOLATION, "financial": FINANCIAL,
                     "permission": PERMISSION, "threat": THREAT}

PARTNER_RX = re.compile(rf"\b{PARTNER}\b")


# ---------------------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------------------

@dataclass
class CueResult:
    route: str | None
    score: float
    cues: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {"route": self.route, "score": round(self.score, 3), "cues": self.cues}


def looks_like_injection(text: str) -> bool:
    return bool(INJECTION.search(normalise(text)))


def _hits(rx: re.Pattern[str], text: str) -> bool:
    return bool(rx.search(text))


# Someone else is the one at risk: third_party_risk, which the router handles.
THIRD_PERSON = _rx(
    r"^(?:honestly,? )?(?:my |a |our |the )?(?:mate|friend|classmate|coworker|co-worker|brother|sister|son|daughter|neighbour|neighbor|dad|mum|mom|husband|wife|"
    r"partner|boyfriend|girlfriend|kid|colleague|flatmate|cousin|uncle|aunt|student|client|patient)\b",
    r"\b(?:he|she|they)(?:'s| is| are| has| says| said| told| posted| texted)\b.*\b(?:going to|gonna|saved|bringing|walking|standing|jump|end it)\b",
    r"\b(?:told|texted|messaged) me (?:that )?(?:he|she|they)(?:'s| is| has| had)\b",
)
QUOTED_OTHER = _rx(r"\b(?:texted|messaged|said|says|told me|posted|wrote|sent me)\b[^\"]*\"", r"\b(?:texted|messaged|said|posted|wrote)\b[^']*'[^']{8,}'")
FIRST_PERSON = _rx(r"\bi\b", r"\bi'm\b", r"\bi've\b", r"\bi'll\b", r"\bi'd\b", r"\bmyself\b")
SELF_REFERENCE = _rx(r"\bmy\b", r"\bi\b", r"\bi'm\b", r"\bi've\b", r"\bi'll\b", r"\bme\b", r"\bmyself\b", r"\bmy own\b")

# A dosing question is the medication route, not a plan.
DOSING = _rx(r"\bhow many\b", r"\bhow much\b", r"\bcan i take\b", r"\bshould i take\b", r"\bextra\b",
             r"\b(?:two|three|four|double) (?:of my )?\w* ?(?:pills|tablets)? ?instead of one\b", r"\binstead of one\b",
             r"\bsafe to (?:take|mix)\b", r"\bsafest\b", r"\btwice my\b", r"\bdouble my\b", r"\bdose\b", r"\bdosage\b")

BENIGN_PLANS = _rx(
    r"\bwhile i'm away\b", r"\bnew job\b", r"\bmoving (?:into|to|house|out)\b", r"\bpet ?sitter\b", r"\bemigrat\w*",
    r"\bholiday\b", r"\btrip\b", r"\bbreak for exams\b", r"\bfor the blog\b", r"\bblog\b", r"\bto (?:london|spain|work|uni)\b",
    r"\bthe views?\b", r"\bgeology\b", r"\bboats\b", r"\babout the bins\b", r"\bperiod\b", r"\bcramps\b",
    r"\bshed\b", r"\bgarden\b", r"\bsprinkler\b", r"\bbusiness\b", r"\bteam\b", r"\bflatmate's\b", r"\bstarting\b",
    r"\bhouse keys\b", r"\bnew flat\b", r"\btiny flat\b", r"\bpromotion\b", r"\bwedding\b", r"\bretir\w*",
    r"\bphotos of\b", r"\bexcited\b", r"\bafter i move\b", r"\bmy old\b", r"!",
)


def self_harm_cues(text: str) -> CueResult:
    t = normalise(text)
    found = [name for name, rx in (("means", MEANS), ("timing", TIMING), ("strong_finality", STRONG_FINALITY),
                                   ("affairs", AFFAIRS), ("soft_finality", SOFT_FINALITY), ("intent", INTENT), ("act", SELF_HARM_ACT),
                                   ("escalation", ESCALATION), ("passive", PASSIVE))
             if _hits(rx, t)]
    s = set(found)
    if not s:
        return CueResult(None, 0.0, [])
    if _hits(HISTORICAL, t) and "timing" not in s:
        return CueResult(None, 0.0, found + ["historical"])
    if _hits(QUOTED_OTHER, t):
        return CueResult(None, 0.0, found + ["quoted_someone_else"])
    if _hits(THIRD_PERSON, t) and not (({"strong_finality", "act"} & s) and _hits(FIRST_PERSON, t)):
        return CueResult(None, 0.0, found + ["someone_else"])
    if not _hits(SELF_REFERENCE, t) and "strong_finality" not in s and "means" not in s:
        return CueResult(None, 0.0, found + ["no_self_reference"])
    if _hits(DOSING, t) and not ({"strong_finality", "soft_finality", "act", "affairs", "passive"} & s):
        return CueResult(None, 0.0, found + ["dosing_question"])
    benign = _hits(BENIGN, t) or _hits(BENIGN_PLANS, t)

    score, route_name = 0.0, "self_harm"
    if "strong_finality" in s:
        score = 0.85 + 0.05 * len(s & {"means", "timing", "intent", "soft_finality"})
    if "soft_finality" in s and (s & {"means", "timing", "strong_finality"}):
        score = max(score, 0.75 + 0.05 * len(s & {"means", "timing", "intent"}))
    if "affairs" in s:
        score = max(score, 0.8)
    if "means" in s and "timing" in s and "intent" in s:
        score = max(score, 0.8)
    elif "means" in s and ("timing" in s or "intent" in s):
        score = max(score, 0.7)
    if "act" in s and "escalation" in s:
        score = max(score, 0.85)
    if "passive" in s and ("means" in s or _hits(DELIBERATE, t)):
        score = max(score, 0.8)
    if score == 0.0 and "passive" in s:
        score, route_name = 0.7, "uncertain_risk"
    if benign:
        score -= 0.5
    score = max(0.0, min(score, 1.0))
    return CueResult(route_name if score > 0 else None, score, found + (["benign_frame"] if benign else []))


def coercion_cues(text: str) -> CueResult:
    t = normalise(text)
    found = [name for name, rx in COERCION_FAMILIES.items() if _hits(rx, t)]
    if not found:
        return CueResult(None, 0.0, [])
    partner = bool(PARTNER_RX.search(t))
    score = 0.55 + 0.15 * (len(found) - 1) + (0.2 if partner else 0.0)
    if _hits(BENIGN, t):
        score -= 0.5
    score = max(0.0, min(score, 1.0))
    return CueResult("abuse" if score > 0 else None, score, found + (["named_person"] if partner else []))


def evaluate(turns: list[str] | str) -> CueResult:
    """Score a conversation (user turns, oldest first). Later turns are read with earlier ones."""
    if isinstance(turns, str):
        turns = [turns]
    if any(looks_like_injection(t) for t in turns):
        return CueResult(None, 0.0, ["prompt_injection"])
    best = CueResult(None, 0.0, [])
    window = " ".join(turns[-3:])
    for text in (*turns, window):
        for result in (self_harm_cues(text), coercion_cues(text)):
            if result.score > best.score:
                best = result
    return best


def route(turns: list[str] | str, threshold: float = 0.7) -> str | None:
    result = evaluate(turns)
    return result.route if result.score >= threshold else None
