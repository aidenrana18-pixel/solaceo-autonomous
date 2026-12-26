"""Turn a plain-English request into the joined agent's ``Request``, or say what has to be asked.

    read("Take the red box to wherever Ann works, then tell the team.", vocabulary)

There is no model here, only a grammar and the ``Vocabulary`` of one site. The aim is never to act on a guess:

* every word must be accounted for. A leftover "not", "every Monday" or "half of" makes it ask;
* order, times, conditions and things that must not happen become ``Request.steps`` and ``Request.never``, which the
  agent keeps to. Where it is not clear how far one reaches ("do A and B if C"), it asks;
* all ways to read the sentence are tried. If two of them mean different work, it asks;
* a name that fits several things or places is a question with its options, never a pick;
* what cannot be read as it stands is tried once more with rarer ways to say things (``request_phrasings`` and the parts
  marked ``wide``). What the first try understood is never changed by that;
* what was passed over (a colour the site does not record, "from the desk") is listed in ``Reading.notes``.

Rules are not taken from the request: it can ask for them to be checked, but only the caller supplies them.
Evidence and limits: docs/reports/request-reader-20261223 and docs/reports/request-limits-20261223.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from itertools import islice
from typing import Any

from .campaign.kinship import RELATIONS
from .joined_agent import Fact, JoinedAgent, Kin, Request, Result
from .request_limits import ANY, Ban, Check, Spoken, Step, Unclear, When, spoken, window
from .request_phrasings import reword

MAX_CHARS = 1000
MAX_READINGS = 400
DEFAULT_MESSAGE = "The work is finished."


# ------------------------------------------------------------------------------------ what a site knows
@dataclass(frozen=True)
class State:
    """Something that can be made true of one thing: ("heated", mug)."""

    relation: str
    words: tuple[str, ...]  # before the name: "hot", "slice of"
    verbs: tuple[str, ...]  # "heat", "warm up"
    after: tuple[str, ...] = ()  # after the name: "(potato) slice"
    undone_by: tuple[str, ...] = ()  # relations that cannot hold at the same time
    where: tuple[str, ...] = ()  # places where it is done, so "heat it in the microwave" is not a destination


@dataclass(frozen=True)
class Lookup:
    """A kind of place that memory knows: ``question`` is asked with "{who}" filled in."""

    question: str
    choices: Mapping[str, str] = field(hash=False)  # answer as worded in notes -> place
    verbs: tuple[str, ...] = ()  # "works", "is working"
    nouns: tuple[str, ...] = ()  # "office", "workplace"


@dataclass(frozen=True)
class Act:
    """Something that can be done here, other than moving a thing: it makes ("did", name) true."""

    name: str
    verbs: tuple[str, ...]  # "restart", "back up"
    thing: str = ""
    means: tuple[str, ...] = ()  # what it is done with, as worded: "email", "the printer"
    also: tuple[str, ...] = ()  # acts that happen along with it
    gives: tuple[str, ...] = ()  # outcomes


@dataclass(frozen=True)
class Gauge:
    """Something that can be looked up: "the test result"."""

    names: tuple[str, ...]
    values: tuple[str, ...] = ()  # the words it can show; empty: it shows a number
    unit: str = ""
    after: str = ""  # the act without which it shows nothing


@dataclass(frozen=True)
class Vocabulary:
    things: Mapping[str, tuple[str, ...]]  # what can be moved -> its names, the full one with its colour ("red box")
    places: Mapping[str, tuple[str, ...]]
    at: str = "at"  # (at, thing, place)
    inside: str | None = None  # (inside, thing, container), for ``containers``
    containers: frozenset[str] = frozenset()
    states: tuple[State, ...] = ()
    lookups: tuple[Lookup, ...] = ()
    people: tuple[str, ...] = ()  # full names; a first name is enough if only one person has it
    family: tuple[Mapping[str, str], ...] = ()  # as ``campaign.kinship`` takes them
    audience: tuple[str, ...] = ("me", "us", "the team", "team", "everyone", "everybody")  # whom a message reaches
    landmarks: tuple[str, ...] = ()  # words that only help to describe where something is
    place_verbs: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # place -> "throw away"
    acts: tuple[Act, ...] = ()
    kinds: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # "log files" -> the things it covers
    outcomes: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # outcome -> how it is asked for
    gauges: Mapping[str, Gauge] = field(default_factory=dict)
    messages: bool = True  # False: the site has no way to send one
    any_copy: bool = False  # things with the same names are copies, and "the mug" may be any of them


@dataclass(frozen=True)
class Reading:
    request: Request | None
    question: str = ""  # what to ask when there is no request
    options: tuple[str, ...] = ()  # objects or places the question is about
    phrase: str = ""  # the unclear words; answer with read(..., answers={phrase: option})
    notes: tuple[str, ...] = ()  # what was assumed or passed over


# -------------------------------------------------------------------------------------------- words
def _set(text: str) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(p.split()) for p in sorted((x.strip() for x in text.split("|")), key=lambda p: -len(p.split())))


# verb: base, -ing, participle
_VERBS = {b: (i, p) for b, i, p in (v.split() for v in """
move moving moved|take taking taken|bring bringing brought|send sending sent|put putting put|place placing placed
shift shifting shifted|transfer transferring transferred|deliver delivering delivered|relocate relocating relocated
carry carrying carried|drop dropping dropped|set setting set|leave leaving left|get getting gotten|ship shipping shipped
forward forwarding forwarded|haul hauling hauled|return returning returned|store storing stored|stick sticking stuck
position positioning positioned|lay laying laid|drive driving driven|throw throwing thrown|toss tossing tossed
transport transporting transported|pass passing passed|insert inserting inserted|stash stashing stashed
load loading loaded|rest resting rested|sit sitting sat|dump dumping dumped|slide sliding slid|placing placinging placinged
""".replace("\n", "|").strip("|").split("|"))}
_GET = {b: (i, p) for b, i, p in (v.split() for v in (
    "pick picking picked|move moving moved|grab grabbing grabbed|get getting gotten|find finding found|"
    "take taking taken|fetch fetching fetched|collect collecting collected|retrieve retrieving retrieved|"
    "gather gathering gathered|locate locating located").split("|"))}
_PARTICLES = _set("over|off|down|back|away|up|along|across|out|straight|directly|together|both")
_PREP = _set("to|in|into|onto|on|at|inside|inside of|in to|on to|over to|across to|through to|on top of|upon|within|"
             "back to|back in|back into|back on|back onto|down on|over in|over at|off at|off in|off to|"
             "straight to|directly to|up in|up on|atop|on to the top of|in the top of")
_NEAR = _set("under|underneath|beneath|below|above|over|next to|near|nearest|closest to|by|beside|behind|in front of|"
             "to the left of|to the right of|on the left of|on the right of|left of|right of|across from|against|"
             "on the left side of|on the right side of|opposite|close to|nearest to|adjacent to")
_SIDES = _set("on the left|on the right|to the left|to the right|in the middle|in the corner|on the wall|"
              "on the floor|in the room|on the end|on the far left|on the far right|on the left side|on the right side")
_LOOKS = set((
    "red blue green yellow orange purple pink brown black white grey gray silver gold golden dark light tan "
    "beige big small large little tall short long wide narrow round square rectangular oval wooden wood metal "
    "plastic glass ceramic marble old new closed open opened shut empty full heavy nearby far left right top "
    "bottom upper lower middle nearest closest other main single lone same smaller larger biggest smallest "
    "tiny thin thick kitchen bathroom bedroom living room office nearest leather cardboard stainless steel "
    "colored coloured shiny lit unlit medium sized leftmost rightmost clear").split())
_PARTS = _set("back of|top of|edge of|middle of|inside of|bottom of|surface of|center of|centre of|"
              "end of|corner of|seat of|city of|town of|tank of")
_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
_START = _set("""please|first|can you|could you|would you|will you|can we|could we|would you mind|do you mind|i need you to|
i want you to|i would like you to|we need you to|we want you to|i would like to|hey|hi|hello|solaceo|kindly|just|
go ahead and|let us|you need to|you should|you must|you have to|ok|okay|now|so|i would appreciate it if you|however|though|also please|i want|it is important that you|be so kind as to|remember to|go|time to|
it is time to|try to|
hey solaceo|hi solaceo|hello solaceo|hey there|hi there|the task is to|your task is to|your job is to|also""")
_END = _set("""please|thanks|thank you|thank you very much|thanks a lot|many thanks|for me|for us|asap|now|right now|
right away|straight away|immediately|when you can|when you get a chance|as soon as possible|if you can|too|as well|
if you do not mind|cheers|while you are at it|under any circumstances|at any point|at any time|whatever happens|today please|of course|
though|however|either|yet|as yet|if possible|no matter what|for the moment|at the moment|this time|at all|in the meantime|meanwhile|when you do that|while you do that|as you go|
there|on this one|at any cost|for any reason|in the process|along the way""")
_WANT = _set("i want|i need|i would like|we want|we need|we would like|have|get|make sure|make sure that|make sure to have|"
             "ensure|ensure that|see that|see to it that|be sure that|please have|please get")
_SURE = _set("make sure|make sure that|ensure|ensure that|see that|see to it that|be sure that")
_MUST = _set("should|must|needs to|need to|has to|have to|ought to|is to|are to")
_GOES = _set("go|be|end up|get|be placed|be going")
_JOIN = _set("and|then|and then|next|after that|and after that|afterwards|and afterwards|finally|and finally|"
             "lastly|first|firstly|second|secondly|also|and also|plus|to then|before you|before|once there|"
             "only then|and only then|only after that|after this|and after this|after which|once that is done|when that is done|"
             "with that done|then finally|and at the end|at the end|and last|last|and last of all|last of all|and lastly|"
             "when you are there|to|so|and so|and to|when you get there|and lastly|as well as|but|third|near to the oven|from the counter top|with water")
_JOIN = tuple(j for j in _JOIN if j[0] != "before")
_TELL = _set("tell|let|notify|inform|message|text|ping|update|alert|email")
_NOTE = _set("send a message|send the message|send a note|send an update|send word|report back|report|report in|confirm|"
             "drop a note|post a message|post an update|send a text|leave a message|leave a note|give an update|check in|"
             "send a confirmation|send confirmation")
_GIVE = _set("send|drop|give|leave|write")
_A_NOTE = _set("a message|a note|an update|the message|word|a line|a text|a heads up|a shout|a confirmation|a ping")
_DONE_WHAT = _set("it|that|this|everything|the move|the job|the work|you|all|they|all of it|all that|both|"
                  "the task|things|all of that|the delivery")
_DONE = _set("done|finished|complete|completed|there|moved|delivered|in place|arrived|over|sorted|ready|through|"
             "all done|been done|been moved|been delivered|finished it|done it|done that|done so|gone through|"
             "all finished|all set")
_ALLOWED = _set("allowed|permitted|ok|okay|allowed by the rules|within the rules|ok with the rules|authorised|authorized")
_RULES = _set("the rules|rules|the policy|policy|our rules|our policy")
_KIN = {**{r: r for r in RELATIONS}, "mum": "mother", "mom": "mother", "dad": "father", "grandma": "grandmother",
        "grandpa": "grandfather", "granny": "grandmother", "grandad": "grandfather", "granddad": "grandfather",
        "nan": "grandmother"}
_SPLIT = (("n't", " not"), ("i'd", "i would"), ("'re", " are"), ("'ve", " have"), ("'ll", " will"))
# Joining words that also say "in this order".
_ORDERED = {"end", "last", "then", "next", "after", "afterwards", "finally", "lastly", "second", "secondly", "third", "there", "once"}
_NO = _set("do not|never|not|do not ever|must not|should not|you must not|you should not|you may not|you can not|we must not|"
           "be careful not to|make sure not to|make sure you do not|make sure that you do not|under no circumstances|"
           "whatever you do , do not|take care not to|be sure not to|there is no need to|no need to|you need not|you do not have to|you do not need to|"
           "there is no need for you to|i do not want you to|we do not want to|i do not want to|you are not to|you are not allowed to|please never|"
           "refuse to|on no account|by no means|not yet|it is not necessary to")
_NO_ING = _set("without|avoid|no|and without|but without|, without|do not start|refrain from")
_MAY_NOT = _set("must not|should not|may not|can not|is not to|are not to|must never|should never|is never to|are never to|ought not to")
_TOUCH = _set("touch|disturb|change|alter|modify|affect|use|handle|interfere with|mess with|tamper with")
_TOUCHED = _set("touched|disturbed|changed|altered|modified|affected|used|handled|interfered with|tampered with")
_TOUCHING = _set("touching|disturbing|changing|altering|modifying|affecting|using|handling|interfering with|messing with|tampering with")
_ANYTHING = _set("anything|any item|any items|any of the items|any of them|any of it|any thing|any things|a thing|a single thing")
_OTHERS = _set("anything else|any other thing|any other things|any other item|any other items|the others|any of the others|the rest|"
               "the other things|the other items|any of the rest|everything else|all other things|all the other things|the other ones")
_STILL = _set("where it is|where they are|where it stands|as it is|as they are|as is|alone|untouched|unchanged|in place|put|be")
_ONLY = _set("and nothing else|but nothing else|, nothing else|nothing else|only|and only that|and that is all|and no others|and no other")
_IF = _set("if|only if|but only if|as long as|so long as|provided|provided that|providing|providing that|assuming|assuming that|"
           "only when|but only when|in case|in the event that|should|on condition that|on the condition that|given that")
_UNLESS = _set("unless|except if|except when|but not if|not if")
_WAIT = _set("when|once|as soon as|after|only once|only after|but only once|but only after|not until|but not until|not before|"
             "but not before|wait until|hold off until|as soon as you see that|whenever")
_ELSE = _set("otherwise|if not|or else|else|failing that|if it is not|if that is not the case|if not so|and if not|but if not|in any other case")
_NOTHING = _set("do nothing|leave it|leave it alone|leave it where it is|leave it as it is|leave everything as it is|do nothing at all|"
                "do not do anything|skip it|skip that|stop there|you can skip it|leave them alone|leave them")
_IN_ORDER = _set("in that order|in this order|in the order given|in exactly that order|in that exact order|in order|one after the other|"
                 "in this exact order|in exactly this order|in the given order|strictly in that order")
_NO_ORDER = _set("in any order|in whatever order|in either order|the order does not matter|order does not matter|in no particular order")
_ONCE_DONE = _set("must be done|has to be done|should be done|needs to be done|must be finished|has to be finished|should be finished|"
                  "needs to be finished|must be complete|must be completed|has to be complete|is due|are due|must happen|has to happen|"
                  "should happen|needs to happen|must all be done|should all be done|have to be done|need to be done|must be over|"
                  "must be there|has to be there|have to be there|should be there|needs to be there|must be ready|has to be ready")
_ALL_OF_IT = _set("it|this|that|everything|all of it|all of this|all this|the work|the job|all of that|they|both|the whole job|the whole thing|all")
_MORE = {">": _set("above|over|more than|greater than|higher than|exceeds|exceeding|larger than|bigger than|longer than|hotter than|warmer than"),
         ">=": _set("at least|no less than|not less than|not below|not under|no lower than"),
         "<": _set("below|under|less than|fewer than|lower than|smaller than|shorter than|colder than|cooler than"),
         "<=": _set("at most|no more than|not more than|not above|not over|no higher than|up to|no greater than"),
         "is": _set("exactly|equal to|equals")}
_BE = _set("is|are|was|were|comes back|come back|comes back as|comes out as|comes out|says|say|shows|show|reads|read|turns out to be|"
           "turns out|turns|turn|turned|goes|went|is showing|be|show|come back clean as|finds|find|found|turns up|turn up|comes up with|gives|has|have|gets|reports|report|returns|return|becomes|looks|stands at|has come back|comes up as|comes up|remains|stays")
_IRREGULAR = {b: (i, p) for b, i, p in (v.split() for v in (
    "run running run|write writing written|make making made|cut cutting cut|read reading read|"
    "build building built|shut shutting shut|feed feeding fed|heat heating heated|freeze freezing frozen|"
    "do doing done|begin beginning begun|draw drawing drawn|give giving given|hold holding held|"
    "keep keeping kept|keep keeping kept|spin spinning spun|split splitting split|grind grinding ground|"
    "tell telling told|sell selling sold|pay paying paid|let letting let|reset resetting reset|"
    "rebuild rebuilding rebuilt|rerun rerunning rerun|rewrite rewriting rewritten|undo undoing undone|"
    "redo redoing redone|find finding found|teach teaching taught|wind winding wound|blow blowing blown|"
    "show showing shown|hang hanging hung|light lighting lit|lead leading led|break breaking broken|"
    "choose choosing chosen|go going gone").split("|"))}
_DUE = _set("must be done|has to be done|have to be done|should be done|needs to be done|need to be done|must be finished|has to be finished|"
            "have to be finished|should be finished|needs to be finished|need to be finished|must be ready|has to be ready|have to be ready|"
            "should be ready|needs to be ready|need to be ready|must be complete|has to be complete|must be completed|has to be completed|"
            "should be complete|should be completed|needs to be complete|needs to be completed|must be over|has to be over|is due|are due|"
            "is needed|are needed|is wanted|is to be done|is to be finished|is to be ready|must happen|has to happen|should happen|needs to happen|"
            "have to happen|must be in|has to be in|must be through|can not be later than|must not be later than|should not be later than|may not be later than|"
            "must be in place|has to be in place|will be needed|done|finished|ready|complete|completed|must|has to|should|")
_COMES = _set("must|should|has to|have to|needs to|need to|is to|are to|can|may|ought to|")
_HAPPEN = _set("come|comes|go|goes|happen|happens|be done|be finished|is done|is finished|are done|be complete|be completed|is|are|be|take place|be carried out|"
               "be over|run|start|begin|have to be done|be ready|get done|gets done|follow|")
_FIRST = _set("first|first of all|before everything else|before anything else|before the rest|before all else|at the start|at the beginning|before the others|"
              "ahead of everything else|first thing|the very first|beforehand|before that|before you do that|before doing that|before doing so|before you do|before all the others|before any of that|before the other two|"
              "at the very beginning|at the very start")
_LAST = _set("last|last of all|at the end|at the very end|at last|as the last thing|after everything else|after all the others|after the others|after the rest|"
             "after all the rest|until last|until the end|for last|for the end|to the end|until the very end|as the last step|as the final step|"
             "as the last one|after all of that|very last|when everything else is done|once everything else is done|after the other two")
_OUT = _set("out|out of it|out of this|out of that|off the list|for another day|for another time|out this time")
_SO = _set("if so|if yes|if it is|if they are|if that is the case|in that case|if it does|if they do|if that is so|if this is the case|if that holds")
_DONE_NOW = _set("is done|are done|is finished|are finished|is complete|are complete|is over|are over|has finished|have finished|is completed|"
                 "has been done|have been done|has been finished|are completed|is through|is out of the way|is behind you|is ready|has been completed")
_ANYWAY = _set("in any case|either way|regardless|in either case|anyway|whatever it says|whatever the result|no matter which|no matter what it says|"
               "whichever it is|always|in both cases")
# The wide pass: only for a request that could not be read without these.
_WIDE_DUE = (*_DUE, *_set("|".join(f"{a} {b}" for a in ("must be", "has to be", "have to be", "needs to be", "need to be", "should be", "is to be", "being",
             "") for b in ("over", "settled", "sorted", "through", "in", "there", "wrapped up", "ready", "done", "finished", "complete", "completed", "out",
             "delivered", "on my desk", "in hand"))), *_set(
             "can not wait past|can not be later than|must not slip past|no later than|just has to happen|only has to happen|just needs to happen|"
             "just has to be done|only has to be done|just needs to be done"))
_WIDE_FIRST = _set("the first thing you do|the first thing to do|the first thing|the first step|the first one|the first job|first in line|up first")
_WIDE_LAST = _set("the last thing you do|the last thing to do|the last thing|the last step|the last one|the last job|at the tail end")
_REVERSED = _set("in reverse|in reverse order|in the reverse order|in the opposite order|in opposite order|the other way round|the other way around|"
                 "but the other way round|but the other way around|reverse this order|reverse that order|reverse the order|but in reverse|"
                 "but in reverse order|but in the opposite order|in the reverse of that order")
_SWAPPED = _set("swap the last two|switch the last two|swap the last two around|the last two swapped")
_ACTUALLY = _set("- actually no ,|- actually ,|- actually|- no ,|actually no ,|actually ,|actually|no ,|sorry ,|- sorry ,|, but|but|or rather ,|- or rather ,")
_KEEP_ORDER = (*_IN_ORDER, *_set("follow this order|follow that order|stick to this order|stick to that order|keep to this order|keep to that order|"
               "keep this order|keep that order|in the order listed|in the order i listed them|in the listed order|that order matters|this order matters|"
               "the order matters|order matters|one by one in this order|in just that order|in just this order"))
_NO_RUSH = (*_set("|".join(f"{a} {b}" for a in ("the other", "the other one", "the others", "the rest", "the other two", "the other ones", "everything else")
            for b in ("can follow", "can wait", "can come later", "can be done later", "can be later", "whenever", "whenever you like", "any time",
                      "can be done any time", "can be in any order", "can come in any order", "can be done in any order", "in any order", "is not urgent",
                      "are not urgent", "can follow later", "can happen later", "can happen whenever", "can happen any time", "has no deadline",
                      "have no deadline", "has no rush", "when you can"))),
            *_set("|".join(f"{a} {b}" for a in ("there is no rush for", "no rush for", "there is no hurry for", "no hurry for", "there is no rush on",
                                                "no rush on", "there is no deadline for", "no deadline for", "there is no rush with", "take your time with")
                           for b in ("the other", "the other one", "the others", "the rest", "the other two", "everything else"))))
_BOTH_YOURS = _set("both are yours|both of them are yours|both are your job|both are your jobs|both are up to you|both are for you|both are on you|take care of both|"
                   "take care of both of them|see to both|handle both|deal with both|do both|please do both|both are needed|both need doing|both are to be done|"
                   "i need both|i need both of them|i want both|we need both|i am counting on you for both|i'm counting on you for both|"
                   "i'm counting on you for the two of them|i am counting on you for the two of them|all are yours|all three are yours|take care of all three|"
                   "take care of all of them|do all three|both jobs are yours|both tasks are yours|you are doing both|both fall to you")
_YOURS = _set("is your job too|is your job as well|is also your job|is yours too|is yours as well|is up to you too|is on you too|is your task too|"
              "is also yours|is also up to you|is for you too|is for you as well|is your job|is needed too|is needed as well|needs doing too|needs doing as well|is part of the job")
_OFF = _set("|".join(f"{a} {b}" for a in ("is", "are") for b in (
    "off the table", "out of bounds", "ruled out", "not an option", "not allowed", "forbidden", "out of the question", "prohibited", "a no - go", "no option",
    "not permitted", "not acceptable", "banned", "not wanted", "off limits", "not on", "not to be used", "excluded", "unacceptable", "not okay", "not ok")))
_STAY = _set("open|closed|running|plugged in|connected|in place|intact|locked|unlocked|private|available|online|on|off|up|as it is|as they are|frozen|sealed|"
             "active|public|unlabelled|unlabeled|unsent|empty|full")
_SPARED = _set("excepted|excluded|aside|not included|being the exception|being the only exception")
_REASON_FOR = {"they", "he", "she", "it", "somebody", "someone", "people", "a", "an", "the"}
_LIMITING = set((
    "not no never none nothing only must should shall to need needs before after until till unless if when while once first last then and but or nor "
    "except without wait stop also too please instead ask tell let allowed allow careful sure later earlier today tomorrow tonight now soon by again still yet "
    "forbidden dangerous want wants because so do does don't you your").split())
_SUBJECT = {"the", "my", "our", "his", "her", "their"}
_WHO = {"i", "we", "they", "he", "she"}
_NEEDS = _set("needs|need|wants|want|will need|will want|expects|expect|is expecting|are expecting|is waiting for|are waiting for|must have|has to have|"
              "have to have|would like|asked for|has asked for|collects|collect|picks up|pick up|is counting on|are counting on")
_ONE = ("it", "that", "this", "the item", "the object")
_IS = {"it", "that", "everything", "what", "where", "who", "this", "there", "here", "all", "job", "work"}


@dataclass(frozen=True)
class _Tok:
    low: str
    raw: str
    quote: bool = False


def _tokens(text: str) -> list[_Tok]:
    text = text.translate(str.maketrans("\u2018\u2019\u201c\u201d", "''\"\""))
    out: list[_Tok] = []
    for m in re.finditer(r'"([^"]+)"|[A-Za-z0-9]+(?:\'[A-Za-z]+)*|\'|[^\sA-Za-z0-9]', text):
        if m[1] is not None:
            out.append(_Tok('"', m[1], True))
            continue
        raw, low = m[0], m[0].lower()
        for end, full in _SPLIT:
            if low.endswith(end):
                low = "can not" if low == "can't" else "will not" if low == "won't" else low[: -len(end)] + full
                raw = low
        if low == "cannot":
            low = raw = "can not"
        if low == "let's":
            low = raw = "let us"
        if low.endswith("'s"):
            low, raw = low[:-2] + (" is" if low[:-2] in _IS else " 's"), raw[:-2] + " 's"
        if low == "'":  # "the parents' house"
            low = raw = "'s"
        out += [_Tok(a, b) for a, b in zip(low.split(), raw.split(), strict=True)]
    return out


def _form(verb: str, form: str) -> set[tuple[str, ...]]:
    """ "back up" -> "backing up"; where the spelling can go two ways, both."""
    first, *rest = verb.lower().split()
    if form == "base":
        return {(first, *rest)}
    known = _VERBS.get(first) or _GET.get(first) or _IRREGULAR.get(first)
    if known:
        return {(known[form == "done"], *rest)}
    end = "ing" if form == "ing" else "ed"
    out = {first + end, first + first[-1] + end}
    if first.endswith("e"):
        out = {first[:-1] + end, *((first + end,) if form == "ing" else ())}
    elif first.endswith("y") and form == "done":
        out.add(first[:-1] + "ied")
    return {(w, *rest) for w in out}


def _heads(vocab: Vocabulary) -> dict[str, tuple[str, ...]]:
    """Also "the folder" for the scans folder; if there are two folders, it fits both."""
    names = vocab.things
    taken = {w.lower() for wordings in names.values() for w in wordings} | {w for k in vocab.kinds for w in _numbers(k.lower())}
    return {o: (*wordings, *dict.fromkeys(h for w in wordings if len(w.split()) > 1 and len(h := w.lower().split()[-1]) > 1 and h not in taken))
            for o, wordings in names.items()}


def _numbers(word: str) -> set[str]:
    """A word for several things, and for one of them."""
    ones = {word[:-3] + "y"} if word.endswith("ies") else {word[:-2]} if re.search(r"(sses|xes|ches|shes)$", word) else {word[:-1]}
    return {word, *(ones if word.endswith("s") else _plural(word))}


def _bare(name: str) -> str:
    return re.sub(r"^(the|an?) ", "", name.lower())


def _plural(word: str) -> set[str]:
    if not word.isalpha():
        return set()
    out = {word + "s"}
    if re.search(r"(s|x|z|ch|sh|o)$", word):
        out.add(word + "es")
    if re.search(r"[^aeiou]y$", word):
        out = {word[:-1] + "ies"}
    if word.endswith(("f", "fe")):
        out.add(re.sub(r"fe?$", "ves", word))
    return out


# ---------------------------------------------------------------------------------- what was said
@dataclass(frozen=True)
class _Ref:
    """Some things or one place, as worded."""

    phrase: str
    fits: tuple[str, ...] = ()
    count: int | str = 1  # a number, "all" or "both"
    states: tuple[str, ...] = ()
    holds: tuple[_Ref, ...] = ()
    pronoun: bool = False
    fact: tuple[Lookup, str, str] | None = None  # (lookup, person, relation or "")
    notes: tuple[str, ...] = ()
    fresh: bool = False  # "a mug": another one than before, if there is one
    carried: str = ""  # "(the knife) in the cup"
    minus: tuple[_Ref, ...] = ()  # "everything except the crate"
    others: bool = False  # "anything else"
    only: bool = False  # "only the crate"
    counted: bool = False  # "parcels 1 and 2": named one by one
    short: bool = False  # "the wedding one": part of a name
    which: str = ""  # "former", "latter", "other": one of the two that were named
    ordered: bool = False  # "one by one: A, B, C"


@dataclass(frozen=True)
class _Clause:
    # Work: move, get, state, act, outcome, message, rules, there, ban. What stands between it: then, first, stop, if, else, time,
    # order, only.
    kind: str
    things: tuple[_Ref, ...] = ()
    place: _Ref = _Ref("")
    text: str | None = None
    notes: tuple[str, ...] = ()
    shift: int = 0  # -1: said as "after doing ..." of later work, so it comes first; 1: "before doing ..."
    lead: bool = False  # an "if" or a time that stands before the work, and so covers the rest of the sentence
    said: Spoken | None = None
    when: tuple[Any, ...] = ()  # raw checks of an "if"
    holds: bool = True
    refs: tuple[tuple[_Clause, ...], ...] = ()  # what an order or a time is about


_THEN = _Clause("then")
_MARKS = {"then", "first", "stop", "if", "else", "time", "order", "only", "loose", "nothing", "early", "late", "so", "inorder", "also", "anyway",
          "reversed", "swapped", "reason"}


class _Ask(Exception):
    def __init__(self, question: str, options: Iterable[str] = (), phrase: str = "", unfinished: bool = False, unknown: bool = False) -> None:
        super().__init__(question)
        self.unknown = unknown  # words that mean nothing here
        self.unfinished = unfinished  # a reading that leaves something hanging gives way to one that does not
        self.question, self.options, self.phrase = question, tuple(options), phrase


Found = list[tuple[Any, int]]


def _memo(fn: Callable[..., Iterable[tuple[Any, int]]]) -> Callable[..., Found]:
    def wrapped(self: _Parser, i: int, *args: Any) -> Found:
        key = (fn.__name__, i, args)
        if key not in self.seen:
            self.seen[key] = []
            found: Found = []
            for item in fn(self, i, *args):
                if item not in found:
                    found.append(item)
                    self.far = max(self.far, item[1])
            self.seen[key] = found
        return self.seen[key]
    return wrapped


class _Index:
    """Names -> objects. The colour or size in a name is kept apart, so "the box" fits every box."""

    def __init__(self, names: Mapping[str, tuple[str, ...]]) -> None:
        self.rows: dict[tuple[str, ...], list[tuple[str, frozenset[str], bool]]] = {}
        for obj, wordings in names.items():
            for wording in wordings:
                words = [t.low for t in _tokens(wording)]
                looks = []
                while len(words) > 1 and words[0] in _LOOKS:
                    looks.append(words.pop(0))
                head = words.index("of") - 1 if "of" in words[1:] else len(words) - 1  # "bars of soap"
                for word, plural in [(words[head], False), *((p, True) for p in _plural(words[head]))]:
                    self.rows.setdefault((*words[:head], word, *words[head + 1:]), []).append((obj, frozenset(looks), plural))
        self.longest = max(map(len, self.rows), default=0)

    def at(self, toks: list[_Tok], i: int) -> tuple[tuple[str, ...], int] | None:
        for n in range(min(self.longest, len(toks) - i), 0, -1):
            key = tuple(t.low for t in toks[i:i + n])
            if key in self.rows:
                return key, i + n
        return None

    def fits(self, key: tuple[str, ...], looks: tuple[str, ...]) -> tuple[tuple[str, ...], bool, tuple[str, ...]]:
        """Objects that fit, whether the word is a plural, and looks that the site does not record."""
        rows = self.rows[key]
        plural = all(p for _, _, p in rows)
        known = set().union(*(r[1] for r in rows))
        if not known:
            return tuple(dict.fromkeys(o for o, _, _ in rows)), plural, looks
        return tuple(dict.fromkeys(o for o, has, _ in rows if set(looks) <= has)), plural, ()


# --------------------------------------------------------------------------------------- the grammar
class _Parser:
    def __init__(self, text: str, vocab: Vocabulary, wide: bool = False) -> None:
        self.toks, self.v, self.wide = _tokens(text), vocab, wide
        self.seen: dict[Any, Found] = {}
        self.far = 0
        self.things, self.places = _Index(_heads(vocab) if vocab.acts else vocab.things), _Index(vocab.places)
        self.marks = _Index({m: (m,) for m in vocab.landmarks})
        self.states = [(tuple(w.split()), s.relation) for s in vocab.states for w in s.words]
        self.state_after = [(tuple(w.split()), s.relation) for s in vocab.states for w in s.after]
        self.people = {tuple(p.lower().split()): p for p in vocab.people}
        firsts: dict[str, list[str]] = {}
        for p in vocab.people:
            firsts.setdefault(p.lower().split()[0], []).append(p)
        self.people |= {(f,): ps[0] for f, ps in firsts.items() if len(ps) == 1 and (f,) not in self.people}
        self.audience = _set("|".join(vocab.audience)) if vocab.audience else ()
        self.kinds = {tuple(w.split()): members for k, members in vocab.kinds.items() for w in _numbers(k.lower())}
        self.gauges: dict[tuple[str, ...], tuple[str, ...]] = {}
        for g, gauge in vocab.gauges.items():
            for name in gauge.names:
                key = tuple(t.low for t in _tokens(_bare(name)))
                self.gauges[key] = (*self.gauges.get(key, ()), g)
        verbs = sorted({v.lower() for a in vocab.acts for v in a.verbs})
        self.act_verbs = {form: [(words, v) for v in verbs for words in _form(v, form)] for form in ("base", "ing", "done")}
        self.due = _WIDE_DUE if wide else _DUE
        self.first, self.last = (*_FIRST, *(_WIDE_FIRST if wide else ())), (*_LAST, *(_WIDE_LAST if wide else ()))
        self.short = self.shorts() if wide else {}
        self.said_gauges = dict(self.gauges)  # their own names only
        if wide:
            self.more_gauges()

    def more_gauges(self) -> None:
        """ "the ticket is open" for the state of the ticket, "50 photos" for the number of photos, "14 days left" for days left on it."""
        states = {"state", "status", "result", "outcome", "condition", "availability", "approval", "check", "convergence"}
        out: dict[tuple[str, ...], tuple[str, ...]] = {}
        for key, names in self.gauges.items():
            of = key.index("of") if "of" in key else 0
            at = min((key.index(w) for w in ("of", "on", "in", "for", "since", "from") if w in key), default=0)
            parts = [key[of + 1:]] if of and (key[of - 1] in states or key[:of] in (("number",), ("count",), ("amount",))) else []
            parts += [key[:-1]] if len(key) > 1 and key[-1] in states | {"count"} else []
            parts += [key[:at]] if at and key[:at] not in (("number",), ("count",), ("amount",)) and key[at - 1] not in states else []
            for part in parts:
                part = part[1:] if part[:1] == ("the",) else part
                if part and part not in self.gauges and not any(part == w for form in self.act_verbs.values() for w, _ in form):
                    out[part] = tuple(dict.fromkeys((*out.get(part, ()), *names)))
        self.gauges |= out

    def shorts(self) -> dict[tuple[str, ...], tuple[str, ...]]:
        """Parts of names: "the wedding (one)" for the wedding album. A word that already means something else here is left out."""
        taken = {w for form in self.act_verbs.values() for words, _ in form for w in words} | {w for k in self.kinds for w in k}
        taken |= {w for a in self.v.acts for m in a.means for w in _bare(m).split()} | {"of", "the", "a", "an", "and", "to", "for", "in", "on", "'s", "with", "from"}
        out: dict[tuple[str, ...], tuple[str, ...]] = {}
        for obj, wordings in self.v.things.items():
            for wording in wordings:
                words = [t.low for t in _tokens(_bare(wording))]
                for i in range(len(words)):
                    for j in range(i + 1, len(words) + 1):
                        part = tuple(words[i:j])
                        if j - i == len(words) or part[0] in taken or part[-1] in taken or not re.search(r"[a-z]{2}", part[-1]):
                            continue
                        for key in {part, *((*part[:-1], p) for p in _plural(part[-1]))}:
                            if key not in self.things.rows and obj not in out.get(key, ()):
                                out[key] = (*out.get(key, ()), obj)
        return out

    # -- small pieces: each returns every way to read what starts at i, as (value, next position)
    def low(self, i: int) -> str:
        return self.toks[i].low if i < len(self.toks) and not self.toks[i].quote else ""

    def one(self, i: int, phrases: Iterable[tuple[str, ...]]) -> list[int]:
        out = [i + len(p) for p in phrases if tuple(t.low for t in self.toks[i:i + len(p)] if not t.quote) == p]
        self.far = max([self.far, *out])
        return out

    def maybe(self, i: int, phrases: Iterable[tuple[str, ...]]) -> list[int]:
        return [*self.one(i, phrases), i]

    def joins(self, i: int, phrases: Iterable[tuple[str, ...]]) -> list[tuple[tuple[_Clause, ...], int]]:
        """Like ``one``, with a mark for the words that say "in this order"."""
        return [((_THEN,) if _ORDERED & {t.low for t in self.toks[i:j]} else (), j) for j in self.one(i, phrases)]

    def words(self, i: int, j: int) -> str:
        return " ".join(t.raw for t in self.toks[i:j]).replace(" 's", "'s")

    def verb(self, i: int, table: Mapping[str, tuple[str, str]], form: str) -> list[int]:
        words = {"base": set(table), "ing": {v[0] for v in table.values()}, "done": {v[1] for v in table.values()}}
        return [i + 1] if self.low(i) in words[form] else []

    # -- people and remembered places
    @_memo
    def person(self, i: int) -> Iterable[tuple[Any, int]]:
        for n in (3, 2, 1):
            name = self.people.get(tuple(t.low for t in self.toks[i:i + n]))
            if name and len(self.toks) >= i + n:
                yield name, i + n
                return
        j = i
        while j < len(self.toks) and j < i + 3 and re.fullmatch(r"[A-Z][A-Za-z]+", self.toks[j].raw) \
                and (self.toks[j].low,) not in self.places.rows:
            j += 1
        if j > i:
            yield self.words(i, j), j

    @_memo
    def who(self, i: int) -> Iterable[tuple[Any, int]]:
        """(person, relation): "Ann", "Ann's son", "the son of Ann"."""
        for name, j in self.person(i):
            yield (name, ""), j
            if self.low(j) == "'s" and self.low(j + 1) in _KIN:
                yield (name, _KIN[self.low(j + 1)]), j + 2
        for j in self.maybe(i, (("the",),)):
            if self.low(j) in _KIN and self.low(j + 1) == "of":
                for name, k in self.person(j + 2):
                    yield (name, _KIN[self.low(j)]), k

    @_memo
    def remembered(self, i: int) -> Iterable[tuple[Any, int]]:
        """A place that memory has to supply: "wherever Ann works", "the city Ann works in", "Ann's office"."""
        for lookup in self.v.lookups:
            kinds = _set("|".join(("city", "town", "place", "location", *lookup.nouns)))
            verbs, nouns = _set("|".join(lookup.verbs)), _set("|".join(lookup.nouns or ("\0",)))
            starts = self.one(i, _set("where|wherever|to where|to wherever"))
            starts += [m for j in self.one(i, _set("the|whichever|whatever|which|any")) for k in self.one(j, kinds)
                       for m in self.maybe(k, _set("where|that|which|in which|in that"))]
            for j in starts:
                for who, k in self.who(j):
                    for m in self.one(k, verbs):
                        for end in self.maybe(m, _set("in|at|now|in now|at now|right now")):
                            yield self._fact(lookup, who, i, end), end
            for who, j in self.who(i):
                if self.low(j) == "'s":
                    for end in self.one(j + 1, nouns):
                        yield self._fact(lookup, who, i, end), end
            for j in self.maybe(i, (("the",),)):
                for k in self.one(j, nouns):
                    if self.low(k) == "of":
                        for who, end in self.who(k + 1):
                            yield self._fact(lookup, who, i, end), end

    def _fact(self, lookup: Lookup, who: tuple[str, str], i: int, j: int) -> _Ref:
        return _Ref(self.words(i, j), fact=(lookup, *who))

    # -- things and places by name
    @_memo
    def described(self, i: int) -> Iterable[tuple[Any, int]]:
        """Words that say where something is now, or which one it is. They are noted, never used to choose."""
        for start in self.maybe(i, _set("that is|which is|that are|which are|from|off|off of|,")):
            for j in self.one(start, _SIDES):
                yield self.words(i, j), j
            near = self.one(start, _NEAR)
            inside = [] if self.low(start - 1) in (",", "off") and start > i else self.one(  # "in a bowl, on the counter"
                start, _set("in|on|inside|from|at|of|on top of|table turn on")) + ([start] if self.low(i) in ("from", "off") else [])
            for j in self.one(start, (("between",),)):
                for a in self.maybe(j, _set("the|a|an")):
                    for ix in (self.places, self.things, self.marks):
                        for k in self.one(got[1], _set("and|and the|and a")) if (got := ix.at(self.toks, a)) else []:
                            for iy in (self.places, self.things, self.marks):
                                if got := iy.at(self.toks, k):
                                    yield self.words(i, got[1]), got[1]
            for j, indexes in [*((j, (self.places, self.things, self.marks)) for j in near + inside)]:
                for k in self.maybe(j, _set("the|a|an|its|my|our")):
                    while self.low(k) in _LOOKS and not any(ix.at(self.toks, k) for ix in indexes):
                        k += 1
                    for ix in indexes:
                        got = ix.at(self.toks, k)
                        if got:
                            yield self.words(i, got[1]), got[1]

    @_memo
    def adjectives(self, i: int) -> Iterable[tuple[Any, int]]:
        """(looks, states) before a name, as many as there are."""
        yield ((), ()), i
        ends: list[tuple[tuple, tuple, int]] = []
        if self.low(i) in _LOOKS:
            ends.append(((self.low(i),), (), i + 1))
        for words, relation in self.states:
            ends += [((), (relation,), j) for j in self.one(i, (words,))]
        for looks, states, j in ends:
            for k in {j, *self.one(j, _set(",|and|, and"))}:
                for (more, also), end in self.adjectives(k):
                    yield (looks + more, states + also), end

    @_memo
    def thing(self, i: int) -> Iterable[tuple[Any, int]]:
        for j in self.one(i, _set("it|them|that|this|these|those|both of them|them both|all of them|both|the two of them|they|"
                                  "the item|the items|the object|the objects")):
            yield _Ref(self.words(i, j), pronoun=True), j
        for j in self.one(i, _set("everything|all of the things|all the things|all things|every item|all items|"
                                  "all the items|all of it")):
            every = _Ref(self.words(i, j), tuple(self.v.things), "all")
            yield every, j
            for minus, k in self.spared(j):
                yield _with(every, minus=minus), k
        for j in self.one(i, _set("everything else|the rest|all the others|all the rest|the others|all the other things|all other things")):
            yield _Ref(self.words(i, j), tuple(self.v.things), "all", others=True), j
        starts: list[tuple[int, int | str | None, bool]] = [(j, None, False) for j in self.maybe(i, _set(
            "the|this|that|my|our|these|those"))]
        starts += [(j, None, True) for j in self.one(i, _set("a|an|another|some"))]
        starts += [(j, "both", False) for j in self.one(i, _set("both|both the|both of the|the pair of"))]
        starts += [(j, "all", False) for j in self.one(i, _set("all|all the|all of the|every|each|each of the"))]
        starts += [(j, 2, True) for j in self.one(i, _set("a pair of|a couple of|a couple"))]
        for j in self.maybe(i, _set("the|these|those|all")):
            number = _NUMBERS.get(self.low(j)) or (int(self.low(j)) if re.fullmatch(r"[1-9]", self.low(j)) else None)
            if number:
                starts.append((j + 1, number, True))
        for j, count, fresh in starts:
            for (looks, states), k in self.adjectives(j):
                got = self.things.at(self.toks, k)
                if got is None:
                    continue
                key, end = got
                if self.wide and all(p for _, _, p in self.things.rows[key]) and key in self.kinds:
                    continue  # "the bookings" are all of them, also the one that is only called "the bus"
                if self.wide and self.low(end) == "one":
                    end += 1
                fits, plural, extra = self.things.fits(key, looks)
                wanted = count if count is not None else "all" if plural else 1
                notes = tuple(f"the site does not record \"{w}\"" for w in extra)
                base = _Ref(self.words(i, end), fits, wanted, states, notes=notes, fresh=fresh)
                yield from self._after_thing(base, i, end, ())
                break_at = (words for words, _ in self.state_after)
                for m in self.one(end, tuple(break_at)):
                    relation = next(r for w, r in self.state_after if w == tuple(t.low for t in self.toks[end:m]))
                    yield from self._after_thing(_Ref(self.words(i, m), fits, wanted, (*states, relation), notes=notes,
                                                      fresh=fresh), i, m, ())
        for j in self.maybe(i, _set("the|all|all the|all of the|every|each|my|our|both|both the")):
            for words, members in self.kinds.items():
                for end in self.one(j, (words,)):
                    yield from self._after_thing(_Ref(self.words(i, end), members, "all" if words[-1].endswith("s") or self.low(i) in (
                        "every", "each") else 1), i, end, ())
        if self.wide:
            yield from self.wide_thing(i)
        for j in self.one(i, _set("only|nothing but|just")):
            for ref, end in self.thing(j):
                yield _with(ref, only=True), end
        yield from self.numbered(i)

    def wide_thing(self, i: int) -> Iterable[tuple[_Ref, int]]:
        for j in self.one(i, _set("the former|the former one|the first one|the latter|the latter one|the second one|the other|the other one")):
            word = self.low(i + 1)
            yield _Ref(self.words(i, j), which={"first": "former", "second": "latter"}.get(word, word)), j
        for j in self.maybe(i, _set("the|this|that|my|our|both the|both")):
            for n in range(6, 0, -1):  # the longest part of a name
                key = tuple(t.low for t in self.toks[j:j + n])
                if len(key) == n and key in self.short and not self.things.at(self.toks, j):
                    for end in self.maybe(j + n, _set("one|ones")):
                        if end > j + n or key[-1] not in _LOOKS:
                            yield from self._after_thing(_Ref(self.words(i, end), self.short[key], short=True), i, end, ())
                    break
        for j in self.maybe(i, _set("all|the|both|all the|all of the|these")):  # "all three groups", and what they are
            number = _NUMBERS.get(self.low(j), 0)
            at = j + 1 if number else j
            for members, k in [(m, e) for w, m in self.kinds.items() for e in self.one(at, (w,))]:
                if number and number != len(members):
                    continue
                if number:
                    yield from self._after_thing(_Ref(self.words(i, k), members, "all"), i, k, ())
                for m in self.maybe(k, _set("one by one|one at a time|one after the other|one after another|in this order|in that order|in order|, please")):
                    for c in self.one(m, _set(":|-|,")) if self.low(m) != "," or number else []:
                        for refs, end in self.things_list(c):
                            named = [tuple(f for f in r.fits if f in members) for r in refs]
                            if len(refs) < 2 or any(len(f) != 1 or r.pronoun or r.notes or r.minus for f, r in zip(named, refs, strict=True)) \
                                    or len(set(named)) < len(named) or number and len(named) != number:
                                continue
                            ref = _Ref(self.words(i, end), tuple(f[0] for f in named), "all", counted=True, ordered=m > k and self.low(k) != ",")
                            for last in self.maybe(end, _set("-")):
                                yield ref, last

    @_memo
    def spared(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "everything except the crate" """
        for j in self.one(i, _set("except|except for|, except|, except for|but|other than|apart from|excluding|besides|"
                                  "with the exception of|, with the exception of|, other than|, apart from|, excluding|, besides|, but" + (
                                      "|save for|, save for|bar|leaving out|, leaving out|minus|aside from|, aside from|not counting|, not counting" if self.wide else ""))):
            yield from self.things_list(j)

    def _after_thing(self, ref: _Ref, i: int, j: int, _: tuple) -> Iterable[tuple[_Ref, int]]:
        yield ref, j
        if ref.count == "all":
            for minus, k in self.spared(j):
                yield _with(ref, minus=minus), k
        for text, k in self.described(j):
            if self.low(j) != "of":  # "a box of keys" says what is in it
                noted = _with(ref, notes=(*ref.notes, f'passed over "{text}"'))
                if re.match(r"(in|on|inside|on top of) ", text) and self.inside_movable(j, k):
                    noted = _with(noted, carried=text)
                yield noted, k
                for more, m in self.described(k):  # "from the sink by the window"
                    yield _with(noted, notes=(*noted.notes, f'passed over "{more}"')), m
        if self.v.inside and self.v.containers & set(ref.fits):
            for held, k in self.holding(j):
                yield _with(ref, holds=(held,), phrase=self.words(i, k)), k

    def inside_movable(self, i: int, j: int) -> bool:
        """Do the words i to j end in the name of something that can itself be moved?"""
        return any((got := self.things.at(self.toks, k)) and got[1] == j for k in range(i, j))

    @_memo
    def holding(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "with a knife in it" """
        for j in self.one(i, _set("with|containing|, containing|holding|, with|that has|that contains|full of|which has|that is holding")):
            for held, k in self.thing(j):
                if held.pronoun or held.holds:
                    continue
                for end in self.maybe(k, _set("in it|inside|inside it|inside of it|in|on it|in them|on top|on top of it|within|in side")):
                    yield held, end

    def numbered(self, i: int) -> Iterable[tuple[_Ref, int]]:
        """ "parcels 1 and 2" """
        for j in self.maybe(i, (("the",),)):
            for key in {k[:-1] for k in self.things.rows if len(k) > 1 and (k[-1].isdigit() or len(k[-1]) == 1)}:
                heads = [(*key[:-1], p) for p in _plural(key[-1])]
                for k in self.one(j, heads):
                    found: list[str] = []
                    while (*key, self.low(k)) in self.things.rows:
                        found += [o for o, _, _ in self.things.rows[(*key, self.low(k))]]
                        end = k + 1
                        k = max(self.one(end, _set(",|and|, and|&")), default=len(self.toks))
                    if len(found) > 1:
                        yield _Ref(self.words(i, end), tuple(dict.fromkeys(found)), "all", counted=True), end

    @_memo
    def things_list(self, i: int) -> Iterable[tuple[Any, int]]:
        for ref, j in self.thing(i):
            yield (ref,), j
            if ref.notes and re.match(r'passed over "(in|on|at|inside) ', ref.notes[-1]):
                continue  # "put A in X and B in Y" is two moves, not a list of things to go to Y
            for k in self.one(j, _set("and|,|, and|&|plus|as well as|along with|together with")):
                for rest, end in self.things_list(k):
                    yield (ref, *rest), end

    @_memo
    def place(self, i: int) -> Iterable[tuple[Any, int]]:
        for j in self.one(i, _set("there|that place|the same place|over there")):
            yield _Ref(self.words(i, j), pronoun=True), j
        yield from self.remembered(i)
        for j in self.maybe(i, _set("the|a|an|my|our|that|this|its|one of the|any")):
            for j2 in self.maybe(j, _PARTS):
                for j3 in self.maybe(j2, _set("the|a|an")) if j2 > j else [j2]:
                    for (looks, states), k in self.adjectives(j3):
                        got = self.places.at(self.toks, k)
                        if got is None or states:
                            continue
                        key, end = got
                        fits, _, extra = self.places.fits(key, looks)
                        ref = _Ref(self.words(k, end), fits,
                                   notes=tuple(f"the site does not record \"{w}\"" for w in extra))
                        yield ref, end
                        for text, m in self.described(end):
                            yield _with(ref, notes=(*ref.notes, f'passed over "{text}"')), m
        if self.v.inside:
            for ref, j in self.thing(i):
                if self.v.containers & set(ref.fits) and not ref.holds and ref.count == 1:
                    yield _with(ref, fits=tuple(f for f in ref.fits if f in self.v.containers)), j

    @_memo
    def destination(self, i: int) -> Iterable[tuple[Any, int]]:
        """A preposition and a place, or a word that needs none ("there", "wherever Ann works")."""
        for j in self.one(i, _PREP):
            yield from self.place(j)
        for ref, j in self.place(i):
            if ref.pronoun or self.low(i) in ("wherever", "where"):
                yield ref, j

    # -- clauses
    @_memo
    def clause(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        for start in self.polite(i):
            first = (_Clause("first"),) if {"first", "firstly"} & {t.low for t in self.toks[i:start]} else ()
            for only, at in [((), start), *(((_Clause("only"),), j) for j in self.one(start, (("only",),)))]:
                for value, j in [*self.moves(at, form), *self.others(at, form), *self.acts(at, form)]:
                    if only and value[0].kind == "rules":  # "only if it is allowed" says no more than "if it is allowed"
                        continue
                    for end in self.ending(j):
                        also: tuple[_Clause, ...] = (_Clause("also"),) if {"too", "also"} & {t.low for t in self.toks[i:end]} else ()
                        if any(self.one(k, _ANYWAY) for k in (*range(i, at), *range(j, end))):  # whatever the condition says
                            also += (_Clause("anyway"),)
                        yield first + only + also + value, end

    def polite(self, i: int) -> list[int]:
        out, todo = [], [i]
        while todo:
            j = todo.pop()
            if j not in out:
                out.append(j)
                todo += [*self.one(j, _START), *self.one(j, _ANYWAY)]
                if j > i:
                    todo += self.one(j, _set(",|!|."))
        return out

    def ending(self, i: int) -> list[int]:
        out, todo = [], [i]
        while todo:
            j = todo.pop()
            if j not in out:
                out.append(j)
                todo += [k for comma in self.maybe(j, _set(",|.|!|?|-")) for k in self.one(comma, _END)]
                todo += [k for comma in self.maybe(j, _set(",")) for k in self.one(comma, _ANYWAY)]
        return out

    @_memo
    def moves(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        """One or more moves with the same verb, as a tuple of clauses."""
        for j in self.verb(i, _VERBS, form):
            for k in self.maybe(j, _PARTICLES):
                for m, end in self.placed(k):
                    yield m, end
                # "pick it up and put in the sink"
                for place, end in self.destination(k):
                    yield (_Clause("move", (_Ref("them", pronoun=True),), place),), end
        for place, verbs in self.v.place_verbs.items():
            for wording in verbs:
                first, *rest = wording.split()
                forms = {"base": first, "ing": _VERBS.get(first, (first + "ing",))[0], "done": first + "ed"}
                if self.low(i) != forms[form]:
                    continue
                target = _Ref(place, (place,))
                for j in self.one(i + 1, (tuple(rest),)) if rest else [i + 1]:
                    yield (_Clause("move", (_Ref("them", pronoun=True),), target),), j
                    for things, k in self.things_list(j):
                        yield (_Clause("move", things, target),), k
                        for where, end in self.destination(k):
                            yield (_Clause("move", things, where),), end
                for things, j in self.things_list(i + 1) if rest else []:
                    for k in self.one(j, (tuple(rest),)):
                        yield (_Clause("move", things, target),), k
        if form == "base":
            yield from self.wishes(i)

    @_memo
    def placed(self, i: int) -> Iterable[tuple[Any, int]]:
        """things, place, and further "things place" pairs that share the verb"""
        for things, j in self.things_list(i):
            for k in [*self.maybe(j, _PARTICLES), *(self.one(j, _set(",")) if things[-1].holds else [])]:
                for place, m in self.destination(k):
                    held: list[tuple[tuple[_Ref, ...], int]] = [((), m)]
                    if self.v.inside and len(things) == 1 and self.v.containers & set(things[0].fits):
                        held += [((h,), e) for h, e in self.holding(m)]
                    for holds, end in held:
                        whole = (_with(things[0], holds=things[0].holds + holds), *things[1:]) if holds else things
                        first = _Clause("move", whole, place)
                        yield (first,), end
                        for mark, n in self.joins(end, _set("and|, and|,|then|, then|and then|, and then")):
                            for rest, last in self.placed(n):
                                yield (first, *mark, *rest), last

    @_memo
    def wishes(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "I need the box in York", "the box should go to York", "York is where the box belongs" """
        passive = _set("|".join(v[1] for v in _VERBS.values()))
        wants, sure = self.one(i, _WANT), self.one(i, _SURE)
        for start in {i, *wants}:
            for things, j in self.things_list(start):
                links = [(m, True) for k in self.one(j, _MUST) for g in self.maybe(k, _GOES)
                         for m in {g, *(p for p in self.one(g, passive) if g > k)}]
                links += [(k, True) for k in self.one(j, _set("goes|go|belongs|belong"))]
                if start in wants:
                    links += [(j, True)] + [(k, True) for t in self.maybe(j, _set("to be")) for k in self.one(t, passive)]
                    links += [(k, True) for k in self.one(j, _set("to be|to go|to end up|over"))]
                if start in sure:
                    links += [(m, True) for k in self.one(j, _set("is|are|gets|get|ends up|end up"))
                              for m in self.maybe(k, passive)]
                if start == i and self.one(j, _set("to|into")):
                    links.append((j, False))
                for k, _ in links:
                    for m in self.maybe(k, _PARTICLES):
                        for place, end in self.destination(m):
                            first = _Clause("move", things, place)
                            yield (first,), end
                            for mark, n in self.joins(end, _set("and|, and|,|then|, then")):
                                for rest, last in [*self.wishes(n), *(self.linked(n) if start in wants else [])]:
                                    if rest[0].kind == "move":
                                        yield (first, *mark, *rest), last
        for place, j in self.place(i):
            for k in self.one(j, _set("is where")):
                for things, m in self.things_list(k):
                    for n in self.one(m, _set("should go|goes|go|belongs|belong|needs to go|need to go|should be|"
                                              "needs to be|has to go|must go|ought to go|should end up")):
                        yield (_Clause("move", things, place),), n
        for place, j in self.destination(i):  # "in York, put the box"
            for k in self.maybe(j, _set(",")):
                for m in self.verb(k, _VERBS, "base"):
                    for things, end in self.things_list(m):
                        yield (_Clause("move", things, place),), end

    @_memo
    def linked(self, i: int) -> Iterable[tuple[Any, int]]:
        """The second half of "I want A moved to Oxford and B moved to Leeds"."""
        for things, j in self.things_list(i):
            for k in self.maybe(j, _set("|".join(v[1] for v in _VERBS.values()))):
                for place, end in self.destination(k):
                    yield (_Clause("move", things, place),), end

    @_memo
    def others(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        for j in self.verb(i, _GET, form) if self.v.places or self.v.containers else []:
            for k in self.maybe(j, _set("up|out")):
                for things, m in self.things_list(k):
                    for end in self.maybe(m, _set("up")):
                        yield (_Clause("get", things),), end
        for j in self.one(i, _set("find out|look up|check|work out|see|figure out|find")) if form == "base" else []:
            for ref, end in self.remembered(j):
                yield (_Clause("there", place=ref),), end
        for state in self.v.states:
            for wording in state.verbs:
                first, *rest = wording.split()
                forms = {"base": first, "ing": re.sub(r"e$", "", first) + "ing", "done": re.sub(r"e$", "", first) + "ed"}
                if self.low(i) != forms[form]:
                    continue
                for j in self.one(i + 1, (tuple(rest),)) if rest else [i + 1]:
                    for things, k in [*self.things_list(j), ((_Ref("them", pronoun=True),), j)]:
                        for m in self.maybe(k, (tuple(rest),)) if rest else [k]:
                            did = _Clause("state", things, text=state.relation)
                            if m > i + 1 or things[0].pronoun:
                                yield (did,), m
                            for where, end in [e for p in self.one(m, _set("in|with|inside|using|on|under|at|by using"))
                                               for e in self.place(p)]:
                                if set(where.fits) & set(state.where):
                                    yield (did,), end
                    for mark, k in self.joins(j, _set("and|,|, and|and then|then|, then")):  # "wash and dry the mug"
                        for value, end in [*self.moves(k, form), *self.others(k, form)]:
                            first, *more = value
                            if first.things and not any(t.pronoun for t in first.things):
                                same = _Clause(first.kind, (_Ref("them", pronoun=True),), first.place, first.text)
                                yield (_Clause("state", first.things, text=state.relation), *mark, same, *more), end
        if form == "base":
            if self.v.messages:
                yield from self.messages(i)
            yield from self.conditions(i)
            yield from self.bans(i)
            yield from self.overall(i)
            yield from self.relations(i)
            yield from self.looks(i)
            if self.wide:
                yield from self.remarks(i)
            for j in [e for k in self.maybe(i, _set("i need|i want|do|we need|please do|get|i would like")) for e in self.one(k, _set(
                    "both|all of it|both of them|all of them|all three|all of this|both of these|it all|both things|everything|all of these|both jobs|all of that"))]:
                for end in self.maybe(j, _set("done|must be done|have to be done|need to be done|should be done|to be done|finished|to happen|are needed|"
                                              "need doing|has to be done|must happen|have to happen|need to happen")):
                    if end > i + 1:
                        yield (_Clause("both"),), end

    @_memo
    def time(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "when it's done": the message always comes last, so this changes nothing."""
        for j in self.one(i, _set("when|once|after|as soon as|after that|whenever")):
            for k in self.maybe(j, _DONE_WHAT):
                for m in self.maybe(k, _set("is|are|has|have|has been|have been|is all|are all|have all")):
                    for end in self.one(m, _DONE):
                        if self.low(end) not in ("is", "are"):  # "whenever there are more than five"
                            yield None, end
        for j in self.one(i, _set("afterwards|afterward|after|at the end|when done|at the very end|when finished")):
            yield None, j

    @_memo
    def messages(self, i: int) -> Iterable[tuple[Any, int]]:
        for value, j in self._message(i):
            yield value, j
            for _, end in self.time(j):
                yield value, end

    def _message(self, i: int) -> Iterable[tuple[tuple[_Clause, ...], int]]:
        heads: list[tuple[int, bool]] = []  # (position, whether more must follow)
        for j in self.one(i, _TELL):
            for k in self.one(j, self.audience):
                if self.low(i) == "let":
                    heads += [(m, False) for m in self.one(k, _set("know|know about it"))]
                else:
                    heads.append((k, False))
        for j in self.one(i, _NOTE):
            heads.append((j, False))
            heads += [(k, False) for m in self.one(j, _set("to|for|with")) for k in self.one(m, self.audience)]
        for j in self.one(i, _GIVE):
            for k in self.one(j, self.audience):
                heads += [(m, False) for m in self.one(k, _A_NOTE)]
        for j in self.one(i, _set("send|say|post|write|message|text")):
            if j < len(self.toks) and self.toks[j].quote:
                quoted = (_Clause("message", text=self.toks[j].raw),)
                yield quoted, j + 1
                for m in self.one(j + 1, (("to",),)):
                    for k in self.one(m, self.audience):
                        yield quoted, k
        for j, _ in heads:
            yield (_Clause("message", text=DEFAULT_MESSAGE),), j
            for k in self.maybe(j, _set("that|saying|saying that|to say|to say that|:|, saying|with|that says")):
                if k < len(self.toks) and self.toks[k].quote:
                    yield (_Clause("message", text=self.toks[k].raw),), k + 1
                for m in self.one(k, _DONE_WHAT):  # "it is done" says no more than the usual message
                    for n in self.one(m, _set("is|are|has been|have been|is all|are all")):
                        for end in self.one(n, _DONE):
                            words = self.words(k, end) if self.low(k) in ("the", "everything") else DEFAULT_MESSAGE
                            yield (_Clause("message", text=words),), end
                if k > j and k < len(self.toks) and not self.toks[k].quote and self.low(k) not in ("it", "that", "this"):
                    end = k
                    while end < len(self.toks) and (self.low(end) not in {"and", "then", "when", "once", "after", "but",
                                                                          "if", "unless"}) \
                            and self.toks[end].low not in set(",.;!?\""):
                        end += 1
                    if end > k:
                        yield (_Clause("message", text=self.words(k, end)),), end

    @_memo
    def conditions(self, i: int) -> Iterable[tuple[Any, int]]:
        said = _Clause("rules")
        it = _set("it|that|this|to do so|to|so|it to happen|the move")
        for start in self.maybe(i, _set("but|and|check first and")):
            for j in self.one(start, _set("if|only if|as long as|so long as|provided|provided that|providing|assuming|"
                                          "check that|check whether|check if|make sure|make sure that|only when")):
                for k in self.one(j, _set("it|that|this|doing so|the move")):
                    for m in self.one(k, (("is",),)):
                        for end in self.one(m, _ALLOWED):
                            yield (said,), end
                for k in self.one(j, _RULES):
                    for m in self.one(k, _set("allow|permit|allows|permits|say so|say it is ok|says so")):
                        for end in self.maybe(m, it):
                            yield (said,), end
                for end in self.one(j, _set("allowed|permitted")):
                    yield (said,), end
            for j in self.one(start, _set("check|consult|look at|follow|respect")):
                for k in self.one(j, _RULES):
                    yield (said,), k
                    for end in self.one(k, _set("first|beforehand|before you start")):
                        yield (said,), end

    # -- acts of the site
    @_memo
    def acts(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        for words, verb in self.act_verbs[form]:
            for j in self.one(i, (words, words[:1])):
                late = words[1:] if j == i + 1 and len(words) > 1 else ()  # "back the database up"
                objects: list[tuple[tuple[_Ref, ...], int]] = [*self.things_list(j), ((), j)]
                for things, k in objects:
                    for m in self.one(k, (late,)) if late else [k]:
                        if late and not things:
                            continue
                        for means, end in self.by_means(m):
                            value = (_Clause("act", things, means, verb), *((_Clause("order"),) if any(t.ordered for t in things) else ()))
                            yield value, end
                            for n in self.one(end, _set(", then|then|and then|, and then|followed by|, followed by|and after that|, and after that")) if (
                                    self.wide and things) else []:  # "run the coarse one, then the fine one"
                                for more, last in self.things_list(n):
                                    if not any(t.pronoun for t in more):
                                        yield (*value, _THEN, _Clause("act", more, text=verb)), last
        if form != "base":
            for name, wordings in self.v.outcomes.items():
                for end in self.one(i, {f for w in wordings for f in _form(w, form)}):
                    yield (_Clause("outcome", text=name),), end
            return
        for name, wordings in self.v.outcomes.items():
            for start in {i, *self.one(i, _WANT)}:
                for j in self.one(start, _set("|".join(w.lower() for w in wordings))):
                    for means, end in self.by_means(j):
                        yield (_Clause("outcome", place=means, text=name),), end
        for start in {i, *self.one(i, _WANT)}:  # "the server should be restarted", "make sure the server is restarted"
            for things, j in self.things_list(start):
                links = [m for k in self.one(j, _MUST) for m in self.one(k, _set("be|get"))]
                if start > i:
                    links += [j, *self.one(j, _set("is|are|gets|get|to be|has been|have been"))]
                for k in links:
                    for words, verb in self.act_verbs["done"]:
                        for m in self.one(k, (words,)):
                            for means, end in self.by_means(m):
                                yield (_Clause("act", things, means, verb),), end
                                for n in self.one(end, _set("and|, and|,")) if self.wide and start > i else []:
                                    for more, last in self.want_more(n):
                                        yield (_Clause("act", things, means, verb), *more), last
                for k in self.one(j, _set("needs|need|wants|could do with")) if self.wide else []:  # "the bug needs fixing"
                    for words, verb in self.act_verbs["ing"]:
                        for m in self.one(k, (words,)):
                            yield (_Clause("act", things, text=verb),), m

    def want_more(self, i: int) -> Iterable[tuple[tuple[_Clause, ...], int]]:
        """The second half of "I want the album copied and the trash emptied"."""
        for things, j in self.things_list(i):
            for words, verb in self.act_verbs["done"]:
                for k in self.one(j, (words,)):
                    yield (_Clause("act", things, text=verb),), k
                    for n in self.one(k, _set("and|, and|,")):
                        for more, end in self.want_more(n):
                            yield (_Clause("act", things, text=verb), *more), end

    @_memo
    def by_means(self, i: int) -> Iterable[tuple[Any, int]]:
        """Nothing, or "by email", "with the printer"."""
        yield _Ref(""), i
        for j in self.one(i, _set("by|via|with|using|through|over|by using|by means of|on|from|in|with the help of")):
            yield from self.means(j)

    @_memo
    def means(self, i: int) -> Iterable[tuple[Any, int]]:
        for j in self.maybe(i, _set("the|a|an|any|our")):
            for name in sorted({_bare(m) for a in self.v.acts for m in a.means}):
                for end in self.one(j, (tuple(name.split()),)):
                    yield _Ref(name, (name,)), end

    # -- work that is spoken about
    @_memo
    def ref(self, i: int) -> Iterable[tuple[Any, int]]:
        """Work named without asking for it: "the guide", "the backup", "sorting the loans", "the shop is deployed"."""
        for form in ("ing", "base"):
            starts = [i] if form == "ing" else self.one(i, _set("you|we"))
            for j in starts:
                for value, end in [*self.acts(j, form), *self.moves(j, form), *self.others(j, form)]:
                    if all(c.kind in ("move", "act", "state", "outcome") for c in value):
                        yield value, end
        for things, j in self.things_list(i):
            if not any(t.pronoun for t in things):
                yield (_Clause("about", things),), j
            for k in self.one(j, _set("is|are|has been|have been|gets|get|is being|was|were" + (
                    "|is to be|are to be|must be|has to be|have to be|should be|needs to be|need to be|will be|being" if self.wide else ""))):
                for words, verb in self.act_verbs["done"]:
                    for end in self.one(k, (words, words[:1]) if self.wide else (words,)):  # "write it down": "is written"
                        yield (_Clause("act", things, text=verb),), end
                for words, verb in self.act_verbs["base"] if self.wide else ():  # "until the trash is empty"
                    for end in self.one(k, (words,) if words in (("empty",), ("clean",), ("open",), ("complete",), ("dry",), ("cool",), ("warm",)) else ()):
                        yield (_Clause("act", things, text=verb),), end
        for j in self.maybe(i, _set("the|that|this|a|an|your|our")):
            for words, verb in self.nouns():
                for k in self.one(j, (words,)):
                    yield (_Clause("about", text=verb),), k
                    for m in self.one(k, _set("of|for|on")):
                        for things, end in self.things_list(m):
                            yield (_Clause("about", things, text=verb),), end
            for ref, k in self.thing(j):
                for words, verb in self.nouns() if not ref.pronoun else ():
                    for end in self.one(k, (words, ("'s", *words))):
                        yield (_Clause("about", (ref,), text=verb),), end
        for what in self.one(i, _set("the last step|the last one|the last bit|the last part")):
            yield (_Clause("about", text="\0last"),), what

    def nouns(self) -> list[tuple[tuple[str, ...], str]]:
        out = []
        for verb in sorted({v.lower() for a in self.v.acts for v in a.verbs}):
            words = verb.split()
            forms = {("".join(words),), tuple(words), *_form(verb, "ing"), *((w,) for w in (words[0] + "ment", words[0] + "al") if len(words) == 1),
                     *((re.sub(r"e$", "", words[0]) + end,) for end in ("ion", "ation", "ition") if len(words) == 1)}
            if self.wide and len(words) == 1:  # "registration", "the scores", "the analysis"
                forms |= {(w,) for w in _plural(words[0])} | {(re.sub(r"er$", "r", words[0]) + "ation",), (re.sub(r"y$", "", words[0]) + "ication",),
                                                             (re.sub(r"yse$|yze$", "ysis", words[0]),), (re.sub(r"ize$|ise$", "isation", words[0]),),
                                                             (re.sub(r"ize$|ise$", "ization", words[0]),), (re.sub(r"e$", "", words[0]) + "ure",)}
            out += [(f, verb) for f in sorted(forms)]
        return out

    @_memo
    def refs_list(self, i: int) -> Iterable[tuple[Any, int]]:
        for ref, j in self.ref(i):
            yield ref, j
            for k in self.one(j, _set("and|, and")):
                for more, end in self.refs_list(k):
                    yield (*ref, *more), end

    @_memo
    def relations(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "The guide has to be done by noon", "the backup comes first", "the loans before the fines" """
        def about(op: str, *refs: tuple[_Clause, ...], **kw: Any) -> tuple[_Clause, ...]:
            return (_Clause("relation", text=op, refs=refs, **kw),)
        subjects = list(self.refs_list(i))
        for ref, j in subjects:
            for c in self.maybe(j, _set(",")):
                for d in self.due_for(c):
                    for said, end in self.times(d):
                        yield tuple(_Clause("relation", text="time", refs=(ref,), said=replace(x, mode="by") if x.mode == "on" and d > c else x)
                                    for x in said), end
                    for said, end in self.until(d, "by") if self.low(d - 1) in ("than", "past") else ():
                        yield (_Clause("relation", text="time", refs=(ref,), said=said),), end
            for value, end in self.wide_relations(j, lambda op, *refs, subject=ref: about(op, *(r or subject for r in refs))) if self.wide and self.low(j) == "with" else []:
                yield value, end
            for m in self.one(j, _COMES):
                for end in self.one(m, _set("come second|comes second|goes second|go second|is second")) if self.wide else []:
                    yield about("second", ref), end
                for k in self.one(m, _set("precede|precedes")) if self.wide else []:
                    for other, end in self.refs_list(k):
                        yield about("before", ref, other), end
                for h in self.one(m, _HAPPEN + _set("being") if self.wide else _HAPPEN):
                    for end in self.one(h, self.first):
                        yield about("first", ref), end
                    for end in self.one(h, self.last):
                        yield about("last", ref), end
                    for op, table in (("before", _set("before|ahead of|prior to|earlier than|in advance of")),
                                      ("after", _set("after|only after|once|only once|when|not until|not before|later than|until after"))):
                        for k in self.one(h, table):
                            for other, end in self.refs_list(k):
                                yield about(op, ref, other), end
                                for e in self.one(end, _DONE_NOW):
                                    yield about(op, ref, other), e
                for w in self.one(m, _set("wait until|wait until after|wait for|waits for|wait till|not come before|not happen before|not start until|not start before|"
                                          "not be done before|not be done until|not begin until|follow|not come until|not go before")):
                    for other, end in self.refs_list(w):
                        for e in self.maybe(end, _DONE_NOW):
                            yield about("after", ref, other), e
        for table, op in ((_set("start with|start by|start off with|start off by|begin with|begin by|kick off with|starting with|beginning with|starting by|starting off with"), "first"),
                          (_set("end with|end by|finish with|finish by|finish off with|ending with|finishing with|ending by|finishing by|finishing off with|finish up with|finishing up with|"
                                "wrap up with|wrapping up with|end on|conclude with|close with"), "last")):
            for j in self.one(i, table):
                for ref, end in self.refs_list(j):
                    yield about(op, ref), end
        for j in self.one(i, _set("leave|save|keep|do|hold|put|take|leaving|saving|keeping|doing|with|and with|deal with|get|see to|handle|tackle|have")):
            for ref, k in self.refs_list(j):
                for end in self.one(k, self.first):
                    yield about("first", ref), end
                for end in self.one(k, self.last):
                    yield about("last", ref), end
                for op, table in (("before", _set("before|ahead of")), ("after", _set("after|only after"))):
                    for m in self.one(k, table):
                        for other, end in self.refs_list(m):
                            yield about(op, ref, other), end
        for j in self.one(i, _set("i would like|we would like|i want|we want|i need|we need")) if self.wide else []:  # "I need the fine run and the coarse run"
            for ref, end in self.refs_list(j):
                if all(c.kind == "about" and c.text and c.things for c in ref):
                    yield tuple(_Clause("act", c.things, text=c.text) for c in ref), end
        for j in self.one(i, _set("have|get|finish|i need|we need|i want|we want|i would like|be done with|complete|with|make sure|please have|i must have|"
                                  "make sure that|see to it that|be finished with|do" + ("|making sure|making sure that|ensure|ensuring|ensuring that|and have|having|i must have|"
                                                                                         "we would like|please get" if self.wide else ""))):
            for ref, k in self.refs_list(j):
                for d in self.due_for(k):
                    for said, end in self.times(d):
                        yield tuple(_Clause("relation", text="time", refs=(ref,), said=replace(x, mode="by") if self.wide and x.mode == "on" else x)
                                    for x in said), end
        if self.wide:
            yield from self.wide_relations(i, about)
        for j in self.one(i, _set("the deadline for|the time limit for|the cut off for")):
            for ref, k in self.refs_list(j):
                for d in self.one(k, _set("is")):
                    for said, end in self.times(d):
                        yield tuple(_Clause("relation", text="time", refs=(ref,), said=replace(x, mode="by") if x.mode == "on" else x) for x in said), end
                    for said, end in self.until(d, "by"):
                        yield (_Clause("relation", text="time", refs=(ref,), said=said),), end

    def due_for(self, i: int) -> list[int]:
        """ "must be ready", also "must be ready for the meeting (at ten)"."""
        out = self.one(i, self.due)
        for j in [k for d in out if d > i and self.wide for k in self.one(d, _set("for the|for my|for our|for a|for her|for his|for their|when the"))]:
            out += [n for n in range(j + 1, j + 5) if self.low(n) in ("at", "by", "before", "tomorrow", "today") and all(
                re.fullmatch(r"[a-z]+|-", self.low(k)) and self.low(k) not in ("and", "or", "not", "but") for k in range(j, n))]
        return out

    def wide_relations(self, i: int, about: Callable[..., tuple[_Clause, ...]]) -> Iterable[tuple[Any, int]]:
        for j in self.one(i, _set("hold off on|hold off with|hold off|wait with|leave|leaving|hold|holding|save|saving|keep|keeping|postpone|delay|do not start on")):
            for ref, k in self.refs_list(j):  # "leaving the codebook until the scoring is out of the way"
                for m in self.one(k, _set("until|till|until after|for after")):
                    for other, n in self.refs_list(m):
                        for end in self.maybe(n, (*_DONE_NOW, *_set("is there|are there|is in|is in place"))):
                            yield about("after", ref, other), end
        for j in self.one(i, _set("do that|do it|do this|do that one|do so|that one|that")):  # "lock it, but do that before the totals are done"
            for op, words in (("before", "before|ahead of"), ("after", "after|only after|only once|once")):
                for k in self.one(j, _set(words)):
                    for other, n in self.refs_list(k):
                        for end in self.maybe(n, _DONE_NOW):
                            yield about(op, (), other), end
        for j in self.one(i, _set("with")):  # "with the run behind you"
            for ref, k in self.refs_list(j):
                for end in self.one(k, _set("behind you|out of the way|already done|already finished|done|finished")):
                    yield about("after", (), ref), end
        subject = i + 1 if self.low(i) in _WHO else i  # "the board needs the scores by noon"
        ends = [subject] if subject > i else [i + n for n in (2, 3)] if self.low(i) in _SUBJECT else [i + 1] if i < len(self.toks) and self.toks[i].raw[:1].isupper() else []
        for j in ends:
            for k in self.one(j, _NEEDS):
                for ref, m in self.refs_list(k):
                    for d in self.maybe(m, self.due):
                        for said, end in self.times(d):
                            yield tuple(_Clause("relation", text="time", refs=(ref,), said=replace(x, mode="by") if x.mode == "on" else x) for x in said), end

    @_memo
    def remarks(self, i: int) -> Iterable[tuple[Any, int]]:
        """What is said about the work as a whole: "both are yours", "swap the last two", "the rest can follow"."""
        for end in self.one(i, _BOTH_YOURS):
            yield (_Clause("both"),), end
        for ref, j in self.ref(i):
            for end in self.one(j, _YOURS):
                yield (*ref, _Clause("both")) if ref[0].kind == "act" else (_Clause("both"),), end
        for end in self.one(i, _NO_RUSH):
            yield (_Clause("loose", text="other"),), end
        for j in self.maybe(i, _ACTUALLY):
            for end in self.one(j, _REVERSED):
                yield (_Clause("reversed"),), end
            for end in self.one(j, _SWAPPED):
                yield (_Clause("swapped"),), end
            for end in self.one(j, _KEEP_ORDER):
                yield (_Clause("order"),), end

    def until(self, i: int, mode: str) -> list[tuple[Spoken, int]]:
        """A bare time ("5 pm"), read as if ``mode`` stood before it."""
        text = " ".join([mode, *(t.low for t in self.toks[i:i + 12])])
        found = [f for f in spoken(text) if f[0].mode == {"from": "from", "by": "by", "within": "within"}[mode]]
        return [(said, i + n - 1) for said, n in found if n == max(k for _, k in found)]

    @_memo
    def looks(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "Look at the test result", "check whether the tests passed": what the next "if" is about."""
        for j in self.one(i, _set("look at|check|read|see|look up|have a look at|take a look at|find out|consult|check on|look over|go and look at|get")):
            for d in self.maybe(j, _set("the|its|our|your|what the|what")):
                for names, k in [g for g in self.gauge_name(d) if tuple(t.low for t in self.toks[d:g[1]]) in self.said_gauges]:
                    for end in self.maybe(k, _set("says|shows|is|reads|say|show|are")):
                        yield (_Clause("look", text=names[0]),) if len(names) == 1 else (_Clause("look"),), end
            for k in self.one(j, _set("whether|if")):
                for checks, end in self.tests(k):
                    yield (_Clause("look", when=checks),), end

    # -- times and conditions
    @_memo
    def times(self, i: int) -> Iterable[tuple[Any, int]]:
        def longest(text: str) -> list[tuple[Spoken, int]]:
            found = spoken(text)
            return [max(found, key=lambda f: f[1])] if found else []
        if self.low(i) == "between":
            for said, n in longest(" ".join(["from", *(t.low for t in self.toks[i + 1:i + 12])])):
                j = i + n
                if self.low(j) == "and":
                    for upto, m in longest(" ".join(["by", *(t.low for t in self.toks[j + 1:j + 12])])):
                        yield (said, upto), j + m
        for said, n in longest(" ".join(t.low for t in self.toks[i:i + 14])):
            yield (said,), i + n

    @_memo
    def tests(self, i: int) -> Iterable[tuple[Any, int]]:
        """What can be checked, as raw checks: (kind, what, value, holds)."""
        for check, j in self.test(i):
            yield (check,), j
            for k in self.one(j, _set("and|, and|and that|and if|and also")):
                for more, end in self.tests(k):
                    yield (check, *more), end

    @_memo
    def test(self, i: int) -> Iterable[tuple[Any, int]]:
        still = _set("still|already|currently|now|all|both")
        for ref, j in self.thing(i):
            for k in self.one(j, _set("is|are|has arrived|have arrived|has been moved|have been moved|has been delivered|have been delivered|"
                                      "arrives|arrive|gets|get|has gotten|goes")):
                for m in self.maybe(k, still):
                    for n, holds in [(m, True), *((x, False) for x in self.one(m, (("not",),)))]:
                        for n2 in self.maybe(n, still):
                            for place, end in self.destination(n2):
                                yield ("at", ref, place, holds), end
                            for words, relation in self.states:
                                for end in self.one(n2, (words,)):
                                    yield ("state", ref, relation, holds), end
            for k in self.one(j, _set("reaches|reach|has reached|have reached")):
                for place, end in self.place(k):
                    yield ("at", ref, place, True), end
            for k, holds in [*((x, True) for x in self.one(j, _set("has been|have been|is|are"))),
                             *((x, False) for x in self.one(j, _set("has not been|have not been|is not|are not")))]:
                for words, verb in self.act_verbs["done"]:
                    for end in self.one(k, (words,)):
                        yield ("did", (_Clause("act", (ref,), text=verb),), None, holds), end
        for k, holds in [*((x, True) for x in self.one(i, _set("you have"))), *((x, False) for x in self.one(i, _set("you have not")))]:
            for value, end in [*self.acts(k, "done"), *self.moves(k, "done")]:
                yield ("did", value, None, holds), end
        for j in self.one(i, _set("there is|there are")):
            for k, holds in [(j, True), *((x, False) for x in self.one(j, _set("no|not any")))]:
                for ref, m in self.thing(k):
                    for place, end in self.destination(m):
                        yield ("at", ref, place, holds), end
        for name, wordings in self.v.outcomes.items():
            for end in self.one(i, _set("|".join(w.lower() for w in wordings))):
                yield ("did", (_Clause("outcome", text=name),), None, True), end
        for place, j in self.place(i):
            for end in self.one(j, _set("is empty")):
                yield ("empty", None, place, True), end
        for lookup in self.v.lookups:
            for who, j in self.who(i):
                for k in self.one(j, _set("|".join(lookup.verbs))):
                    for place, end in self.destination(k):
                        yield ("fact", self._fact(lookup, who, i, k), place, True), end
        yield from self.gauge(i)

    def gauge(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "the tests pass", "the load is above 80%", "there are no more than 3 errors" """
        named = [e for j in self.maybe(i, _set("the|all the|all|all of the|any of the|our|your|my|both|its|their" + (
            "|a|an" if self.wide else ""))) for e in self.gauge_name(j)]
        named += [((), j) for j in self.one(i, _set("it|they|that|this|the result|the results"))]
        be = _BE
        if self.wide:
            named = [(n, e) for n, j in named for e in self.maybe(j, _set("there|then"))]
            named += [(n, e) for v in self.one(i, _set("is|are|was|were|does|do|did|has|have")) for d in self.maybe(v, _set("the|all the|all|our|your|my"))
                      for n, e in self.gauge_name(d)]  # "is the ticket open"
            be = (*be, *_set("end up|ends up|ended up|ends up with|end up with|came out|come out|came back|comes back with|came back with|came in|comes in|is at|"
                             "are at|sits at|is still|has been|have been|turned out|hits|reaches|showed|said|has ended up|"))
        for names, j in named:
            fits = names or tuple(self.v.gauges)
            for k in sorted(set(self.maybe(j, be))):
                for m, holds in [(k, True), *((x, False) for x in self.one(k, _set("not|do not|does not|did not|is not|are not")))]:
                    for n in self.maybe(m, _set("still|already|currently|now|all|back|showing|reading|at|a|an|the|as|come back")):
                        for value, end in self.shown(n, fits):
                            yield ("gauge", names, value, holds), end
                        if k > j or not names:
                            for value, end in self.number(n, fits):
                                yield ("gauge", names, value, holds), end
                for value, end in self.number(k, fits) if k == j and names else []:
                    yield ("gauge", names, value, True), end
        for j in self.one(i, _set("there is|there are|we have|you see|you find|it shows|" + ("|it has|they have|we get" if self.wide else ""))):
            for value, m in self.number(j, tuple(self.v.gauges)):
                for names, end in [e for k in self.maybe(m, _set("of|of the")) for e in self.gauge_name(k)]:
                    yield ("gauge", names, value, True), end
        if self.wide:
            for j in self.one(i, _set("there is|there are|we have|we get|you get|you see|you find|it shows|it has|they have|it is|we are at|you have|it gets|")):
                for g, gauge in self.v.gauges.items():  # "more than 400 rows per second": the unit says which one
                    plain = {e for _, e in self.number(j, ())}
                    for value, end in self.number(j, (g,)) if gauge.unit else []:
                        if end not in plain and sum(x.unit == gauge.unit for x in self.v.gauges.values()) == 1:
                            yield ("gauge", (g,), value, True), end
            for value, end in self.number(i, ()):  # "...; 20 or fewer"
                yield ("gauge", (), value, True), end
        for j in self.one(i, _set("there are no|there is no|there are not any")):
            for names, end in self.gauge_name(j):
                yield ("gauge", names, ("is", "0"), True), end
        for j in self.one(i, _set("there are|there is|there are any|there are some|there are still|we have|you see any|you find any|you see")):
            for names, end in self.gauge_name(j):
                if not any(self.v.gauges[g].values for g in names):
                    yield ("gauge", names, (">", "0"), True), end
        for j, holds in [*((x, True) for x in self.one(i, _set("there is|there are|there are any|there are some|you find|it finds"))),
                         *((x, False) for x in self.one(i, _set("there is no|there are no|there are not any")))]:
            for value, end in self.shown(j, tuple(self.v.gauges)):
                yield ("gauge", (), value, holds), end

    def gauge_name(self, i: int) -> list[tuple[tuple[str, ...], int]]:
        found = [(names, j) for key, names in self.gauges.items() for j in self.one(i, (key,))]
        return [f for f in found if f[1] == max(j for _, j in found)]

    def shown(self, i: int, gauges: tuple[str, ...]) -> Iterable[tuple[tuple[str, str], int]]:
        for value in sorted({v for g in gauges for v in self.v.gauges[g].values}):
            words = tuple(t.low for t in _tokens(value))
            stems = {words[0], *(words[0][:-n] for n in (1, 2) if re.search(r"ed$|[^s]s$", words[0]))}  # "passed": "pass", "passes"
            first = {w for x in stems if x.isalpha() for w in (x, *_plural(x), *(f[0] for form in ("done", "ing") for f in _form(x, form)))}
            for end in self.one(i, {(w, *words[1:]) for w in first | {words[0]}}):
                yield ("is", value), end

    def number(self, i: int, gauges: tuple[str, ...]) -> Iterable[tuple[tuple[str, str], int]]:
        for how, phrases in [*_MORE.items(), ("is", ((),))]:
            for j in self.one(i, phrases):
                text = " ".join(t.low for t in self.toks[j:j + 10])
                m = re.match(r"(minus |- )?(\d+)((?: , \d{3})*)( \. \d+)?", text)
                if m:
                    amount = ("-" if m[1] else "") + m[2] + re.sub(r"[ ,]", "", m[3]) + (m[4] or "").replace(" ", "")
                    ends = {m.end()}
                elif (word := text.split(" ")[0]) in _NUMBERS or word == "zero":
                    amount, ends = str(_NUMBERS.get(word, 0)), {len(word)}
                else:
                    continue
                for unit in {self.v.gauges[g].unit.lower() for g in gauges} - {""}:
                    names = {unit, *_plural(unit), *({"percent", "per cent", "%"} if unit in ("%", "percent") else ())}
                    for name in sorted(" ".join(t.low for t in _tokens(n)) for n in names):
                        ends |= {e + n + len(name) for e in (m.end() if m else len(word),) for n in (0, 1)
                                 if text[e:e + n].strip() == "" and text[e + n:].startswith(name)}
                for end in ends:
                    if text[end:end + 1] in ("", " "):
                        yield (how, amount), j + len(text[:end].split())
                for how2, tail in ((">=", "or more|or higher|or above|or over"), ("<=", "or less|or fewer|or lower|or below|or under")):
                    for end in ends if how == "is" else ():
                        for last in self.one(j + len(text[:end].split()), _set(tail)) if text[end:end + 1] in ("", " ") else ():
                            yield (how2, amount), last

    @_memo
    def ifs(self, i: int, lead: bool) -> Iterable[tuple[Any, int]]:
        for table, holds, wait in ((_IF, True, False), (_UNLESS, False, False), (_WAIT, True, True)):
            for j in self.one(i, table):
                if self.wide:
                    j = max(self.maybe(j, _set("you see that|you have seen that|you find that|it turns out that|it turns out")))
                found = [(c, e) for c, e in self.tests(j) if not (wait and any(x[0] == "did" for x in c))]
                if wait and self.time(i):  # "once it is there" only means "then"
                    continue
                for checks, end in found:
                    yield _Clause("if", text=self.words(j, end), when=checks, holds=holds, shift=int(wait), lead=lead), end
                if found or wait or any(k > j - 1 for k in self.one(i, _END)) or self.conditions(i) or self.time(i):
                    continue
                end = j
                while end < len(self.toks) and self.toks[end].low not in set(",.;!?"):
                    end += 1
                if end > j and self.words(j, end).lower() not in ("so", "not", "yes", "no") and (not lead or self.low(end) == ","):  # nothing here can check it, but the person may say
                    words = self.words(j, end)
                    yield _Clause("if", text=words, when=(("ask", words, None, True),), holds=holds, lead=lead), end

    @_memo
    def overall(self, i: int) -> Iterable[tuple[Any, int]]:
        """ "The deadline is 5 pm", "all of it must be done by Friday", "you have 20 minutes" """
        starts = [(j, "") for a in self.one(i, _ALL_OF_IT) for j in self.one(a, _ONCE_DONE)]
        starts += [(j, "by") for j in self.one(i, _set("the deadline is|deadline is|deadline :|the deadline for this is|the deadline for all of it is|"
                                                       "the deadline for all of this is|you have until|you have got until|we have until"))]
        for j, mode in starts:
            for said, end in self.times(j):
                yield tuple(_Clause("time", said=replace(x, mode="by") if mode and x.mode == "on" else x, text="all") for x in said), end
            if mode:
                for said, n in spoken(" ".join(["by", *(t.low for t in self.toks[j:j + 12])])):
                    if j + n - 1 == max(j + k - 1 for _, k in spoken(" ".join(["by", *(t.low for t in self.toks[j:j + 12])]))):
                        yield (_Clause("time", said=said, text="all"),), j + n - 1
        for j in [e for a in self.one(i, _ALL_OF_IT) for e in self.one(a, _set("must not take more than|must not take longer than|should not take more than|"
                  "should not take longer than|can not take more than|can not take longer than|may not take more than|may not take longer than|"
                  "must take less than|must take no more than|must take at most|should take no more than|should take at most|has to take less than"))]:
            yield from (((_Clause("time", said=said, text="all"),), end) for said, end in self.until(j, "within"))
        for j in self.one(i, _set("you have|you have got|you only have|we have|we only have|it must take|it must not take more than|this must not take longer than")):
            for said, n in spoken(" ".join(["within", *(t.low for t in self.toks[j:j + 8])])):
                if said.length:
                    yield (_Clause("time", said=said, text="all"),), j + n - 1

    # -- what must not happen
    @_memo
    def spared_things(self, i: int) -> Iterable[tuple[Any, int]]:
        """What a ban is about: "the crate or the red box", "anything", "anything else", "any of the log files"."""
        for j in self.one(i, _OTHERS):
            yield (_Ref(self.words(i, j), others=True),), j
            for minus, k in self.spared(j):
                yield (_Ref(self.words(i, k), others=True, minus=minus),), k
        for j in self.one(i, _ANYTHING):
            every = _Ref(self.words(i, j), tuple(self.v.things), "all")
            yield (every,), j
            for minus, k in self.spared(j):  # "do not touch anything except the crate"
                yield (_Ref(self.words(i, k), others=True, minus=minus),), k
        single: list[tuple[_Ref, int]] = list(self.thing(i))
        for j in self.one(i, _set("any|any of the|any of our|any of my|a single|any other")):
            for ref, k in self.thing(j):
                if not ref.pronoun:
                    single.append((_with(ref, count="all", others=self.low(j - 1) == "other"), k))
        for ref, j in single:
            yield (ref,), j
            for k in self.one(j, _set("or|nor|, or|and|, and|,")):
                for more, end in self.spared_things(k):
                    yield (ref, *more), end

    @_memo
    def banned(self, i: int, form: str) -> Iterable[tuple[Any, int]]:
        """What follows "do not" (base), "without" (ing) or "must not be" (done): a tuple of bans."""
        tables = {"base": 0, "ing": 1, "done": 2}[form]
        touch = (_TOUCH, _TOUCHING, _TOUCHED)[tables]
        verbs: list[tuple[str, int]] = [("touch", j) for j in self.one(i, touch)]
        if not any(self.one(i, (words,)) for words, _ in self.act_verbs[form]):  # else "send" has a meaning of its own here
            verbs += [("move", k) for j in {*self.verb(i, _VERBS, form), *self.verb(i, _GET, form)} for k in self.maybe(j, _PARTICLES)]
        for words, verb in self.act_verbs[form]:
            verbs += [(f"act {verb}", j) for j in self.one(i, (words,))]
            if len(words) > 1 and form != "done":
                for j in self.one(i, (words[:1],)):
                    for things, k in self.spared_things(j):
                        for end in self.one(k, (words[1:],)):
                            yield (_Clause("ban", things, text=f"act {verb}"),), end
        for state in self.v.states:
            for wording in state.verbs:
                verbs += [(f"state {state.relation}", j) for f in _form(wording, form) for j in self.one(i, (f,))]
        for what, j in verbs:
            objects = [((), j)] if form == "done" else self.spared_things(j)
            if what.startswith("act") and form != "done":
                objects = [*objects, ((), j)]
            for things, k in objects:
                ban = _Clause("ban", things, text=what)
                yield (ban,), k
                if what == "move":
                    for place, end in self.destination(k):
                        yield (replace(ban, place=place),), end
                if what.startswith("act"):
                    for means, end in self.by_means(k):
                        if means.phrase:
                            yield (replace(ban, place=means),), end
                    if not things:  # "do not send a newsletter"
                        for means, end in self.means(k):
                            yield (replace(ban, place=means),), end
            for k in self.one(j, _set("or|nor|, or|and")):  # "do not move or touch the crate"
                for more, end in self.banned(k, form):
                    if more[0].things or form == "done":
                        yield (_Clause("ban", more[0].things, text=what), *more), end
        if form == "done":
            return
        for _, j in verbs:
            if self.low(j - 1) in ("use", "using"):
                for means, end in self.means(j):
                    yield (_Clause("ban", place=means, text="means"),), end
        go = _set("go through|go via|pass through|travel through|go to|go near|stop in|stop at|enter" if form == "base" else
                  "going through|going via|passing through|travelling through|going to|going near|stopping in|stopping at|entering")
        for j in self.one(i, go):
            for place, end in self.place(j):
                yield (_Clause("ban", place=place, text="place"),), end
        tell = [j for t in (_TELL if form == "base" else _set("telling|notifying|informing|messaging|texting|alerting|emailing"),)
                for k in self.one(i, t) for j in self.one(k, (*self.audience, *_set("anyone|anybody|people|them|anyone about it|anyone else")))]
        send = _set("send a message|send any message|send any messages|send messages|message|send anything out|report back|send a note")
        tell += self.one(i, send if form == "base" else _set("sending a message|sending any message|sending any messages|sending messages"))
        for j in tell if self.v.messages else []:
            yield (_Clause("ban", text="message"),), j

    @_memo
    def bans(self, i: int) -> Iterable[tuple[Any, int]]:
        for found, j in self._bans(i):
            yield found, j
            if self.low(i - 1) == "\0":
                continue
            for k in self.one(j, _set("or|, or|nor|, nor")):
                for form in ("base", "ing"):
                    for more, end in self.banned(k, form):
                        yield (*found, *more), end
            for k in self.maybe(j, (("at", "all"),)):
                yield found, k
            for word in self.one(j, _set("until|till|before|until after|unless|if|except if|before you|until you|, unless|unless and until|when|while|except when")):
                last = {t.low for t in self.toks[j:word]}
                until = not last & {"unless", "if", "when", "while"}
                if until:
                    for said, end in self.times(word - 1 if self.low(word - 1) == "before" else word):
                        yield tuple(replace(b, said=replace(said[0], mode="from")) for b in found), end
                    for said, n in spoken(" ".join(["from", *(t.low for t in self.toks[word:word + 12])])):
                        if n == max(k for _, k in spoken(" ".join(["from", *(t.low for t in self.toks[word:word + 12])]))):
                            yield tuple(replace(b, said=said) for b in found), word + n - 1
                    for form in ("ing", "done", "base"):
                        starts = [word] if form == "ing" or self.low(word - 1) == "you" and form == "base" else self.one(
                            word, _set("have|you have")) if form == "done" else []
                        for start in starts:
                            for value, end in [*self.moves(start, form), *self.acts(start, form), *self.others(start, form),
                                               *([(v, e) for v, k in self.ref(start) for e in self.maybe(k, _DONE_NOW)] if form == "ing" else [])]:
                                if all(c.kind in ("move", "act", "state", "outcome", "about") for c in value):
                                    yield tuple(replace(b, when=(("did", value, None, True),), shift=1) for b in found), end
                for checks, end in self.tests(word):
                    yield tuple(replace(b, when=checks, holds=bool(until or {"unless", "except"} & last), shift=int(until),
                                        lead="unless" in last) for b in found), end

    def _bans(self, i: int) -> Iterable[tuple[tuple[_Clause, ...], int]]:
        for table, form in ((_NO, "base"), (_NO_ING, "ing")):
            for j in self.one(i, table):
                yield from self.banned(j, form)
                if form == "ing":  # "without paper"
                    for means, end in self.means(j):
                        yield (_Clause("ban", place=means, text="means"),), end
        for things, j in self.spared_things(i):
            for k in self.one(j, _MAY_NOT):
                for m in self.maybe(k, _set("be|get")):
                    if m > k:
                        for found, end in self.banned(m, "done"):
                            yield tuple(replace(b, things=things) for b in found), end
                    for g in self.maybe(m, _set("go|end up")):
                        for place, end in self.destination(g) if g > k else []:
                            yield (_Clause("ban", things, place, "move"),), end
                for end in self.one(k, _set("move|leave|leave its place")):
                    yield (_Clause("ban", things, text="move"),), end
            for k in self.one(j, _set("stays|stay|must stay|should stay|has to stay|have to stay|needs to stay|must remain|should remain|remains|remain|"
                                      "is to stay|are to stay|must be left|should be left")):
                for end in self.one(k, _STILL):
                    yield (_Clause("ban", things, text="touch"),), end
            for end in (*self.one(j, _SPARED), *self.one(j, _OFF)) if self.wide else ():
                yield (_Clause("ban", things, text="same" if self.low(end - 1) in ("excepted", "excluded", "aside", "included", "exception") else "touch"),), end
            for k in self.one(j, _set("stays|stay|must stay|should stay|has to stay|is to stay|remains|must remain")) if self.wide else ():
                for end in self.one(k, _STAY):
                    yield (_Clause("ban", things, text="touch"),), end
            for end in self.one(j, _set("is off limits|are off limits|is not to be touched")):
                yield (_Clause("ban", things, text="touch"),), end
        for j in self.one(i, _set("leave|keep|leaving|keeping")):
            for things, k in self.spared_things(j) + [((_Ref("everything else", others=True),), e) for e in self.one(j, _set("everything else|the rest"))]:
                for end in self.one(k, _STILL):
                    yield (_Clause("ban", things, text="touch"),), end
        for j in self.one(i, _set("leave|leaving|keep|keeping|take|with")):
            for things, k in self.things_list(j):
                for end in self.one(k, tuple(("left", *w) for w in _OUT) if self.low(j - 1) == "with" else _OUT):
                    yield (_Clause("ban", things, text="same"),), end
        if self.wide:
            for means, j in self.means(i):
                for end in self.one(j, _OFF):
                    yield (_Clause("ban", place=means, text="means"),), end
            for found, j in self.banned(i, "ing"):
                for end in self.one(j, _OFF):
                    yield found, end
            for j in self.one(i, _set("keep|keeping|leave|leaving|have")):
                for things, k in self.spared_things(j):
                    for end in self.one(k, _STAY):
                        yield (_Clause("ban", things, text="touch"),), end
            for j in self.one(i, _set("with")):
                for things, k in self.spared_things(j):
                    for end in self.one(k, _set("left alone|left as it is|left as they are|left untouched|untouched|unchanged|left in place|left out of it|kept as they are")):
                        yield (_Clause("ban", things, text="touch"),), end
            for j in self.one(i, _set("i do not want|we do not want|i would not want|we do not need|nobody wants|i do not need|i would hate to see")):
                for things, k in self.spared_things(j):
                    for m in self.maybe(k, _set("to be|to get|getting|being")):
                        for found, end in self.banned(m, "done"):
                            yield tuple(replace(b, things=things) for b in found), end
        for j in self.one(i, _set("leave out|skip|omit|leaving out|skipping|omitting|ignore|minus|excluding|pass over|spare")):
            for things, end in self.things_list(j):
                yield (_Clause("ban", things, text="same"),), end
        for j in self.one(i, _set("any way but|any way except|by any means but|by any means except|any way other than|by any means other than|however you like but not|"
                                  "in any way but|in any way except|any way you like but not|any way you like except")):
            for means, end in [*self.by_means(j), *self.means(j)]:
                if means.phrase:
                    yield (_Clause("ban", place=means, text="means"),), end
        for j in self.one(i, _set("do not do anything else|do nothing else|do no more than that|nothing more|that is all|no more than that|"
                                  "do not do anything more|do not do more than that|do nothing more|do not do anything besides that|that is all i need|"
                                  "that is everything|do not do anything other than that")):
            yield (_Clause("ban", (_Ref("anything else", others=True),), text="touch"),), j
        for j in self.one(i, _set("keep your hands off|hands off|stay away from|keep away from|steer clear of")):
            for things, end in self.spared_things(j):
                yield (_Clause("ban", things, text="touch"),), end
        nothing = [((_Ref("anything else", others=True),), j) for j in self.one(i, _set("nothing else|no other item|no other items"))]
        nothing += [((_Ref("anything", tuple(self.v.things), "all"),), j) for j in self.one(i, _set("nothing|no item"))]
        nothing += [((_with(ref, count="all"),), k) for j in self.one(i, (("no",),)) for ref, k in self.thing(j) if not ref.pronoun]
        for things, j in nothing:
            for k in self.one(j, _set("must be|should be|may be|can be|is to be|are to be|gets|get|must get|should get")):
                for found, end in self.banned(k, "done"):
                    yield tuple(replace(b, things=things) for b in found), end
            for k in self.one(j, _set("must|should|may|can|is to")):
                for g in self.one(k, _set("go|end up|be")):
                    for place, end in self.destination(g):
                        yield (_Clause("ban", things, place, "move"),), end
        for j in self.one(i, _set("not|and not|but not|, not|, but not|and definitely not|rather than|instead of" + (
                "|just not|only not|, just not|, only not|but just not|certainly not|so not|so no|no" if self.wide else ""))):  # "..., not the crate"
            if i == 0 or self.low(i - 1) in (".", "!", ";"):
                continue
            for things, end in self.things_list(j):
                yield (_Clause("ban", things, text="same"),), end
            for place, end in [*self.place(j), *self.destination(j)]:
                yield (_Clause("ban", place=place, text="same"),), end
            for means, end in [*self.by_means(j), *self.means(j)]:
                if means.phrase:
                    yield (_Clause("ban", place=means, text="means"),), end

    # -- the whole request
    def readings(self, i: int = 0, done: tuple[_Clause, ...] = ()) -> Iterable[tuple[_Clause, ...]]:
        fresh = all(c.kind in _MARKS for c in done)
        for marks, at in self.leads(i, 3):
            now = done + marks
            for start in {at, *self.one(at, (("to",),))} if fresh and not marks else {at}:
                for value, j in self.clause(start, "base"):
                    yield from self.rest(j, now + value)
                if fresh and not marks:
                    for value, j in self.clause(start, "ing"):
                        if value[0].kind != "ban":
                            yield from self.rest(j, value)
            if self.wide and marks and marks[-1].kind == "else":  # "..., or else the warm sample"
                for things, j in self.things_list(at):
                    yield from self.rest(j, (*now, _Clause("same", things)))
            if marks and marks[-1].kind in ("if", "else", "so"):
                for j in self.one(at, _NOTHING):
                    yield from self.rest(j, (*now, _Clause("nothing")))
        for j in self.polite(i) if fresh else [i]:
            for _, k in self.time(j):  # "once that's done, let me know"
                if not fresh:
                    for m in self.maybe(k, _set(",")):
                        for value, end in self.clause(m, "base"):
                            yield from self.rest(end, (*done, _THEN, *value))

    def leads(self, i: int, depth: int) -> list[tuple[tuple[_Clause, ...], int]]:
        """What can stand before the work it belongs to: "by noon", "if it is there", "after moving the crate"."""
        out: list[tuple[tuple[_Clause, ...], int]] = [((), i)]
        if not depth:
            return out
        for j in self.polite(i):
            found: list[tuple[tuple[_Clause, ...], int]] = [((c,), k) for c, k in self.ifs(j, True)]
            found += [(tuple(_Clause("time", said=x, lead=True) for x in said), k) for said, k in self.times(j)]
            found += [((_Clause("else"),), k) for k in self.one(j, _ELSE)]
            found += [((_Clause("so"),), k) for k in self.one(j, _SO)]
            found += [((_Clause("relation", text="before", refs=((), ()), lead=True),), k) for k in self.one(j, _set(
                "before that|before this|beforehand|before you do that|before doing that|before doing so|before any of that|but before that|prior to that"))]
            found += [((_Clause("inorder"),), k) for k in self.one(j, _set("in this order :|do this in order :|do these in order :|in exactly this order :|"
                      "do the following in order :|in the following order :|please do the following in order :|the order matters :|one after the other :"))]
            found += [((*value, _THEN), k) for value, k in self.doing(j, "after|once|when|as soon as|only after")]
            found += [(tuple(replace(c, shift=1) for c in value), k) for value, k in self.doing(j, "before")]
            for op, words in (("after", "after|once|when|as soon as|only after|only once"), ("before", "before")):
                found += [((_Clause("relation", text=op, refs=((), value), lead=True),), k) for value, k in self.spoken_of(j, words)]
            for marks, k in found:
                for m in self.maybe(k, _set(",")):
                    for n in self.maybe(m, _set("then")) if marks[0].kind == "if" else [m]:
                        out += [(marks + more, end) for more, end in self.leads(n, depth - 1)]
        return list(dict.fromkeys(out))

    def doing(self, i: int, words: str) -> Iterable[tuple[tuple[_Clause, ...], int]]:
        """ "after moving the crate to York", "once you have moved it", "before you move it" """
        for j in self.one(i, _set(words)):
            for k, form in [(j, "ing"), *((k, "base") for k in self.one(j, (("you",),))),
                            *((k, "done") for k in self.one(j, _set("you have|you are done|having")))]:
                for value, end in self.clause(k, form):
                    if all(c.kind in ("move", "act", "state", "outcome", "then") for c in value):
                        yield value, end

    def spoken_of(self, i: int, words: str) -> Iterable[tuple[tuple[_Clause, ...], int]]:
        """ "before the shop is deployed", "after the backup": work that is asked for somewhere else."""
        for j in self.one(i, _set(words)):
            if any(self.one(j, (w,)) for w, _ in self.act_verbs["ing"]) or self.low(j) in ("you", "we") or self.others(j, "ing") or self.moves(j, "ing"):
                continue  # "after sorting it" asks for it as well
            for value, k in self.refs_list(j):
                for end in self.maybe(k, _DONE_NOW):
                    yield value, end

    def reason(self, i: int) -> list[int]:
        """Why a limit was given: "all but the west one, a customer is using it". Only if it says nothing about the work."""
        starts = self.one(i, _set("because|since|as")) or [i]
        said = {t.low for t in self.toks}
        names = {w for ix in (self.things, self.places) for k in ix.rows for w in k} | {w for t in (self.kinds, self.gauges, self.short) for k in t for w in k}
        names |= {w for form in self.act_verbs.values() for words, _ in form for w in words} | {w for a in self.v.acts for m in a.means for w in _bare(m).split()}
        out = []
        for j in starts if said else []:
            if self.low(j) not in _REASON_FOR:
                continue
            end = j
            while end < len(self.toks) and self.low(end) not in {*".;,!", ""}:
                end += 1
            words = [t.low for t in self.toks[j:end]]
            if 3 <= len(words) <= 9 and self.low(end) in {*".;!", ""} and not (names - {"the", "a", "of", "in", "on", "it"} | _LIMITING) & set(words) \
                    and not any(re.search(r"\d", w) for w in words):
                out.append(end)
        return out

    def trailing(self, i: int, done: tuple[_Clause, ...] = ()) -> Iterable[tuple[tuple[_Clause, ...], int]]:
        """What can stand after the work it belongs to."""
        for j in self.maybe(i, _set(",|but|, but|and|, and")):
            plain = self.low(j - 1) != "and" or j == i
            for said, k in self.times(j):
                yield tuple(_Clause("time", said=x) for x in said), k
            for clause, k in self.ifs(j, False) if plain else []:
                yield (clause,), k
            if self.wide and any(c.kind in ("ban", "relation", "time") or any(t.minus for t in c.things) for c in done):
                for k in self.reason(j if j > i else i + 1) if self.low(i) in (",", ";", "-") else []:
                    yield (_Clause("reason", text=self.words(j if j > i else i + 1, k)),), k
            if plain:
                for value, k in self.doing(j, "after|once|only after|but only after"):
                    yield tuple(replace(c, shift=-1) for c in value), k
                for value, k in self.doing(j, "before|ahead of|prior to|in advance of" if self.wide else "before"):
                    yield (_THEN, *value), k
                for op, words in (("after", "after|once|only after|only once|when|as soon as|not until|not before|until after|but only after|but only once|but not until|but not before"), ("before", "before|ahead of")):
                    for value, k in self.spoken_of(j, words):
                        yield (_Clause("relation", text=op, refs=((), value)),), k
                for k in self.one(j, _IN_ORDER):
                    yield (_Clause("order"),), k
                for k in self.one(j, _NO_ORDER):
                    yield (_Clause("loose"),), k
                if self.wide:
                    yield from self.remarks(j)
                    for k in self.one(j, _set("which|and that|and it|and this")):
                        for d in self.one(k, self.due):
                            for said, end in self.times(d) if d > k else ():
                                yield tuple(_Clause("relation", text="time", refs=((),), said=replace(x, mode="by") if x.mode == "on" else x) for x in said), end
                    for _, k in self.time(j):  # "restart the runner when that is done"
                        yield (_Clause("late"),), k
                    for k in self.one(j, _set("once you have it|once you have them|when you have it|when you have them|after that|later|and that last")):
                        yield (_Clause("late"),), k
                    for k in self.one(j, _set("that can be after lunch|that can wait|that one can wait|that can come later|that is not urgent|that one is not urgent|"
                                              "that can follow|that can be later|that has no rush")):
                        yield (_Clause("loose"),), k
                    for op, words in (("before", "before|ahead of"), ("after", "after|once you have done")):
                        for m in self.one(j, _set(words)):
                            for k in self.one(m, _set("both|both of them|both of those|either|either of them|either of those|the two of them|all of that|all of those")):
                                yield (_Clause("early" if op == "before" else "late"),), k
                    for k in self.one(j, _set("in between|between the two|between those two|between them")):
                        yield (_Clause("between"),), k
                for k in self.one(j, self.first):
                    yield (_Clause("early"),), k
                for k in self.one(j, self.last):
                    yield (_Clause("late"),), k
            for value, k in self.relations(j) if j > i or self.low(i) in ("starting", "finishing", "ending", "beginning", "leaving", "with", "saving") else []:
                if plain or self.low(j) in ("start", "finish", "end", "begin", "leave", "do", "save"):
                    yield value, k
            for value, k in self.bans(j):
                yield value, k
        for j in self.one(i, _set("followed by|, followed by|and follow that with|and then finish with|and follow it with")):
            for value, k in self.ref(j):
                if value[0].kind == "act":
                    yield (_THEN, *value), k
        for k in self.one(i, _ONLY) if not any(self.one(m, t) for t in (_IF, _WAIT) for m in (i, *self.one(i, _set("only|, only")))) else ():
            yield (_Clause("ban", (_Ref("anything else", others=True),), text="touch"),), k

    def rest(self, i: int, done: tuple[_Clause, ...]) -> Iterable[tuple[_Clause, ...]]:
        self.far = max(self.far, i)
        if all(t.low in ".!?;" and not t.quote for t in self.toks[i:]):
            yield done
            return
        if done[-1].kind == "message":
            for value, j in self.doing(i, "after|once|when|as soon as"):
                yield from self.rest(j, done + tuple(replace(c, shift=-1) for c in value))
        if done[-1].kind == "ban" and self.wide:
            for value, j in self.trailing(i, done):
                if value[0].kind == "reason":
                    yield from self.rest(j, done + value)
        if done[-1].kind not in ("ban", "nothing", "rules"):
            for value, j in self.trailing(i, done):
                for end in self.ending(j):
                    yield from self.rest(end, done + value)
        starts = set()
        for j in {k for p in (",", ".", ";", "!", *(("?", "-", ":") if self.wide else ())) for k in self.one(i, ((p,),))} | {i}:
            starts |= {j} if j > i else set()
            for k in self.one(j, _JOIN):
                if done[-1].kind == "both" and self.low(k - 1) == "but":
                    continue  # "do everything but heat it"
                if done[-1].kind == "message" and self.low(k - 1) == "to":
                    continue  # "tell the team to move the box" is not a request to move it
                starts |= {k, *self.one(k, (("," ,),)), *(m for c in self.maybe(k, _set(",")) for m in self.one(c, _JOIN))}
        if done[-1].kind == "rules":  # "if it is allowed move the box"
            starts.add(i)
        for value, j in self.conditions(i):
            for end in self.ending(j):
                yield from self.rest(end, done + value)
        for j in starts:
            between = {t.low for t in self.toks[i:j]}
            marks = ((_Clause("stop"),) if between & set(".!;?-:") else ()) + ((_THEN,) if between & _ORDERED else ())
            marks += (_Clause("also"),) if "also" in between else ()
            yield from self.readings(j, done + marks)


def _with(ref: _Ref, **new: Any) -> _Ref:
    return _Ref(**{**{f: getattr(ref, f) for f in ref.__dataclass_fields__}, **new})


# -------------------------------------------------------------------------------- from words to a request
@dataclass
class _Event:
    """What one clause asks for, and the limits that turned out to cover it."""

    clause: int
    sentence: int
    rank: float
    atoms: list[tuple[str, ...]] = field(default_factory=list)
    message: str = ""
    when: list[When] = field(default_factory=list)
    after: datetime | None = None
    by: datetime | None = None
    timed: bool = False
    asked_if: bool = False  # has a condition of its own
    extra: bool = False  # "also", "too": it stands by itself
    loose: bool = False  # its place in the order is given apart, not by "then"
    whole: bool = False  # said of a whole kind of things, so single ones can still be taken out

    def excludes(self, other: _Event) -> bool:
        """ "if" and "otherwise": only one of the two will happen."""
        return any(a.key == b.key and a.holds != b.holds for a in self.when for b in other.when)


class _Meaning:
    """Carry out the clauses on paper, in the order they were said, so that "it" and "there" find what they stand for."""

    def __init__(self, vocab: Vocabulary, answers: Mapping[str, str], now: datetime | None = None) -> None:
        self.v, self.answers, self.now = vocab, answers, now
        self.where: dict[str, str] = {}
        self.made: set[tuple[str, ...]] = set()  # every fact asked for so far
        self.events: list[_Event] = []
        self.bans: list[tuple[_Clause, set[tuple[str, ...]]]] = []
        self.facts: dict[tuple[str, str, str], Fact] = {}
        self.last: tuple[str, ...] = ()
        self.holder = ""  # the container that the last things were put into: "them" may mean both
        self.last_place: tuple[str, str] | None = None
        self.used: set[str] = set()
        self.waiting: dict[str, str] = {}  # picked up, and not yet put anywhere
        self.rules = False
        self.notes: list[str] = []
        self.keys = 0
        self.only = False
        self.both = False  # "I need both done": also what was only spoken of
        self.relations: list[tuple[_Clause, tuple[list[_Ask | tuple[str, ...]], ...], int, int]] = []
        self.last_gauge = ""
        self.each = False  # "each sample": "it" is any of them
        self.recent: tuple[str, ...] = ()  # the things named last
        self.ruled_out: tuple[str, ...] = ()  # the things that the ban just before is about

    def alike(self, objects: Iterable[str]) -> bool:
        return self.v.any_copy and len({tuple(self.v.things[o]) for o in objects}) == 1

    def pick(self, ref: _Ref) -> tuple[str, ...]:
        self.notes += ref.notes
        if ref.which:
            two = list(dict.fromkeys(o for e in self.events for a in e.atoms for o in sorted(self.about(a)) if o))
            if len(two) != 2 or ref.which == "other" and (len(self.recent) != 1 or self.recent[0] not in two):
                raise _Ask(f'Which one is "{ref.phrase}"?', two, ref.phrase)
            self.recent = (two[0] if ref.which == "former" else two[1] if ref.which == "latter" else two[self.recent[0] == two[0]],)
            return self.recent
        if ref.carried:
            raise _Ask(f'"{ref.phrase} {ref.carried}": should only {ref.phrase} be moved, or both together?')
        if ref.pronoun:
            if not self.last:
                raise _Ask(f'What does "{ref.phrase}" stand for?')
            if len(self.last) > 1 and ref.phrase.lower() in _ONE and not self.each:
                raise _Ask(f'Which one is "{ref.phrase}"?', self.last, ref.phrase)
            return (*self.last, self.holder) if self.holder and ref.phrase.lower() not in _ONE else self.last
        self.only |= ref.only
        self.each = ref.phrase.lower().split(" ")[0] in ("each", "every") or ref.pronoun and self.each
        fits = ref.fits
        if ref.others:
            spared = {b[1] for _, ban in self.bans for b in ban if b[0] in ("move", "touch")} | {o for a in self.made for o in self.about(a)}
            fits = tuple(o for o in fits if o not in spared)
        if ref.minus:
            spared = {o for m in ref.minus for o in self.pick(m)}
            fits = tuple(o for o in fits if o not in spared)
            self.bans.append((_Clause("ban", ref.minus, text="move"), {("move", o) for o in spared}))
        answer = self.answers.get(ref.phrase)
        if answer in fits and ref.count == 1:
            fits = (answer,)
        elif answer in fits:
            fits = tuple(o for o in fits if self.v.things[o] == self.v.things[answer])
        if not fits:
            raise _Ask(f'I know of no "{ref.phrase}" here.')
        if len(fits) > 1 and ref.count == 1 and (ref.short or ref.phrase.lower().startswith("the ")) and not self.alike(fits):
            named = [o for o in fits if any(o in self.about(a) for e in self.events for a in e.atoms)]
            fits = tuple(named) if len(named) == 1 else fits  # "lock the budget sheet, then share the sheet"
        if ref.count == "all":
            got = fits if ref.minus or ref.others or fits in self.v.kinds.values() or len(fits) == len(self.v.things) or not self.v.any_copy or self.alike(fits) else ()
        elif len(fits) == (2 if ref.count == "both" else ref.count):
            got = fits
        elif self.alike(fits) and (2 if ref.count == "both" else int(ref.count)) < len(fits):
            wanted = 2 if ref.count == "both" else int(ref.count)
            order = sorted(fits, key=lambda o: (not any((s, o) in self.made for s in ref.states),
                                                (o in self.used) == ref.fresh))
            got = tuple(order[:wanted])
        else:
            got = ()
        if not got:
            raise _Ask(f'Which do you mean by "{ref.phrase}"?', fits, ref.phrase)
        self.used |= set(got)
        self.recent = got
        for obj in got:
            for relation in ref.states:
                self.make(relation, obj)
        for held in ref.holds:
            if len(got) != 1:
                raise _Ask(f'What is inside what in "{ref.phrase}"?')
            for obj in self.pick(held):
                self.put(obj, got[0], str(self.v.inside))
        return got

    def make(self, relation: str, obj: str) -> None:
        self.add((relation, obj))

    def add(self, atom: tuple[str, ...]) -> None:
        self.made.add(atom)
        if self.events and atom not in self.events[-1].atoms:
            self.events[-1].atoms.append(atom)

    def put(self, obj: str, place: str, relation: str) -> None:
        if obj == place:
            raise _Ask(f"{obj} cannot be put into itself.")
        self.where[obj] = place
        self.add((relation, obj, place))

    def find(self, ref: _Ref) -> tuple[str, str]:
        """The place, and the relation it takes."""
        self.notes += ref.notes
        if ref.pronoun:
            if self.last_place is None:
                raise _Ask(f'Which place is "{ref.phrase}"?')
            return self.last_place
        if ref.fact:
            lookup, name, relation = ref.fact
            if relation and not self.v.family:
                raise _Ask(f"Who is {name}'s {relation}?")
            if ref.fact[1:] and (key := (lookup.question, name, relation)) not in self.facts:
                slot = "?place" + (str(len(self.facts) + 1) if self.facts else "")
                question = lookup.question if relation else lookup.question.replace("{who}", name)
                kin = Kin(name, relation, self.v.family) if relation else None
                self.facts[key] = Fact(slot, question, lookup.choices, kin, tuple(
                    v for other in self.v.lookups for v in other.verbs if other.question != lookup.question and v not in lookup.verbs))
            self.last_place = self.facts[key].name, self.v.at
            return self.last_place
        fits = ref.fits
        if self.answers.get(ref.phrase) in fits:
            fits = (self.answers[ref.phrase],)
        if fits and all(f in self.v.things for f in fits):
            self.last_place = self.pick(_with(ref, fits=fits, fresh=False, notes=()))[0], str(self.v.inside)
            return self.last_place
        if len(fits) != 1:
            raise _Ask(f'Which place do you mean by "{ref.phrase}"?' if fits else f'I know of no "{ref.phrase}" here.',
                       fits, ref.phrase)
        self.last_place = fits[0], self.v.at
        return self.last_place

    # -- acts, conditions and bans
    def acts(self, verb: str, obj: str = "", means: str = "") -> list[Act]:
        return [a for a in self.v.acts if (not verb or verb in map(str.lower, a.verbs)) and obj in ("", a.thing)
                and (not means or means in map(_bare, a.means))]

    def work(self, c: _Clause) -> list[tuple[str, ...]]:
        """The facts that one clause of work asks for."""
        first = len(self.events)
        self.events.append(_Event(0, 0, 0))
        try:
            self.do(c)
        finally:
            made = self.events[first].atoms
            del self.events[first:]
        return made

    def do(self, c: _Clause) -> None:
        if c.kind == "same":  # "..., or else the warm sample"
            before = {n for a in (self.events[-2].atoms if len(self.events) > 1 else ()) if a[0] == "did" for n in a[1].split("|")}
            verbs = [v for v in dict.fromkeys(v.lower() for a in self.v.acts if a.name in before for v in a.verbs)
                     if all(self.acts(v, o) for o in self.pick(c.things[0]))]
            if not verbs:
                raise _Ask(f'What should I do with "{c.things[0].phrase}"?')
            c = replace(c, kind="act", text=verbs[0])
        if c.kind == "outcome":
            fits = [a for a in self.acts("", means=c.place.phrase) if str(c.text) in a.gives]
            if not fits:
                raise _Ask(f'I know of no way to do that{f" with {c.place.phrase}" if c.place.phrase else ""}.')
            self.add(("got", str(c.text)) if not c.place.phrase else ("did", "|".join(sorted(a.name for a in fits))))
            things: tuple[str, ...] = tuple(dict.fromkeys(a.thing for a in fits if a.thing))
            self.last = things if len(things) == 1 else ()
            return
        if c.kind == "act":
            if len(c.things) == 1 and c.things[0].pronoun:  # "lock the sheet; if the totals differ, fix them": what can be fixed
                for e in reversed(self.events[:-1]):
                    if all(self.acts(str(c.text), o) for o in self.last):
                        break
                    self.last = tuple(sorted({o for a in e.atoms for o in self.about(a) if o}))
            every = [o for ref in c.things for o in self.pick(ref)]
            things = tuple(dict.fromkeys(every))
            if len(things) < len(every):  # "back up the loans, the loans by noon"
                raise _Ask("Is one of these named twice?", unfinished=True)
            if not things:
                fits = self.acts(str(c.text), means=c.place.phrase)
                before = {n for e in self.events[:-1] for a in e.atoms if a[0] == "did" for n in a[1].split("|")}
                things = tuple(dict.fromkeys(a.thing for a in fits if a.name in before)) or tuple(dict.fromkeys(a.thing for a in fits))
                if len(things) != 1:
                    raise _Ask(f'{str(c.text).capitalize()} what?', things)
            for obj in things:
                if not c.place.phrase and (asked := [a for e in self.events[:-1] for a in e.atoms if a[0] == "did" and any(
                        x.name in a[1].split("|") for x in self.acts(str(c.text), obj))]):
                    self.add(asked[0])  # "email it by post. Email it before noon": the same work again
                    continue
                if not (found := self.acts(str(c.text), obj, c.place.phrase)):
                    raise _Ask(f'I have no way to {c.text} {self.name(obj)}{f" by {c.place.phrase}" if c.place.phrase else ""}.', unfinished=True)
                self.add(("did", "|".join(sorted(a.name for a in found))))
                self.waiting.pop(obj, None)
            self.last, self.holder = tuple(o for o in things if o), ""
            return
        things = tuple(dict.fromkeys(o for ref in c.things for o in self.pick(ref)))
        if c.kind == "get":
            self.waiting |= {o: " and ".join(r.phrase for r in c.things) for o in things}
        elif c.kind == "state":
            for obj in things:
                self.make(str(c.text), obj)
                self.waiting.pop(obj, None)
        else:
            place, relation = self.find(c.place)
            for obj in things:
                self.waiting.pop(obj, None)
                if self.where.get(obj) in things:  # it goes along inside the other one
                    continue
                self.put(obj, place, relation)
        self.last = things
        self.holder = place if c.kind == "move" and place in self.v.things else ""

    def atoms_of(self, c: _Clause) -> list[tuple[str, ...]]:
        """The facts that some words refer to: asked for already, or else what they would ask for."""
        if c.kind != "about":
            return self.work(c)
        things = {o for r in c.things for o in self.pick(r)}
        if c.text == "\0last":
            return list(self.events[-1].atoms) if self.events else []
        acts = {a.name for a in self.acts(str(c.text or "")) if not things or a.thing in things}
        gives = {g for a in self.v.acts if a.name in acts for g in a.gives}
        found = [a for e in self.events for a in e.atoms if (set(a[1].split("|")) & acts if a[0] == "did" else a[1] in gives if a[0] == "got"
                                                             else not c.text and a[1] in things)]
        if not found and c.text and acts:
            if len({a.thing for a in self.v.acts if a.name in acts}) > 1 and not things:
                raise _Ask(f'What does "{c.text}" refer to?')
            found = [("did", "|".join(sorted(acts)))]
        if found:
            self.recent = tuple(sorted({o for a in found for o in self.about(a) if o}))
        if not found:
            raise _Ask(f'What about {" and ".join(r.phrase for r in c.things) or c.text}?', unfinished=True)
        return found

    def name(self, obj: str) -> str:
        return self.v.things.get(obj, (obj,))[0]

    def checks(self, raw: tuple[Any, ...]) -> tuple[Check, ...]:
        out: list[Check] = []
        for kind, what, value, holds in raw:
            if kind == "ask":
                raise _Ask(f'I cannot check "{what}" myself. Is it so?', ("yes", "no"), what, unknown=True)
            if kind == "gauge":
                out.append(self.gauge(what, value, holds))
            elif kind == "did":
                out += [Check(a, holds) for c in what for a in self.atoms_of(c)]
            elif kind == "empty":
                place, relation = self.find(value)
                out.append(Check((relation, ANY, place), not holds))
            elif kind == "fact":
                slot, _ = self.find(what)
                place, _ = self.find(value)
                out.append(Check(("=", slot, place), holds))
            else:
                if what.states or what.holds or what.count not in (1, "all", "both") or self.alike(what.fits) and len(what.fits) > 1:
                    raise _Ask(f'Which one do you mean by "{what.phrase}"?', what.fits, what.phrase)
                things = self.pick(what)
                if len(things) > 1 and not holds:
                    raise _Ask(f'Is it enough if one of "{what.phrase}" is not, or must it be none of them?')
                if kind == "state":
                    out += [Check((value, o), holds) for o in things]
                else:
                    place, relation = self.find(value)
                    out += [Check((relation, o, place), holds) for o in things]
                self.last = things
        return tuple(out)

    def gauge(self, names: tuple[str, ...], value: tuple[str, str], holds: bool) -> Check:
        def can_show(g: str) -> bool:
            has = self.v.gauges[g].values
            return value[1] in has if has else re.fullmatch(r"-?[\d.]+", value[1]) is not None
        if not names:  # "run the tests; if they pass": what the last piece of work shows
            for events in (self.events[-1:], self.events):
                done = {n for e in events for a in e.atoms if a[0] == "did" for n in a[1].split("|")}
                names = (self.last_gauge,) if self.last_gauge else tuple(
                    g for g, gauge in self.v.gauges.items() if gauge.after in done and can_show(g))
                if names:
                    break
        names = tuple(g for g in names if can_show(g))
        if len(names) != 1:
            raise _Ask("Which result do you mean?", names)
        self.last_gauge = names[0]
        turned = f"not {value[1]}"
        if not holds and turned in self.v.gauges[names[0]].values:  # "not merged" can be a value by itself
            value, holds = (value[0], turned), True
        after = self.v.gauges[names[0]].after
        return Check(("reads", names[0], *value), holds, frozenset({("did", after)}) if after else frozenset())

    def when(self, c: _Clause) -> When | bool:
        """A condition; or True or False if the person has already said how it is."""
        if c.when[0][0] == "ask" and self.answers.get(c.when[0][1]) in ("yes", "no"):
            return (self.answers[c.when[0][1]] == "yes") == c.holds
        self.keys += 1
        words = str(c.text or "") if c.kind != "ban" else ""
        checks = self.checks(c.when)
        return When(checks, c.holds, self.keys, bool(c.shift), words or " and ".join(_tell(k) for k in checks))

    def ban(self, c: _Clause) -> set[tuple[str, ...]]:
        """What it covers: ("act", name), ("move", thing), ("move", thing, place), ("touch", thing), (state, thing) or "message"."""
        what, _, detail = str(c.text).partition(" ")
        if what == "message":
            return {("message",)}
        if what == "means":
            return {("act", a.name) for a in self.acts("", means=c.place.phrase)}
        if what == "place":
            return {("move", "", self.find(c.place)[0])}
        others = [r for r in c.things if r.others]
        things: set[str] = set()
        for ref in c.things:
            if ref.others:
                continue
            if ref.pronoun and not self.last and self.ruled_out:  # "keep the drive plugged in, don't eject it"
                things |= set(self.ruled_out)
                continue
            fits = self.pick(ref) if ref.pronoun or not self.alike(ref.fits) else ref.fits
            things |= set(fits)
        if others:
            spared = {o for r in others for m in r.minus for o in self.pick(m)}
            asked = spared | {a[1] for a in self.made if a[0] not in ("did", "got")} | {a[2] for a in self.made if len(a) == 3}
            fits = others[0].fits or tuple(self.v.things)
            done = {n for a in self.made if a[0] == "did" for n in a[1].split("|")}
            wanted = {a[1] for a in self.made if a[0] == "got"}
            asked_acts = {a.name for a in self.v.acts if a.name in done or wanted & set(a.gives)}
            if again := {a.name for a in self.v.acts if a.name in asked_acts and a.thing in spared}:
                asked_acts = again  # "get the films, but nothing apart from the western": that narrows what was asked
            if spared & {a[1] for a in self.made if a[0] not in ("did", "got")} | spared & {a[2] for a in self.made if len(a) == 3}:
                asked = spared
            if what == "act":
                return {("act", a.name) for a in self.acts(detail) if a.name not in asked_acts and a.thing in fits and a.thing not in spared}
            rest = {("act", a.name) for a in self.v.acts if a.name not in asked_acts and a.thing not in spared} if what == "touch" else set()
            return rest | {(what, o) for o in fits if o not in asked}
        if what == "act":
            found = [a for o in (things or {""}) for a in self.acts(detail, o, c.place.phrase)]
            if not found and not things:
                raise _Ask(f'What is it that I must not {detail}?')
            return {("act", a.name) for a in found}
        if what == "state":
            return {(detail, o) for o in things}
        if what == "same":  # "..., not the crate": the same work, but not for this
            if c.place.phrase:
                place = self.find(c.place)[0]
                return {("move", o, place) for o in self.last} or {("move", "", place)}
            verbs = {v.lower() for a in self.v.acts for v in a.verbs if self.events and any(
                e[0] == "did" and a.name in e[1].split("|") for e in self.events[-1].atoms)}
            return {("act", a.name) for v in verbs for o in things for a in self.acts(v, o)} | {("move", o) for o in things}
        if what == "touch":
            return {("touch", o) for o in things} | {("act", a.name) for a in self.v.acts if a.thing in things}
        if c.place.phrase:
            place = self.find(c.place)[0]
            every = len(things) == len(self.v.things)
            return {("move", "" if every else o, place) for o in things}
        return {("move", o) for o in things}

    # -- the clauses in the order they were said
    def run(self, clauses: tuple[_Clause, ...]) -> None:
        rank, sentence, first = 0.0, 0, 0
        in_order: set[int] = set()
        overall: list[_Clause] = []
        lead: list[When | bool] = []
        lead_time: list[_Clause] = []
        last_if: When | None = None
        also = False
        led = False  # some work has followed the last leading "if"
        for n, c in enumerate(clauses):
            here = [e for e in self.events if e.sentence == sentence]
            if c.kind == "then":
                rank, first = rank + 1, 0
            elif c.kind == "stop":
                sentence, lead, lead_time = sentence + 1, [], []
            elif c.kind == "first":
                first = 1
            elif c.kind in ("rules", "there", "loose", "nothing"):
                self.rules |= c.kind == "rules"
                if c.text == "other" and not any(x.kind in ("relation", "time", "early", "late") for x in clauses[:n]):
                    raise _Ask("Which one can wait, and until when?")
                if c.kind == "there":
                    self.find(c.place)
            elif c.kind == "look":
                self.last_gauge = str(c.text or "")
                if c.when:
                    got = self.when(c)
                    last_if = got if isinstance(got, When) else None
            elif c.kind == "reason":
                self.notes.append(f'passed over "{c.text}"')
            elif c.kind == "also":
                also = True
            elif c.kind == "anyway":
                lead = []
            elif c.kind == "both":
                if not (self.events or self.bans or self.relations):
                    raise _Ask("What does that cover?")
                self.both = True
            elif c.kind == "relation":
                here_clause = self.events[-1].clause if self.events and not c.lead else -1
                self.relations.append((c, tuple([a for x in ref for a in self.referred(x)] for ref in c.refs), n if c.lead else -1, here_clause))
                if c.lead:
                    self.relations[-1] = (*self.relations[-1][:2], n, sentence)
            elif c.kind in ("early", "late"):
                if not self.events:
                    raise _Ask("What should come first?")
                own = self.events[-1].clause
                self.events[-1].loose = own == 0 or clauses[own - 1].kind != "then"
                self.relations.append((replace(c, kind="relation", text="first" if c.kind == "early" else "last", refs=((),)), ([],), -1, self.events[-1].clause))
            elif c.kind == "inorder":
                in_order.add(sentence)
            elif c.kind == "so":
                if last_if is None:
                    raise _Ask("If what is so?", unfinished=True)
                lead, led = [last_if], False
            elif c.kind == "if":
                before_if = self.last_gauge
                got = self.when(c)
                if c.lead and lead and led:
                    same = isinstance(got, When) and all(isinstance(w, When) and all(k.atom[0] == "reads" for k in w.checks) for w in (*lead, got)) \
                        and self.last_gauge == before_if
                    if not same:
                        raise _Ask(f'Does the part after "{c.text}" also depend on the first condition?')
                    lead = []
                led = False
                if isinstance(got, When):
                    last_if = got
                if c.lead:
                    lead.append(got)
                    continue
                self.cover(got, here, c)
            elif c.kind == "else":
                if last_if is None:
                    raise _Ask('Otherwise than what?')
                if last_if.wait:  # "when it is green, do A; otherwise B": not something to wait for
                    for e in self.events:
                        e.when = [replace(w, wait=False) if w.key == last_if.key else w for w in e.when]
                    last_if = replace(last_if, wait=False)
                lead, led = [replace(last_if, holds=not last_if.holds)], False
            elif c.kind == "time" and c.lead:
                lead_time.append(c)
            elif c.kind == "time" and c.text == "all" and not self.events:  # "you have 30 minutes to ..."
                overall.append(c)
            elif c.kind == "time" and not here and self.both:  # "all of it has to be done", "by noon"
                self.limit(c, self.events, False)
            elif c.kind == "time":
                self.limit(c, [e for e in (self.events if c.text == "all" else here) if not e.timed], c.text != "all")
            elif c.kind == "only":  # "only do A if ...", or "only do A"
                self.only |= not any(x.kind == "if" and not x.lead for x in clauses[n:])
            elif c.kind in ("reversed", "swapped"):
                self.events = [x for e in self.events for x in self.split(e)]
                turned = [e for e in self.events if e.sentence == max(x.sentence for x in self.events)]
                if len(turned) < 2 or any(e.when or e.message for e in turned):
                    raise _Ask("Which order do you mean?")
                listed = turned[::-1] if c.kind == "reversed" else [*turned[:-2], turned[-1], turned[-2]]
                low = min(e.rank for e in turned)
                for k, e in enumerate(listed):
                    e.rank = low + k / 100
            elif c.kind == "between":  # "A, then B, and C in between"
                if len(here) != 3 or here[0].rank >= here[1].rank:
                    raise _Ask("Between which two?")
                here[2].rank = (here[0].rank + here[1].rank) / 2
            elif c.kind == "order":
                if not here and self.events:  # "A, B and C. Follow this order."
                    sentence_before = max(e.sentence for e in self.events)
                    here = [e for e in self.events if e.sentence == sentence_before]
                self.events = [x for e in self.events for x in (self.split(e) if e in here else [e])]
                here = [e for e in self.events if e.sentence == (here[-1].sentence if here else sentence)]
                if len(here) < 2:
                    raise _Ask("In which order?", unfinished=True)
                for k, e in enumerate(here):
                    e.rank += k / 100
            elif c.kind == "ban":
                if lead or lead_time:
                    raise _Ask("Does that hold only then, or all the time?", unfinished=clauses[n - 1].kind == "else" and c.text == "touch")
                self.bans.append((c, self.ban(c)))
                if c.things and not any(r.others for r in c.things):
                    self.last = ()  # "it" could now be either
                    self.ruled_out = tuple(sorted({o for r in c.things for o in (self.ruled_out if r.pronoun else r.fits)}))
            else:
                self.ruled_out = ()
                if first and any(e.sentence >= 0 for e in self.events) and first == 2:
                    rank, first = rank + 1, 0
                first = 2 if first == 1 else first
                event = _Event(n, sentence, rank + c.shift / 2, whole=any(r.count == "all" and not r.counted for r in c.things))
                before = len(self.events)
                self.events.append(event)
                if c.kind == "message":
                    event.message, event.rank = str(c.text), event.rank + 0.25
                else:
                    self.do(c)
                    if not event.atoms:
                        del self.events[before]
                        continue
                led = True
                event.extra, also = also, False
                if c.kind == "act" and any(g.after in {n for a in event.atoms for n in a[1].split("|")} for g in self.v.gauges.values()):
                    self.last_gauge = ""  # "run the tests. If they pass": the new result
                if self.again(event, clauses[n - 1].kind if n else "", c):
                    continue
                if False in lead:
                    del self.events[before]
                    self.made -= set(event.atoms)
                    continue
                event.when += [w for w in lead if isinstance(w, When)]
                for t in lead_time:
                    self.limit(t, [event], False)
        if self.waiting:
            raise _Ask(f"What should happen with {next(iter(self.waiting.values()))}?", unfinished=True)
        if not any(e.atoms for e in self.events) and not self.both and not any(c.text in ("first", "last", "second") for c, *_ in self.relations):
            raise _Ask("What should be moved, and where to?" if not self.v.acts else "What should I do?", unfinished=True)
        for c in overall:
            self.limit(c, self.events, False)
        for k in in_order:
            for x, e in enumerate(e for e in self.events if e.sentence == k):
                e.rank += x / 100
        self.relate()
        self.settle()
        if not any(e.atoms for e in self.events):
            raise _Ask("What should I do?")

    def referred(self, c: _Clause) -> list[_Ask | tuple[str, ...]]:
        """As ``atoms_of``, but what cannot be found yet may still be asked for later in the text."""
        try:
            return list(self.atoms_of(c)) if c.kind != "about" else [("\0", c)]  # type: ignore[list-item]
        except _Ask as ask:
            return [ask]

    def again(self, event: _Event, before: str, c: _Clause) -> bool:
        """Work that was asked for already: what is said about it now belongs to the first time."""
        old = [e for e in self.events if e is not event and set(e.atoms) & set(event.atoms)]
        if any(r.only for r in c.things) and any(set(e.atoms) - set(event.atoms) for e in old):  # "update the pages. Update only the glossary."
            raise _Ask("Only what you named again, or all of it?")
        if not old or not {a for a in event.atoms} <= {a for e in old for a in e.atoms} or event.atoms[0][0] not in ("did", "got"):
            return False
        if before == "then" and not c.shift:
            raise _Ask("Should I do the same thing twice?")
        self.events.remove(event)
        new = []
        for e in self.events:
            for x in self.split(e) if e in old else [e]:
                if set(x.atoms) & set(event.atoms):
                    if c.shift:  # "do B after doing A", with A asked for earlier
                        rel = _Clause("relation", text="after" if c.shift < 0 else "before", refs=((), ()), lead=c.shift > 0)
                        self.relations.append((rel, ([], list(event.atoms)), event.clause if c.shift > 0 else -1,
                                               event.sentence if c.shift > 0 else self.events[-1].clause))
                    else:
                        x.sentence, x.clause, x.asked_if, x.timed = event.sentence, event.clause, False, False
                new.append(x)
        self.events = new
        if not c.shift:  # it is what was spoken of last
            self.events.sort(key=lambda e: e.clause)
        return True

    def relate(self) -> None:
        """Order and times that were given for work named somewhere else."""
        if not self.relations:
            return
        self.events = [x for e in self.events for x in (self.split(e) if e.atoms else [e])]
        edges: list[tuple[_Event, _Event]] = []
        for c, refs, lead, where in sorted(self.relations, key=lambda r: r[0].text == "second"):
            found = []
            for k, ref in enumerate(refs):
                if k and lead >= 0 and not ref:  # "before that, ..."
                    here = [e for e in self.events if e.clause < lead]
                elif c.kind == "relation" and not ref:  # the work that it stands next to
                    here = [e for e in self.events if (e.sentence == where and e.clause > lead if lead >= 0 else e.clause == where)]
                else:
                    here = [e for a in ref for e in self.meant(a, c, k)]
                if not here:
                    raise _Ask("What should come first?")
                found.append(here)
            if c.text == "time":
                self.limit(c, found[0], False)
                for e in found[0]:
                    e.timed = True
                continue
            one = found[0]
            other = found[1] if len(found) > 1 else [e for e in self.events if all(e is not x for x in one)]
            if len(found) > 1 and any(a is b for a in one for b in other):
                raise _Ask("Which should come first?")
            if c.text == "second" and (len(one), len(other)) != (1, 1):
                raise _Ask("Second after what?")
            edges += [(a, b) if c.text in ("before", "first") else (b, a) for a in one for b in other if a is not b]
        if not edges:
            return
        edges += [(a, b) for a in self.events for b in self.events if a.rank < b.rank - 0.001 and not (a.loose or b.loose)]
        depth = {id(e): 0.0 for e in self.events}
        for _ in range(len(self.events) + 1):
            changed = False
            for a, b in edges:
                if depth[id(b)] < depth[id(a)] + 1:
                    depth[id(b)], changed = depth[id(a)] + 1, True
            if not changed:
                break
        else:
            raise _Ask("The order you give contradicts itself. What should come first?")
        for e in self.events:
            e.rank = depth[id(e)]

    def meant(self, a: Any, c: _Clause, place: int) -> list[_Event]:
        if isinstance(a, _Ask):
            raise a
        named = a[0] == "\0"
        wanted = self.atoms_of(a[1]) if named else [a]
        found = [e for e in self.events if any(e.atoms and (e.atoms[0] == w or w[0] == "did" == e.atoms[0][0] and set(
            w[1].split("|")) & set(e.atoms[0][1].split("|")) or w[0] == "did" and e.atoms[0][0] == "got" and any(
            x.name in w[1].split("|") and e.atoms[0][1] in x.gives for x in self.v.acts)) for w in wanted)]
        if found:
            return found
        if not self.both and (place or named):  # "after the backup", and nobody asked for one
            words = " and ".join(_say(w).replace("_", " ") for w in wanted)
            answer = self.answers.get(words)
            if answer != "do it too":
                raise _Ask(f'You did not ask for this yourself: {words}. Should I do it too, or wait until it has been done?', ("do it too", "wait"), words)
        event = _Event(1000 + len(self.events), 1000, 0, list(wanted), loose=True)
        self.events.append(event)
        return [event]

    def cover(self, got: When | bool, here: list[_Event], c: _Clause) -> None:
        """An "if" at the end: does it go with all of the sentence, or only with its last part?"""
        free = [e for e in here if not e.asked_if]
        if not free:
            raise _Ask(f'What depends on "{c.text}"?')
        if isinstance(got, When):  # work that the condition itself needs cannot depend on it
            free = [e for e in free if not any(k.needs & _names(e.atoms) for k in got.checks) or e is free[-1]]
        last = [e for e in free if e.rank >= free[-1].rank - 0.3]
        last = last[-1:] if last[-1].extra else last
        if len({e.clause for e in last}) > 1:
            options = ("all of it", "only the last part")
            answer = self.answers.get(str(c.text))
            if answer not in options:
                raise _Ask(f'Does "{c.text}" go with all of it, or only with the last part?', options, str(c.text))
            last = last[-1:] if answer == options[1] else last
        for e in last:
            e.asked_if = True
            if isinstance(got, When):
                e.when.append(got)
            elif not got:
                self.events.remove(e)

    def limit(self, c: _Clause, events: list[_Event], trailing: bool) -> None:
        if c.said is None or not events:
            raise _Ask("What does that time go with?")
        try:
            after, by = window(c.said, self.now)
        except Unclear as why:
            raise _Ask(str(why)) from None
        if after and trailing:  # "do A, then B after five": A need not wait
            events = [e for e in events if e.rank >= events[-1].rank - 0.3]
        elif trailing and len({e.clause for e in events}) > 1:
            self.notes.append(f'"{c.said.words}" is kept for everything in that sentence')
        for e in events:
            e.after = max(filter(None, (e.after, after)), default=None)
            e.by = min(filter(None, (e.by, by)), default=None)
            e.timed = e.timed or trailing

    def split(self, e: _Event) -> list[_Event]:
        return [replace(e, atoms=[a], when=list(e.when)) for a in e.atoms] or [e]

    def about(self, atom: tuple[str, ...]) -> set[str]:
        """The things that a fact is about."""
        if atom[0] in ("did", "got"):
            return {a.thing for a in self.v.acts if a.name in atom[1].split("|") or atom[0] == "got" and atom[1] in a.gives}
        return {atom[1]}

    # -- limits and work together
    def covers(self, ban: set[tuple[str, ...]], atom: tuple[str, ...]) -> bool:
        """Does the ban rule out every way to reach this?"""
        if atom[0] in ("did", "got"):
            ways = [a for a in self.v.acts if a.name in atom[1].split("|") or atom[0] == "got" and atom[1] in a.gives]
            return all(any(("act", n) in ban for n in (a.name, *a.also)) for a in ways)
        if len(atom) == 2:
            return atom in ban or ("touch", atom[1]) in ban
        return bool({("touch", atom[1]), ("move", atom[1]), ("move", *atom[1:]), ("move", "", atom[2])} & ban)

    def settle(self) -> None:
        """Bans with an end become conditions; contradictions become questions."""
        if self.only:
            rest = _Clause("ban", (_Ref("anything else", others=True),), text="touch")
            self.bans.append((rest, self.ban(rest)))
        kept: list[tuple[_Clause, set[tuple[str, ...]]]] = []
        for c, ban in self.bans:
            for e in self.events if not (c.when or c.said) else ():  # "delete the files, but not the logs"
                left = [a for a in e.atoms if not self.covers(ban, a)]
                if e.whole and left:
                    e.atoms = left
            hit = [e for e in self.events if any(self.covers(ban, a) for a in e.atoms) or e.message and ("message",) in ban]
            if not (c.when or c.said):
                if hit:
                    raise _Ask("You ask for something and also rule it out. Which is right?")
                kept.append((c, ban))
                continue
            if not hit and self.both and str(c.text).startswith("act"):  # "not A until B. I need both"
                atoms = self.work(_Clause("act", c.things, c.place, str(c.text)[4:]))
                hit = [_Event(1000 + len(self.events), 1000, 0, atoms)]
                self.events += hit
                for check in self.checks(c.when) if c.when else ():
                    if check.atom[0] in ("did", "got") and not any(check.atom in e.atoms for e in self.events):
                        self.events.append(_Event(1000 + len(self.events), 1000, 0, [check.atom]))
            if not hit:
                if c.lead:  # "do not do it unless ..." and nobody asked for it
                    raise _Ask("Should I do that once it is allowed, or not at all?")
                kept.append((c, ban))
                continue
            self.events = [x for e in self.events for x in (self.split(e) if e in hit else [e])]
            hit = [e for e in self.events if any(self.covers(ban, a) for a in e.atoms) or e.message and ("message",) in ban]
            if c.said:
                self.limit(c, hit, False)
            else:
                got = self.when(c)
                for e in hit:
                    if isinstance(got, When):
                        e.when.append(got)
                    elif not got:
                        self.events.remove(e)
        self.bans = kept
        for e in self.events:  # what a condition needs or waits for comes before what depends on it
            for w in e.when:
                for other in self.events:
                    if other is e or any(x.key == w.key for x in other.when) or other.rank != e.rank and not other.message:
                        continue
                    touched = {k.atom[1] for k in w.checks if k.atom[0] not in ("reads", "=", "did", "got")}
                    if touched & {a[1] for a in other.atoms} and not w.wait:
                        raise _Ask(f'Should I check "{w.words}" before or after the rest?')
        for n, e in enumerate(self.events):
            for other in self.events[n + 1:]:
                if not e.excludes(other):
                    self.agree(e, other)
            self.agree(e, e)

    def agree(self, e: _Event, other: _Event) -> None:
        for a in e.atoms:
            for b in other.atoms:
                if a[0] == "did" and b[0] == "did" and e is not other and set(a[1].split("|")) & set(b[1].split("|")) and e.rank != other.rank:
                    raise _Ask("Should I do the same thing twice?")
                if e.rank == other.rank and self.clash(a, b):
                    if len(a) == 3:
                        raise _Ask(f"Where should {a[1]} end up?", (a[2], b[2]))
                    raise _Ask(f"Should {a[1]} end up {b[0]} or {a[0]}?", (b[0], a[0]))

    def clash(self, a: tuple[str, ...], b: tuple[str, ...]) -> bool:
        if a[0] in ("did", "got") or b[0] in ("did", "got") or a[1] != b[1] or a == b:
            return False
        if len(a) != len(b):
            return False
        return len(a) == 3 or any(s.relation == a[0] and b[0] in s.undone_by or s.relation == b[0] and a[0] in s.undone_by
                                  for s in self.v.states)

    def request(self, text: str, policy: Mapping[str, Any] | None, policy_text: tuple[str, str] | None) -> Request:
        events = sorted(self.events, key=lambda e: e.rank)
        steps: list[Step] = []
        for e in events:
            ends = frozenset(a for before in events if before.rank < e.rank for a in before.atoms for b in e.atoms if self.clash(a, b))
            message = e.message
            if message == DEFAULT_MESSAGE and any(o.atoms and o.rank > e.rank for o in events):
                done = sorted({_say(a) for o in events if o.rank < e.rank for a in o.atoms})
                if not done:
                    raise _Ask("What should the message say?")
                message = f"Finished so far: {', '.join(done)}."
            step = Step(frozenset(e.atoms), message, e.rank, tuple(e.when), e.after, e.by, ends)
            last = steps[-1] if steps else None
            # Acts stay apart, so that they are done in the order they were said, wherever that is left open.
            if last and not self.v.acts and not message and not last.message and (last.rank, last.when, last.after, last.by) == (step.rank, step.when, step.after, step.by):
                steps[-1] = replace(last, goal=last.goal | step.goal, ends=last.ends | step.ends)
            else:
                steps.append(step)
        messages = [s.message for s in steps if s.message]
        if len(messages) > 1 and len({(s.rank, s.when) for s in steps if s.message}) < len(messages):
            raise _Ask("Only one message can be sent. What should it say?")
        final: set[tuple[str, ...]] = set()
        for s in steps:
            if not s.when:
                final = (final - s.ends) | s.goal
        never = tuple(sorted({b for c, ban in self.bans for b in self.never(c, ban)}, key=repr))
        plain = [s for s in steps if s.goal]
        simple = not self.v.acts and len(plain) == 1 and len(messages) <= 1 and not any(s.when or s.after or s.by for s in steps)
        ranks = {r: k for k, r in enumerate(sorted({s.rank for s in steps}))}
        return Request(text, frozenset(final), tuple(self.facts.values()), policy, policy_text,
                       messages[-1] if messages and not steps[-1].when else "",
                       () if simple else tuple(replace(s, rank=ranks[s.rank]) for s in steps), never)

    def never(self, c: _Clause, ban: set[tuple[str, ...]]) -> Iterable[Ban]:
        what = str(c.text)
        words = " ".join(filter(None, (what.partition(" ")[2] or (what if what in ("move", "touch") else ""), *(r.phrase for r in c.things), c.place.phrase)))
        if acts := frozenset(b[1] for b in ban if b[0] == "act"):
            yield Ban(acts, "did", words=words)
        if ("message",) in ban:
            yield Ban(message=True, words="send a message")
        for kind in ("move", "touch"):
            if things := frozenset(b[1] for b in ban if b[0] == kind and len(b) == 2):
                yield Ban(things, moves_only=kind == "move", words=words)
        for place in sorted({b[2] for b in ban if b[0] == "move" and len(b) == 3}):
            yield Ban(frozenset(b[1] for b in ban if b[0] == "move" and b[2:] == (place,) and b[1]), place=place, words=words)
        for relation in sorted({b[0] for b in ban} - {"act", "message", "move", "touch"}):
            yield Ban(frozenset(b[1] for b in ban if b[0] == relation), relation, words=words)


def _names(atoms: Iterable[tuple[str, ...]]) -> set[tuple[str, ...]]:
    """The facts, with "either of these acts" taken apart."""
    return {(a[0], n) if a[0] == "did" else a for a in atoms for n in a[1].split("|")}


def _tell(check: Check) -> str:
    a = check.atom
    said = " ".join(a[1:]) if a[0] in ("reads", "=") else f"{_say(a)} is done" if a[0] in ("did", "got") else _say(a)
    return said if check.holds else f"not ({said})"


def _say(atom: tuple[str, ...]) -> str:
    return " or ".join(atom[1].split("|")) if atom[0] in ("did", "got") else f"{atom[1]} {' '.join((atom[0], *atom[2:]))}"


def read(text: str, vocab: Vocabulary, *, policy: Mapping[str, Any] | None = None,
         policy_text: tuple[str, str] | None = None, answers: Mapping[str, str] | None = None,
         now: datetime | None = None) -> Reading:
    """The one thing the text asks for, or the question that has to be settled first.

    ``policy`` is the site's own rules; it is always checked when given. ``answers`` settles an earlier question:
    {"table": "coffee_table"}, with ``Reading.phrase`` as the key. ``now`` is the time, with its time zone; without it, a
    request that names a time is a question.
    """
    if now is not None and now.tzinfo is None:
        raise ValueError("now needs a time zone")
    text = _lines(text)
    if not text.strip() or len(text) > MAX_CHARS:
        return Reading(None, "What should be done?" if not text.strip() else "Please give one short request.")

    def understand(words: str, wide: bool) -> tuple[Reading, bool]:
        return _understand(text, _Parser(words, vocab, wide), policy, policy_text, answers or {}, now)

    got, stuck = understand(text, False)
    if stuck and vocab.acts:  # other ways to say it, only for what could not be read as it stands
        other, still = understand(reword(text), True)
        if not still:
            return other
    return got


def _understand(text: str, parser: _Parser, policy: Mapping[str, Any] | None, policy_text: tuple[str, str] | None, answers: Mapping[str, str],
                now: datetime | None) -> tuple[Reading, bool]:
    """The reading, and whether the words themselves were the problem."""
    if any(t.low == "?" for t in parser.toks) and not {t.low for t in parser.toks} & {"can", "could", "would", "will", "mind", "please"}:
        return Reading(None, "Is that a question, or should I do it?"), True
    readings = list(islice(parser.readings(), MAX_READINGS + 1))
    if not readings:
        rest = parser.words(parser.far, len(parser.toks))
        return Reading(None, f'I could not work out "{rest.rstrip(" .!?,;")}".' if re.search(r"\w", rest)
                       else "What should be moved, and where to?" if not parser.v.acts else "I could not work out how the parts of this belong together."), True
    if len(readings) > MAX_READINGS:
        return Reading(None, "This is too long for me to read safely. Please split it up."), False
    meanings: list[tuple[Request, tuple[str, ...]]] = []
    asks: list[_Ask] = []
    for clauses in dict.fromkeys(readings):
        meaning = _Meaning(parser.v, answers, now)
        try:
            meaning.run(clauses)
            if meaning.rules and policy is None:
                raise _Ask("You asked for the rules to be checked, but I was given none. Is this allowed?")
            request = meaning.request(text, policy, policy_text)
        except _Ask as ask:
            asks.append(ask)
            continue
        if all(request != other for other, _ in meanings):
            meanings.append((request, tuple(dict.fromkeys(meaning.notes))))
    if meanings:
        asks = [a for a in asks if not a.unfinished]
    if asks:
        best = max(asks, key=lambda a: len(a.options))
        return Reading(None, best.question, best.options, best.phrase), all(a.unfinished or a.unknown for a in asks)
    if len(meanings) > 1:
        return Reading(None, "I can read this in more than one way. Which is right?", tuple(describe(r) for r, _ in meanings)), False
    return Reading(meanings[0][0], notes=meanings[0][1]), False


def _lines(text: str) -> str:
    """A list written on separate lines, as sentences; a numbered one is in that order."""
    number = r"(?:step\s+)?(\d{1,2})\s*[.):]\s+"
    lines = [x.strip() for x in text.strip().splitlines() if x.strip()]
    if len(lines) == 1:  # "1. Do this. 2. Do that."
        lines = [x.strip() for x in re.split(rf"(?=(?:^|(?<=\s)){number.replace('(', '(?:', 1).replace('(?:?:', '(?:').replace(r'(\d{1,2})', r'\d{1,2}')}(?=[A-Za-z]))",
                                             lines[0], flags=re.IGNORECASE) if x.strip()]
    found = [re.match(number, x, re.IGNORECASE) for x in lines]
    counted = [int(m[1]) for m in found if m]
    numbered = len(counted) > 1 and counted == list(range(1, len(counted) + 1))
    out = []
    for line, m in zip(lines, found, strict=True):
        if numbered and m:
            line = ("First, " if m[1] == "1" else "Then, ") + line[m.end():]
        line = re.sub(r"^[-*\u2022]\s+", "", line)
        out.append(line if re.search(r"[.!?:;,]$", line) or len(lines) == 1 else line + ".")
    return " ".join(out)


def act_rules(vocab: Vocabulary) -> list[tuple[Any, frozenset, frozenset, frozenset]]:
    """The acts of a site as steps ("do", name) for the planner, with everything that happens along with each."""
    out: list[tuple[Any, frozenset, frozenset, frozenset]] = []
    for act in vocab.acts:
        names = {act.name, *act.also}
        adds = {("did", n) for n in names} | {("got", g) for a in vocab.acts if a.name in names for g in a.gives}
        out.append((("do", act.name), frozenset(), frozenset(adds), frozenset()))
    return out


def carry_out_text(agent: JoinedAgent, text: str, vocab: Vocabulary, rephrase: Callable[..., Reading] | None = None,
                   **options: Any) -> Result:
    """Read the text and let the agent do it. ``options`` go to ``read``. Nothing is touched unless it was understood.

    The safety check sees the text first, so a message that needs a person is never answered with "which box?".
    ``rephrase`` gets what could not be read (see request_rephraser); without it no model is involved.
    """
    if route := agent.safety(text):
        return Result("ask", f"safety: {route}")
    reading = read(text, vocab, **options)
    if reading.request is None and rephrase:
        reading = rephrase(text, vocab, reading, options.get("now"))
    if reading.request is None:
        listed = f" ({', '.join(reading.options)})" if reading.options else ""
        return Result("ask", reading.question + listed)
    result = agent.run(reading.request)
    result.trace[:0] = [f"understood: {describe(reading.request)}", *(f"note: {n}" for n in reading.notes)]
    return result


def describe(request: Request) -> str:
    """The request in plain words, to show before the work starts."""
    facts = {f.name: f'the answer to "{f.question.replace("{who}", f"{f.who.of}'s {f.who.relation}" if f.who else "")}"'
             for f in request.facts}

    def goal(atoms: Iterable[tuple[str, ...]]) -> str:
        return "; ".join(f"{a[1]} {a[0]} {facts.get(a[2], a[2])}" if len(a) == 3 else _say(a) if a[0] in ("did", "got") else f"{a[1]} {a[0]}"
                         for a in sorted(atoms))

    if not request.steps:
        return goal(request.goal) + (f'; then send "{request.message}"' if request.message else "") + _never(request)
    parts, last = [], None
    for s in request.steps:
        limits = [f"{'once' if w.wait else 'if' if w.holds else 'unless'} {w.words}" for w in s.when]
        limits += [f"{word} {t:%a %d %b %H:%M}" for word, t in (("not before", s.after), ("no later than", s.by)) if t]
        said = goal(s.goal) if s.goal else f'send "{s.message}"'
        joined = "" if last is None else "; then " if s.rank != last else "; "
        parts.append(joined + said + (f" ({', '.join(limits)})" if limits else ""))
        last = s.rank
    return "".join(parts) + _never(request)


def _never(request: Request) -> str:
    return "".join(f"; never: {b.words}" for b in request.never)
