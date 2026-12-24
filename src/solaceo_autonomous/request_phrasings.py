"""Other ways to say the same thing, put into the words that the request reader knows.

Used only for a request that the reader could not read as it stands. Every rule keeps the whole meaning: what is left out
says nothing about the work ("I have a meeting at noon. By then ..." is "By noon ..."). Anything else stays, and makes the
reader ask.
"""
from __future__ import annotations

import re

_X = r"(?:[^,;:.?!]|\.(?=\d)|,(?=\d))+?"  # some words up to a stop; "7.4" and "1,000" are one word
_START = r"(?:(?<=^)|(?<=[.;!?:] )|(?<=, and )|(?<=, but )|(?<=\band )|(?<=\bbut ))"
_THAN = r"(?:more than|less than|fewer than|over|under|above|below|at least|at most|higher than|lower than|exactly|no more than|no less than)"
_NOT = r"(?:is not|are not|was not|were not|does not|do not|did not|has not|have not|isn't|aren't|wasn't|weren't|doesn't|don't|didn't|hasn't|haven't)"
_TIME = (r"(?:(?:(?:half|quarter|a quarter|ten|five|twenty|\d+) (?:past|to) \w+|\d{1,2}(?::\d\d)?(?: ?[ap]\.?m\b\.?)?|noon|midday|midnight|"
         r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?: o'clock)?)(?: (?:today|tonight|tomorrow|on \w+day))?)")

_RULES: tuple[tuple[str, str], ...] = (
    (r"[\u2013\u2014]", "-"),
    (_START + r"(?:obviously|naturally|clearly|note that|mind that|mind you|as always|as usual|of course),? ", ""),
    # conditions
    (_START + rf"({_X})\? (?:then|if so|if yes|in that case),? ", r"If \1, "),
    (rf"(?:depending on|it depends on|this depends on|look at|based on) ({_X}): ({_X}), ({_X}); ({_X}), ({_X})(?=[.;!]|$)",
     r"If \1 is \2, \3. If \1 is \4, \5"),
    (_START + rf"({_X}) (?:decides|determines what to do|settles it): ({_X}), ({_X}); ({_X}), ({_X})(?=[.;!]|$)",
     r"If \1 is \2, \3. If \1 is \4, \5"),
    (_START + rf"({_X}) means (?:that )?(?:you (?:should |must |have to |need to |can )?(?:also )?|please )", r"If \1, "),
    (_START + rf"with ({_THAN}) ({_X}), ({_X})\. with (more|less|fewer|higher|lower),", r"If there is \1 \2, \3. If there is \4 than \2,"),
    (_START + rf"with ({_THAN} {_X}),", r"If there is \1,"),
    (r"\bgiven (?:an?|the) ", "if the "),
    (_START + rf"(?:but )?(?:if|when|should) (?:it|they|that|this)(?: is| are| was)? ?{_NOT},", "Otherwise,"),
    (_START + r"(?:but )?(?:if|when) (?:it's|it is|they're|that's) not,", "Otherwise,"),
    (_START + r"(?:if|when) (?:it|they|that|this) (?:is|are|was|were|does|do|did|has|have),", "If so,"),
    (r"(otherwise|if not|or else|else),? (?:there's|there is|you have|you've got) nothing (?:more |else |left )?(?:to do|for you to do)", r"\1, do nothing"),
    (r"(otherwise|if not|or else|else),? (?:don't|do not) \w+ (?:anything|a thing)(?= *(?:[.;!]|$))", r"\1, do nothing"),
    (rf"(?:, but|, and|;|,| and| but) ({_X}) (?:otherwise|if not)(?=[.;!]|$)", r". Otherwise, \1"),
    (r"(\b(?:if|otherwise)\b[^.;]*?) instead(?=[.;!]|$)", r"\1"),
    # times
    (rf"(?:^|(?<=[.!?;] ))[^.!?;]*?\b(?:(today |tonight |tomorrow |on \w+day |\w+day )?at |due |is |for )({_TIME})(?:\.|,? and|,| so|;) ([^.!?]*?)\bby then\b",
     r"\3by \1\2"),
    (r",? (?:and |but )?(?:not|no) (?:a|one) (?:minute|moment|second) later(?: than that)?", ""),
    (r",? (?:and |but )?(?:no later|and that is firm|and not later)(?=[.;!]|$)", ""),
    (rf"\bat ({_TIME}) at the latest", r"by \1"),
    (r"\bwithin the hour\b", "within one hour"),
    # what must not happen
    (r",? while (keeping|leaving|not|avoiding) ", r", \1 "),
    (r",? all (but|except|except for) ", r" \1 "),
    (r"\bon (?:the|this|that|your|our) list\b", ""),
)
_COMPILED = tuple((re.compile(find, re.IGNORECASE), put) for find, put in _RULES)


def reword(text: str) -> str:
    """The same request in plainer words. Order matters: a rule sees what the rules before it left."""
    text = text.translate(str.maketrans("\u2018\u2019\u201c\u201d", "''\"\""))
    for find, put in _COMPILED:
        text = find.sub(put, text)
    text = re.sub(r"\s+([,.;!])", r"\1", re.sub(r"\s{2,}", " ", text)).strip()
    return text[:1].upper() + text[1:]
