"""Hands-on lab experiments with a model's help. The model proposes what to do; Solaceo moves about, refuses and checks.

* Solaceo itself: looks through the building first, finds the way to a room, notices when an action was not understood.
* The model says what the request demands (language) and proposes the next actions (reasoning).
* Focusing on a thing is final: a wrong one cannot be taken back. If the request itself says which thing is next, by the very name, that decides and no model is asked. Otherwise a
  second, separate question, which does not show the proposal, has to name the same thing. Where the request says "if", it also has to say that enough is known.
* If the request says "First, focus on", nothing that changes the lab is done before that: a thing changed too early is no longer the thing asked for.
* When the lab asks which of several things is meant, Solaceo answers by itself if they are alike, if the action named what the thing holds, or if one of them is in its hands. Otherwise
  the model chooses. For a focus the question is dropped and an exact name is needed.
* After every round Solaceo shows what has changed in the room and in its hands. Looking costs no time in the lab. "wait until THING changes" stops as soon as it does.
* "Done" needs, for every sentence of the request, words that the lab really said in answer to an action of its own. Solaceo splits the request itself and
  looks the words up in its own record, so a model that forgets a demand or makes up evidence does not get through. Of several sentences with "if", one has to be
  carried out in full; for the others any words of the lab do. Whether true words really show what the sentence asks for is only checked by the names in it. That
  is weaker than a measurement.
"""
from __future__ import annotations

import re
from collections import Counter, deque
from collections.abc import Callable
from typing import Any

from .model_help import LANGUAGE, REASONING, TEXT, Helper, form, rows
from .permissions import Gate
from .second_look import objection
from .tool_reliability import Tool, ToolRunner

Call = Callable[..., Any]
STEPS, CALLS, EXPLORE, SEARCH, ROUNDS, SHOWN = 145, 235, 60, 25, 20, 500
_DOOR = re.compile(r"door to the ([\w ]+?)(?: \((?:that is )?(open|closed)\))?\s*$", re.MULTILINE)
_SHUT = re.compile(r"\bThe ([\w ]+?) door is closed", re.IGNORECASE)
_NAMED = re.compile(r"\b(?:focus on|boil|melt|freeze|change the state of matter of|melting point of|temperature of|determine if) (?:the |an? |some )?([\w ]+?)(?: is\b.*|,.*| in .*| with .*| to .*)?[.!]?$", re.IGNORECASE)
_NOT_UNDERSTOOD = re.compile(r"no known action|unknown action|ambiguous request|not sure how|can't|cannot|not possible|doesn't|isn't", re.IGNORECASE)

_SERIES = re.compile(r"\b(?:stages|phases)\b|\bfrom (?:the )?\w+ to (?:the )?(?:latest|last|oldest|youngest|largest|smallest|highest|lowest)\b", re.IGNORECASE)
_CHANGE = re.compile(r"(boil|melt|freeze|change the state of matter of) (?:the |some )?(.+?)[.!]?$", re.IGNORECASE)
_MADE = re.compile(r"\b(?:create|make|mix) (?:the substance )?(?:the |an? |some )?['\"]?([\w -]+?)['\"]?[.!]?$", re.IGNORECASE)
_ANY = {"the", "a", "an", "substance", "thing", "object", "one", "it", "grown", "new", "final", "right"}  # words that name nothing
_KINDS = {"living", "non-living", "nonliving", "plant", "animal", "life", "stage", "baby", "adult", "paint", "color", "intermediate", "with", "inclined", "plane", "fruit", "grown", "seed", "seeds", "that", "which"}
_HARMLESS = re.compile(r"(?:open|close|look|inventory|pick up|put down|drop|read|examine|focus)\b|\d+$", re.IGNORECASE)
_STATEMENT = re.compile(r"(?:the|an?|this|these|those|there|for|it)\b.*\b(?:is|are|can|may|might|will)\b|\w+ (?:is|are|can|may|might|will)\b", re.IGNORECASE)

ABOUT = ("About this lab: it shows things by their own name and never says what kind of thing they are (a tree is a plant, a frog is an animal). If several things fit the request and it "
         "does not tell them apart, any one of them will do: take one. What the lab cannot show (which animal lives longest) you decide from general knowledge. Meet the demands in the order given, and focus on a thing the request names as soon as you have found it. For electricity use the action \"circuit "
         "SOURCE, THING, THING, ...\", for example \"circuit battery, red wire, buzzer, blue wire\": it frees these things from earlier connections, connects them in a closed loop in the right "
         "direction and shows whether they are on. \"compare the inclined planes\" lets the same block down each of them and tells where it goes quickest. Put a wire between any two things. To find out whether a thing conducts, pick it up, go where a battery and wires are and say \"test whether THING conducts\": that makes a loop "
         "with it and one without it and tells the result. Single connections go like \"connect red wire terminal 1 to battery anode\", and only whole things can be disconnected. Tell things of the same name apart by what they hold, for example \"pour cup containing salt in jug\". "
         "If the lab asks which of several things you mean, answer with the number alone. Some devices are broken: then use another, "
         "also in another room. Making something new is simple here: pour or move the ingredients into one empty container, then \"mix CONTAINER\" (blue and yellow "
         "paint give green); a recipe may lie about to be read. To put a thing into or onto another say \"move THING to PLACE\"; \"put down\" leaves it on the floor. To heat a thing, put it in a metal pot on a stove that is on, or in an oven or a furnace that is on (a furnace is the hottest); to cool it, put it in a freezer. "
         "What is liquid already must be frozen first before it can be melted, and what is solid melted before it can be frozen. "
         "To measure a temperature pick up the thermometer, go to the thing and say \"use thermometer on THING\". "
         "Seeds grow in a pot with soil and water, need water again and again, and only bear fruit if bees can fly from flower to flower. Every turn counts: give all the actions you are sure of at once.")
SPEAKS = ("How this lab speaks: \"focus on X\" hands X in as the answer and is final. It shows things by name and never says what kind they are (a tree is a plant, a frog is an animal). "
          "What stands in brackets lies in the thing before it. It never says that a task is done. It is a simple simulation: judge by its own words and not by what a real laboratory would need. "
          "Putting ingredients together and mixing them is its chemistry, a bulb that is on has a working circuit, and a thing that was picked up or focused on has been found. What stands in a pot or box goes wherever that is moved. "
          "An attempt that did not work and was then done in the right way is no fault. It draws no conclusions either: which animal lives longest, or what is alive, you check with what you know yourself, "
          "and that the lab does not say so is no fault.")
MEANT = form(explained=rows(TEXT, 12))
NEXT = form(thought=TEXT, actions=rows(TEXT, 10), finished={"type": "boolean"}, evidence=rows(form(demand={"type": "integer"}, quote=TEXT), 12))
WHICH = form(thought=TEXT, thing=TEXT, known_well_enough={"type": "boolean"})


def parts(request: str) -> list[str]:
    """The sentences of a request that ask for something, by rule. Conditions stay in, they need evidence too. A mere statement ("Seeds are in the kitchen") does not."""
    said = [re.sub(r"^(your task is to|first|then|next|finally|lastly)\b[, ]*", "", s.strip(), flags=re.IGNORECASE) for s in re.split(r"(?<=[.!?])\s+|\n+", request)]
    return [s for s in said if len(s.split()) > 1 and not _STATEMENT.match(s)]


_OPTION = re.compile(r"^\s*(\d+):\s*(.+?)\s*$", re.MULTILINE)
_HOLDS = re.compile(r"\b((?:[\w-]+ )?[\w-]+) \(containing ([^()]+)\)")
_BY_CONTENT = re.compile(r"\b([\w-]+(?: [\w-]+)?) containing (?:an? |the |some )?([\w-]+(?: [\w-]+){0,2}?)(?= (?:in|into|to|on|onto|with|from)\b|$)", re.IGNORECASE)
_LOOP = re.compile(r"circuit(?: of| with)?:? (.+,.+)$", re.IGNORECASE)
_PUT = re.compile(r"^(?:put(?: down)?|place|insert) (?:the )?(.+?) (?:in|into|inside|on|onto|on top of) (?:the )?(.+)$", re.IGNORECASE)
_ENDS = re.compile(r"connect (.+?) (anode|cathode|terminal \d) to (.+?) (anode|cathode|terminal \d)", re.IGNORECASE)
_APART = re.compile(r"^disconnect (?:the )?(.+?)(?: (?:anode|cathode|terminal \d))?(?: (?:from|and) .+)?$", re.IGNORECASE)
_CONDUCTS = re.compile(r"(?:test|check|determine|find out) (?:whether|if) (?:the |an? )?(.+?) (?:conducts(?: electricity)?|is (?:an? )?(?:electrically )?conducti(?:ve|ng))[.!]?$", re.IGNORECASE)
_NOT_CONDUCTING = re.compile(r"\bnon-?conducti|\bnot (?:electrically )?conducti|\binsulat", re.IGNORECASE)
_CONTENTS = re.compile(r"\b(?:the )?(?:contents?|everything) (?:of|in) (?:the )?(?=\w)", re.IGNORECASE)
_MIX_IN = re.compile(r"^mix (?!.*\bcontents?\b).+? (?:in|inside) (?:the )?(?=\w)", re.IGNORECASE)  # the lab mixes what a container holds and wants the container named
_AGE = re.compile(r"\b(?:hatchling|baby|juvenile|young|adult|old) (?=\w)", re.IGNORECASE)
_UNTIL = re.compile(r"wait until (?:the |an? )?(.+?)(?: (?:changes?|has changed|is different))?$", re.IGNORECASE)


_SLOPE = re.compile(r"\binclined planes?\b", re.IGNORECASE)
_QUICKEST = re.compile(r"\b(?:least|lowest|smallest|less|lower) friction|\b(?:steepest|steeper|(?:largest|greatest|highest|biggest) angle)", re.IGNORECASE)
_SLOWEST = re.compile(r"\b(?:most|highest|greatest|largest|more|higher) friction|\b(?:shallowest|shallower|least steep|flattest|(?:smallest|lowest|least) angle)", re.IGNORECASE)


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9.-]+", " ", text.lower()).strip()


def _words(thing: str) -> str:
    return re.sub(r"^(?:the|an?) | in inventory$", "", _plain(thing))


def wanted(demands: list[str], known: set[str]) -> list[str]:
    """Things that the request calls by a name of their own and that must be somewhere. Not kinds ("a living thing") and not what is yet to be made."""
    found = [_words(m[1]) for d in demands if not d.lower().startswith("if ") for m in [_NAMED.search(d)] if m]
    made = [_words(m[1]) for d in demands if (m := _MADE.search(d))]
    return [t for t in dict.fromkeys(found) if t and t not in made and not set(t.split()) <= _ANY and not set(t.split()) & _KINDS and not any(set(t.split()) & set(m.split()) for m in made) and t not in known]


def named_next(demands: list[str], focused: list[str]) -> str:
    """The thing that the request tells to focus on next, by its own words. Empty if it does not say so without an "if". "When you are done, focus on the green paint" says so
    if green paint is what was to be made: before that the lab does not know the name."""
    told = [m[1] for d in demands if (m := re.match(r"focus on (.+?)[.!]?$", d, re.IGNORECASE))]
    if len(focused) < len(told):
        return _words(told[len(focused)])
    made = {_words(m[1]) for d in demands if (m := _MADE.search(d))}
    late = [_words(m[1]) for d in demands if (m := re.search(r"\bfocus on (.+?)[.!]?$", d, re.IGNORECASE))]
    return late[len(focused)] if len(focused) < len(late) and late[len(focused)] in made else ""


class _Lab:
    def __init__(self, call: Call, gate_for: Callable[[list[Tool]], Gate]) -> None:
        self.asked, self.steps = 0, 0

        def counted(tool: str, **args: Any) -> Any:
            self.asked += 1
            return call(tool, **args)

        self.call = counted
        self.record: list[tuple[str, str, str]] = []  # action, what the lab said, in which room
        self.doors: dict[str, set[str]] = {}
        self.seen: dict[str, str] = {}
        self.shown: dict[str, list[str]] = {}  # what the model was last shown of a room and of the hands
        self.inside: dict[str, str] = {}  # what closed things in a room held when they were opened for a look
        self.told = 0  # how much of the record the model has been shown the outcome of
        self.known: set[str] = set()  # everything that could be named at some time, also what lies elsewhere now
        self.now, self.named_at = list[str](), -1
        do = Tool("do", self._do, "Do one thing in the lab.", {"properties": {"action": {"type": "string"}}, "required": ["action"]})
        self.runner = ToolRunner([do], gate=gate_for([do]), max_attempts=1)
        self.room, self.open_question = "", False
        self.look()

    def _do(self, action: str) -> Any:
        return {"told": str(self.call("do", action=action))}

    def do(self, action: str) -> str:
        if self.steps >= STEPS or self.asked >= CALLS:
            return "no steps are left, so this can't be done"
        if self.open_question and not action.isdigit():
            self._do(" ")  # drop the question, or the lab takes the action for an answer to it
        self.steps += 1
        done = self.runner.run("do", {"action": action})
        told = str(done.value["told"]) if done.value else f"not done: {done.reason}"
        self.open_question = told.lower().startswith("ambiguous")
        self.record.append((action, told, self.room))
        return told

    def act(self, action: str) -> tuple[str, str]:
        """Do one thing, and settle the lab's question which of several is meant where that needs no judgement. Gives the answer and a remark on what was chosen."""
        told = self.do(action)
        held = _BY_CONTENT.search(action)
        if held and _NOT_UNDERSTOOD.search(told) and not self.open_question:  # the lab may know the thing only without what it holds
            told = self.do(action[:held.start()] + held[1] + action[held.end():])
        if _NOT_UNDERSTOOD.search(told) and not self.open_question and (plainer := _CONTENTS.sub("", _MIX_IN.sub("mix ", action))) != action:
            told = self.do(plainer)
        if _NOT_UNDERSTOOD.search(told) and not self.open_question and (now := self.turned_into(action)):  # a caterpillar in the hand is a pupa by now
            told = self.do(now)
        if _NOT_UNDERSTOOD.search(told) and not self.open_question and _AGE.search(action):  # it has grown since it was named
            told = self.do(_AGE.sub("", action))
        if _NOT_UNDERSTOOD.search(told) and not self.open_question and (ends := _ENDS.fullmatch(action)):
            again = f"connect {self.full(_words(ends[1]))} {ends[2]} to {self.full(_words(ends[3]))} {ends[4]}"
            told = self.do(again) if again.lower() != action.lower() else told
        if (shut := re.search(r"\b(?:the )?([\w ]+?) isn't open", told, re.IGNORECASE)) and "now open" in self.do(f"open {_words(shut[1].rpartition('because ')[2] or shut[1])}"):
            again, remark = self.act(action)
            return again, "it was closed and had to be opened first" + (f"; {remark}" if remark else "")
        if not self.open_question:
            return told, ""
        asked = len(self.record) - 1
        options = [(int(n), re.sub(r"\s+", " ", t)) for n, t in _OPTION.findall(told)]
        verb = action.split()[0].lower()
        if verb in ("pick", "take"):
            options = [o for o in options if "(in inventory" not in o[1]]
        else:
            thing = [o for o in options if re.match(r"[^()]*\(in inventory", o[1])]
            if thing and not held and len({re.sub(r"^([^()]*)\([^()]*\)", r"\1", t) for _, t in options}) == 1:  # they differ only in where the first thing is: what was picked up is meant
                options = thing
            hands = max((t.count("(in inventory") for _, t in options), default=0)
            if hands and len({re.sub(r"\([^()]*\)", "", t) for _, t in options}) == 1:  # the cup to pour into is the one in the hand, too
                options = [o for o in options if o[1].count("(in inventory") == hands]
        chosen: int | None = None
        name = held[1] if held else re.split(r"\b(?:in|into|to|on|onto|with|from)\b", re.sub(r"^(?:pick up|look in|look at|\w+) ", "", action))[0].strip()
        inside = {_plain(what) for x, what in _HOLDS.findall(self.see()) if name.lower() in x.lower()}
        if options and len({t for _, t in options}) == 1 and len(inside) < 2:
            chosen = options[0][0]
        elif options and (held or len(inside) > 1 and len({t for _, t in options}) == 1):
            found: dict[int, str] = {}
            for n, _ in options:
                if len(_OPTION.findall(self.do(f"look in {name}"))) != len(_OPTION.findall(told)):  # other things to choose from, so the numbers would mean something else
                    break
                found[n] = _plain(self.do(str(n)).partition(":")[2]) or "nothing"
            if held and (fits := [n for n, what in found.items() if _plain(held[2]) in what]):
                chosen = fits[0]
            elif found:
                self.record = [r for k, r in enumerate(self.record) if k != asked]
                return told, "these hold: " + "; ".join(f"{n}: {what}" for n, what in found.items()) + f". Say which by what it holds, for example \"{verb} ... {name} containing {next(iter(found.values()))} ...\""
        if chosen is None:
            return told, ""
        if not self.open_question:
            self.do(self.record[asked][0])
            if not self.open_question:
                return self.record[-1][1], ""
        said = self.do(str(chosen))
        self.record = [r for k, r in enumerate(self.record) if k != asked]
        self.record[-1] = (action, said, self.room)  # what was meant, not the number
        return said, f"several fitted, taken: {dict(options)[chosen]}"

    def turned_into(self, action: str) -> str:
        """The action with today's name of what was picked up under an older one, if the lab leaves no doubt. Its answer to picking up gives the lasting part of the name."""
        inventory = [_words(x) for x in re.findall(r"^\s*(?:the|an?) (.+?)(?: \(.*)?$", str(self.call("inventory")), re.MULTILINE)]
        for taken, told, _ in reversed(self.record):
            thing, kind = re.match(r"(?:pick up|take) (?:the |an? )?(.+)", taken, re.IGNORECASE), re.match(r"You move the (.+?) to the inventory", told)
            if thing and kind and _words(thing[1]) not in inventory and re.search(rf"\b{re.escape(thing[1])}\b", action, re.IGNORECASE):
                fits = [x for x in inventory if set(_words(kind[1]).split()) <= set(x.split())]
                return re.sub(rf"\b{re.escape(thing[1])}\b", fits[0], action, flags=re.IGNORECASE) if len(fits) == 1 else ""
        return ""

    def see(self) -> str:
        """The room and what is carried. Costs no time in the lab."""
        return re.sub(r"\bwireits\b", "wire. its", f"{self.call('look')}\n{self.call('inventory')}")  # the lab forgets the gap when a wire is carried

    def news(self) -> str:
        """What is different in this room or in the hands since they were last shown."""
        out, places = [], []
        if self.asked < CALLS:
            places.append((self.room, self.look()))
        if any(re.match(r"pick|take|put|drop|move|pour|mix|use|eat|dunk", a, re.IGNORECASE) for a, _, _ in self.record[self.told:]) and self.asked < CALLS:
            places.append(("(hands)", str(self.call("inventory"))))
            self.record.append(("(look)", places[-1][1], self.room))
        self.told = len(self.record)
        for where, text in places:
            now = [line.strip() for line in text.splitlines() if line.strip()]
            before = self.shown.get(where, now if where == self.room else [])
            new, gone = list((Counter(now) - Counter(before)).elements()), list((Counter(before) - Counter(now)).elements())
            gone = [x for x in gone if re.split(r"[(,.]", x)[0] not in {re.split(r"[(,.]", y)[0] for y in new}]  # shown anew, only different
            if new or gone:
                out.append(("In your hands" if where == "(hands)" else f"In the {where}") + (f" now: {'; '.join(new)}" if new else "") + (f" no longer: {'; '.join(gone)}" if gone else ""))
            self.shown[where] = now
        return "\n".join(out)[:900]

    def read_recipes(self) -> None:
        """What is written down somewhere about making things is read before anything is planned."""
        start = self.room
        for room in [r for r, text in self.seen.items() if re.search(r"\brecipe\b", text, re.IGNORECASE)]:
            if room == self.room or self.go(room).startswith("now"):
                told = self.do("read recipe")
                if not _NOT_UNDERSTOOD.search(told) and not self.open_question:
                    self.inside[room] = f"{self.inside.get(room, '')}\n\t(read there: {re.sub(chr(92) + 's+', ' ', told).strip()[:600]})"
        if self.room != start:
            self.go(start)

    def circuit(self, things: list[str]) -> str:
        """Connect things into one closed loop, the source first. The lab's current leaves a source by its anode, enters a bulb, motor or switch by its cathode and leaves it by its anode.
        Wires and plain things have two terminals that are alike."""
        things = [self.full(t) for t in things]
        if twice := sorted({t for t in things if things.count(t) > 1}):
            wires = sorted(set(re.findall(r"\b[\w-]+ wire\b", _plain(self.see()))) - set(things))
            return f"no loop, nothing was connected: {', '.join(twice)} can only be in one place of the loop. Take another one there. Other wires here: {', '.join(wires) or 'none'}"
        if (at := next((k for k, t in enumerate(things) if t.endswith("switch")), 0)) and any(re.search(r"(?:bulb|buzzer|motor)$", t) for t in things[at:]):
            things = things[:1] + things[:0:-1]  # this lab's current does not get past a switch to what comes after it
        joined = " ".join(told for action, told, _ in self.record if action.startswith("connect "))
        for thing in things:
            if thing in joined.lower():
                self.do(f"disconnect {thing}")
        ends = {things[0]: ("cathode", "anode")}
        for before, thing in zip(things, things[1:] + things[:1], strict=True):
            told = ""
            for way in ((ends[thing],) if thing in ends else (("cathode", "anode"), ("terminal 1", "terminal 2"))[::-1 if thing.endswith("wire") else 1]):
                told = self.do(f"connect {before} {ends[before][1]} to {thing} {way[0]}")
                if "is now connected" in told:
                    ends[thing] = way
                    break
            else:
                return f"no loop: {before} could not be connected to {thing}: {told[:200]}"
        for thing in things:
            if re.search(r"(?:switch|generator|panel)$", thing):
                self.do(f"activate {thing}")
        self.do("wait1")
        shown = [line.strip() for line in self.see().splitlines() if any(_words(t) in _plain(line) for t in things)]
        told = "All are connected in one loop: " + ", ".join(things) + f". One moment later: {'; '.join(shown)}"
        self.record.append(("circuit " + ", ".join(things), told, self.room))
        return told

    def conducts(self, thing: str) -> str:
        """A loop with the thing, and if nothing lights, the same loop without it: only if that one works, the thing is what stops the current."""
        thing = self.full(thing)
        if known := next((told for action, told, _ in reversed(self.record) if action == f"test whether {thing} conducts" and not told.startswith("nothing")), ""):
            return f"tested already: {known}"
        if self.asked > CALLS - 45 or self.steps > STEPS - 30:  # two loops
            return "not tested: too little time is left in the lab"
        here = _plain(self.see())
        wires = list(dict.fromkeys(re.findall(r"\b[a-z]+ wire\b", here)))
        shows = next((m[0] for kind in ("light bulb", "buzzer", "motor") for m in re.finditer(rf"\b(?:(?!an?\b)[a-z]+ )?{kind}\b", here)), "")
        if not re.search(rf"\b{re.escape(thing)}\b", here) or "battery" not in here or len(wires) < 2 or not shows:
            return f"not tested: needed here are {thing}, a battery, two wires and a bulb, a buzzer or a motor"
        told = self.circuit(["battery", wires[0], shows, wires[1], thing])  # last: in this lab a wire that was once in a lit loop still feeds what comes after it
        if not told.startswith("All"):
            return told
        on = re.compile(rf"\b{re.escape(shows)}, which is on\b", re.IGNORECASE)
        if on.search(told):
            end = f"{thing} conducts: with it in the loop the {shows} is on"
        else:
            without = self.circuit(["battery", wires[0], shows, wires[1]])
            end = (f"{thing} does not conduct: with it in the loop the {shows} is off, without it the {shows} is on" if on.search(without) else
                   f"nothing is known about {thing} yet: the {shows} is off with it and also without it, so use another battery, bulb or wire")
        self.record.append((f"test whether {thing} conducts", end, self.room))
        return end

    def slopes(self) -> str:
        """The same block down every inclined plane here, with the same time on each. Says on which it is the quickest, or that nothing is known."""
        if known := next((told for action, told, _ in reversed(self.record) if action == "compare the inclined planes" and told.startswith("Quickest")), ""):
            return known
        planes = list(dict.fromkeys(re.sub(r" with an? ", " with ", _words(x)) for x in re.findall(r"\b(?:an?|the) (inclined plane(?: with an? [\w -]+? surface| [\w-]+)?)(?=[,.\n]|$)", self.look(), re.IGNORECASE)))
        shown = _plain(f"{self.see()} {self.call('inventory')}")
        block = next((m[0] for m in re.finditer(r"\b(?:(?!an?\b)[a-z]+ )?(?:block|brick)\b", shown)), "").removeprefix("a ")
        if len(planes) < 2 or not block:
            return "not compared: needed here are two inclined planes and a block or a brick"
        far = dict[str, list[int]]()  # where the block is after each moment, in percent
        for plane in planes:
            if self.steps > STEPS - 25 or self.asked > CALLS - 50:
                return "not compared: too little time is left in the lab"
            told, _ = self.act(f"pick up {block}")
            told, _ = self.act(f"move {block} to {plane}")
            if not told.startswith("You move"):
                return f"not compared: the {block} could not be put on the {plane} ({told[:150]})"
            far[plane], name = [], re.escape(plane).replace(r"with\ ", r"with\ (?:an?\ )?")
            while len(far[plane]) < 18 and 100 not in far[plane]:
                at = re.search(rf"{name}\b[^\n]*\n?[^\n]*?{re.escape(block)}[^\n]*?(?:(\d+)% down|(at the bottom)|(at the top))", str(self.call("look")), re.IGNORECASE)
                if not at:
                    return f"not compared: the lab does not show where the {block} is on the {plane}"
                far[plane].append(int(at[1]) if at[1] else 100 if at[2] else 0)
                self.do("wait1")
        moment = min(map(len, far.values())) - 1
        order = sorted(planes, key=lambda p: -far[p][moment])
        ways = ", ".join(f"{far[p][moment]}% down the {p}" for p in order)
        if len({far[p][moment] for p in order}) < len(order):
            end = f"No difference seen: after {moment} moments the {block} was {ways}"
        else:
            end = (f"Quickest on the {order[0]}, slowest on the {order[-1]}: after {moment} moments the {block} was {ways}. "
                   "The same block goes down quicker where there is less friction or a steeper angle")
        self.record.append(("compare the inclined planes", end, self.room))
        return end

    def full(self, thing: str) -> str:
        """The lab's own name for a thing that was named too shortly ("buzzer" for the only electric buzzer), if there is no doubt."""
        shown = {_words(x) for x in re.findall(rf"\b(?:an?|the) ((?:[\w-]+ ){{0,2}}{re.escape(thing)})\b", self.see(), re.IGNORECASE)}
        return next(iter(shown)) if len(shown) == 1 else thing

    def wait_until(self, thing: str) -> str:
        """Let time pass until what is shown of this thing changes, at most ten times ten moments."""
        carried = _words(thing) not in _plain(self.look())

        def about() -> list[str]:
            return [line.strip() for line in str(self.call("inventory" if carried else "look")).splitlines() if _words(thing) in _plain(line)]
        before, told = about(), ""
        for n in range(1, 11):
            told = self.do("wait")
            if _NOT_UNDERSTOOD.search(told):
                return told
            if (now := about()) != before:
                return f"after waiting {n} times: {'; '.join(now) or thing + ' is no longer shown here'}"
        return f"waited 10 times, nothing about {thing} has changed: {'; '.join(before) or 'it is not shown here'}"

    def names(self) -> list[str]:
        """What can be named now. Nothing changes without a step, so the lab is asked only once for each, and not at all when no calls are left."""
        if self.steps != self.named_at and (self.asked < CALLS or self.named_at < 0):
            self.now, self.named_at = sorted(map(str, self.call("objects"))), self.steps
            self.known.update(self.now)
        return list(self.now)

    def holds(self, thing: str) -> str:
        """What the lab now shows in this thing, if anything."""
        for told in (self.see(), *(told for _, told, _ in reversed(self.record))):
            if found := re.search(rf"\b{re.escape(thing)} \(containing (?!nothing\b)([^()\n]{{1,200}})", told, re.IGNORECASE):
                return found[1]
            if re.search(rf"\b{re.escape(thing)} \(containing nothing", told, re.IGNORECASE):
                return ""
        return ""

    def empty(self) -> list[str]:
        """Things here that are shown to hold nothing."""
        return list(dict.fromkeys(_words(x) for x in re.findall(r"\b((?:[\w-]+ )?[\w-]+) \(containing nothing\)", self.see())))

    def work(self, since: int) -> str:
        """What was done and what the lab answered, without the walking about."""
        done = list[tuple[str, str]]()
        at = ""
        for action, told, room in self.record[since:]:
            if re.match(r"\(look\)|open door|go to|\s*$", action):
                continue
            while done and (action.startswith("circuit ") and re.match(r"(?:dis)?connect |activate |wait1$", done[-1][0]) or action.startswith("test whether ") and done[-1][0].startswith("circuit ")
                            or action.startswith("compare the inclined") and re.match(r"wait1$|pick up|move ", done[-1][0])):
                done.pop()  # the single steps of what is told as one
            done.append((action, (f"(in the {room}) " if room != at else "") + told.strip()[:300]))
            at = room
        return "\n".join(f"> {action}\n{told}" for action, told in done)

    def look(self) -> str:
        text = str(self.call("look"))
        if name := re.search(r"(?:room is called|outside location is called|location is called) the ([\w ]+)", text):
            self.room = name[1].strip()
        self.doors.setdefault(self.room, set()).update(m[1].strip() for m in _DOOR.finditer(text))
        self.seen[self.room] = text
        self.record.append(("(look)", text, self.room))
        return text

    def way(self, to: str) -> list[str]:
        todo, came = deque([self.room]), {self.room: ""}
        while todo:
            here = todo.popleft()
            if here == to:
                path = []
                while came[here]:
                    path.append(here)
                    here = came[here]
                return path[::-1]
            for there in sorted(self.doors.get(here, ())):
                if there not in came:
                    came[there] = here
                    todo.append(there)
        return []

    def go(self, to: str) -> str:
        """Walk to a room, opening the doors on the way."""
        path = self.way(to)
        if not path:
            return "I know no way there." if to != self.room else "already there"
        for room in path:
            self.do(f"open door to {room}")
            self.do(f"go to {room}")
            self.look()
            if self.room != room:
                return f"I could not get from {self.room} to {room}."
        return f"now in the {to}"

    def fetch(self, action: str) -> str:
        """Go where the thing is that this action needs, if it is not here and was seen in one other room only."""
        m = re.match(r"(?:focus on|pick up|take|look at|read|examine) (?:the )?(.+)", action, re.IGNORECASE)
        name = _words(m[1]) if m else ""
        if not name or re.search(rf"\b{re.escape(name)}\b", _plain(self.see())):
            return ""
        where = [r for r in self.seen if r != self.room and re.search(rf"\b{re.escape(name)}\b", _plain(f"{self.seen[r]} {self.inside.get(r, '')}"))]
        return f"{name} was seen in the {where[0]}, so you went there first: {self.go(where[0])}" if len(where) == 1 else ""

    def explore(self) -> None:
        """Look into every room once, the nearest first, and come back."""
        start = self.room
        while self.steps < EXPLORE:
            new = [r for r in {d for doors in self.doors.values() for d in doors} if r not in self.seen]
            if not new:
                break
            nearest = min(new, key=lambda r: (len(self.way(r)) or 99, r))
            if not self.go(nearest).startswith("now"):
                self.seen.setdefault(nearest, "could not be entered")
        self.go(start)

    def search(self, things: list[str]) -> None:
        """What the request names but no room shows may be shut away: open what is closed, first where much is closed nearby, and close it again (what lies in a freezer melts otherwise)."""
        start, shut = self.room, {room: _SHUT.findall(text) for room, text in self.seen.items()}

        def missing() -> bool:
            shown = _plain(" ".join([*self.seen.values(), *self.inside.values()]))
            return any(not re.search(rf"\b{re.escape(t)}\b", shown) for t in things)

        for room in sorted((r for r in shut if shut[r]), key=lambda r: (len(self.way(r)) - 2 * len(shut[r]), r)):
            if not missing() or self.steps >= EXPLORE + SEARCH:
                break
            if room != self.room and not self.go(room).startswith("now"):
                continue
            for thing in shut[room]:
                self.do(f"open {thing}")
                if found := next((line.strip() for line in self.look().splitlines() if f"{thing} door is open" in line), ""):
                    self.inside[room] = f"{self.inside.get(room, '')}\n\t(seen in it when it was opened, now closed again: {found})"
                self.do(f"close {thing}")
                self.look()
        self.go(start)


def _state(substance: str, told: str) -> str:
    """In which state an answer shows this substance: solid, liquid, gaseous, plain (its bare name) or empty."""
    if _words(substance) in ("water", "ice", "steam"):
        found = re.search(r"\b(ice|steam|water)\b(?! (?:cream|cube))", told, re.IGNORECASE)
        return {"ice": "solid", "steam": "gaseous", "water": "liquid"}[found[1].lower()] if found else ""
    named = re.search(rf"\b(?:(solid|frozen|liquid|molten|gaseous) )?{re.escape(_words(substance))}\b", told, re.IGNORECASE)
    return "" if not named else {"frozen": "solid", "molten": "liquid"}.get((named[1] or "plain").lower(), (named[1] or "plain").lower())


def unchanged(demands: list[str], record: list[tuple[str, str, str]]) -> str:
    """Why the change of state that the request asks for was not seen to happen. The bare name says nothing about the state, only that it is another one than before."""
    asked = next((m for d in demands if (m := _CHANGE.match(d))), None)
    if not asked:
        return ""
    way, substance = asked[1].lower(), asked[2]
    seen: list[str] = []
    at = next((n for n, (action, told, _) in enumerate(record) if action.lower().startswith("focus on") and told.lower().startswith("you focus")), -1)
    if at >= 0 and _words(substance) in ("water", "ice", "steam"):  # there is water in many places: what counts is how it was where it was focused on, and what came of it after something was done
        if not any(re.match(r"(?:move|pick up|put down|pour|activate|mix|use)\b", action, re.IGNORECASE) and not _NOT_UNDERSTOOD.search(told) for action, told, _ in record[at + 1:]):
            return f"nothing was done with the {substance} after it was focused on"
        record = [r for r in record[:at] if r[2] == record[at][2] and _state(substance, r[1])][-1:] + record[at:]
    for action, told, _ in record:
        # Only looking shows a state. "You focus on the water" or "you pour the water" just repeats the name.
        state = _state(substance, told) if re.match(r"\(look\)|look|examine|inventory", action, re.IGNORECASE) else ""
        if not state and not _NOT_UNDERSTOOD.search(told) and (named := _state(substance, action)) not in ("", "plain") and _words(substance) not in ("water", "ice", "steam"):
            state = named  # "use thermometer on gaseous orange juice" was taken, so there is some
        if state and state != (seen or [""])[-1]:
            seen.append(state)
    last = seen[-1] if len(seen) > 1 else ""
    wanted = {"boil": {"gaseous"}, "melt": {"liquid", "plain"} if "solid" in seen[:-1] else {"liquid"}, "freeze": {"solid", "plain"} if "liquid" in seen[:-1] else {"solid"}}
    if last and last in wanted.get(way, {last}):
        return ""
    return f"the lab has shown the {substance} only as {', then '.join(seen) or 'nothing'}, so no {'change of state' if way.startswith('change') else way + 'ing'} was seen"


def _tested(demands: list[str], record: list[tuple[str, str, str]]) -> tuple[set[int], list[str]]:
    """Where the work asks whether a thing conducts: the demands Solaceo has seen met with its own test, and what speaks against the work, whatever words were picked.
    A lit bulb says nothing about a thing that is not in the loop."""
    met, against = set[int](), list[str]()
    for i, thing in [(i, _words(m[1])) for i, d in enumerate(demands) if (m := _CONDUCTS.match(d))]:
        if not any("connected" in told and thing in _plain(told) for _, told, _ in record):
            against.append(f"{thing} was never part of a circuit, so nothing is known about it")
        told = next((told for action, told, _ in reversed(record) if action == f"test whether {thing} conducts" and told.startswith(thing)), "")
        if not told:
            continue
        met.add(i)
        result = not told.startswith(f"{thing} does not")
        put = next((_words(m[1]) for action, said, _ in reversed(record) if "You move" in said and (m := re.match(rf"move (?:the )?{re.escape(thing)}(?: in inventory)? to (?:the )?(.+)", action, re.IGNORECASE))), "")
        cases = {k: bool(_NOT_CONDUCTING.search(d)) != result for k, d in enumerate(demands) if d.lower().startswith("if ") and "conducti" in d.lower()}
        there = [k for k in cases if put and put in _plain(demands[k])]
        if any(cases[k] for k in there):
            met |= set(cases)
        elif there:
            against.append(f"{thing} {'conducts' if result else 'does not conduct'}, so it does not belong in the {put}")
    return met, against


def _dark(demands: list[str], record: list[tuple[str, str, str]]) -> str:
    """Whatever was wired up: what the request wants to be on has to be on, by the lab's last word about it. Empty if it is, or if nothing is asked to be."""
    for thing in [_words(m[1]) for d in demands if (m := re.match(r"(?:turn on|switch on|power|light up) (.+?)(?: by\b.*| using\b.*| with\b.*)?[.!]?$", d, re.IGNORECASE))]:
        for _, told, _ in reversed(record):
            if seen := re.findall(rf"\b{re.escape(thing)}(?: \([^()]*\))?,? which is (on|off)\b", told, re.IGNORECASE):
                if seen[-1].lower() == "on":
                    break
                return f"the {thing} is off, as the lab showed it last"
        else:
            return f"the lab has not shown yet that the {thing} is on: look at it"
    return ""


def _unshown(demands: list[str], evidence: list[dict[str, Any]], record: list[tuple[str, str, str]], names: list[str]) -> list[str]:
    """The demands without evidence of their own, each with the reason."""
    out: dict[int, str] = {}
    owner: dict[int, tuple[int, int]] = {}  # answer of the lab -> the demand and quote it stands for
    fitting: dict[tuple[int, int], list[int]] = {}
    said = {i: [_plain(e["quote"]).rstrip(" .") for e in evidence if e["demand"] == i] for i in range(len(demands))}

    def found(quote: str) -> list[int]:
        return [n for n, (_, told, _) in enumerate(record) if (len(quote) >= 8 and quote in _plain(told) or quote and quote == _plain(told).rstrip(" .")) and not _NOT_UNDERSTOOD.search(told)]

    def place(who: tuple[int, int], tried: set[int]) -> bool:
        """Give this quote an answer of its own. If another quote has it, that one moves to a different answer it fits as well."""
        for n in reversed(fitting[who]):
            if n not in tried:
                tried.add(n)
                if n not in owner or place(owner[n], tried):
                    owner[n] = who
                    return True
        return False

    made = [m[1] for d in demands if (m := _MADE.search(d))]
    changed = next((m[2] for d in demands if (m := _CHANGE.match(d))), "")
    known = {w for n in names for w in _plain(n).split()}
    still = unchanged(demands, record)

    def focus_names(asked: str) -> list[str]:
        """What a thing that was focused on has to be called, as far as the request says so."""
        what = re.search(r"\bfocus on (.+?)(?: (?:of|with|in|that|which|you)\b.*)?[.!]?$", asked, re.IGNORECASE)
        if not what:
            return []
        whole = _words(what[1])
        if changed and whole in ("substance", "thing"):
            return [] if _words(changed) in ("water", "ice", "steam") else [_words(changed)]
        if whole in map(_words, made):
            return [whole]
        return [w for w in whole.split() if w in known and w not in _ANY]

    def is_product(asked: str, action: str) -> bool:
        """"Create green-blue paint. When done, focus on the green paint": the thing that was to be made, under its full name, is what a shorter name for it means."""
        short, thing = re.search(r"\bfocus on (?:the )?([\w -]+?)[.!]?$", asked, re.IGNORECASE), re.match(r"focus on (.+)", action, re.IGNORECASE)
        return bool(short and thing and _words(thing[1]) in map(_words, made) and set(_words(short[1]).split()) < set(re.split(r"[ -]", _words(thing[1]))))

    def text(action: str, told: str) -> str:
        """An action and its answer. For a focus without what the thing holds: "focus on cup containing juice" hands in the cup."""
        return _plain(f"{_BY_CONTENT.sub(r'\1', action) if action.lower().startswith('focus on') else action} {told}")

    def strays(record: list[tuple[str, str, str]]) -> list[str]:
        """What was focused on without fitting any sentence that asks for a focus. That can't be taken back, so the work is not done, whatever came after."""
        asked = [d for d in demands if "focus on" in d.lower()]
        out = []
        for action, told, _ in record:
            if re.match(r"focus on ", action, re.IGNORECASE) and told.lower().startswith("you focus on") and asked and not any(
                    all(re.search(rf"(?<![\w-]){re.escape(x)}(?![\w-])", text(action, told)) for x in focus_names(d)) or is_product(d, action) for d in asked):
                out.append(action[9:])
        return list(dict.fromkeys(out))

    for i, demand in enumerate(demands):
        asked = demand.partition(", ")[2] if demand.lower().startswith("if ") else re.sub(r", which .*", "", demand)
        named = [n for n in {_plain(n) for n in names} if len(n) > 2 and re.search(rf"\b{re.escape(n)}\b", _plain(asked))]
        named += [n for n in focus_names(asked) if n not in named]
        many = re.search(r"\b(?:the|all) ([2-9])\b", asked)
        missing, why = int(many[1]) if many else 1, "no words of the lab were given"
        for q, quote in enumerate(said[i]):
            at = found(quote)
            kind = [n for n in at if record[n][0].lower().startswith("focus on") == ("focus on" in asked.lower())]
            fits = [n for n in kind if all(re.search(rf"(?<![\w-]){re.escape(x)}(?![\w-])", f"{text(*record[n][:2])} {_plain(record[n][2])}") for x in named) or is_product(asked, record[n][0])]
            fitting[i, q] = fits
            if fits and place((i, q), set()):
                missing -= 1
            else:
                why = ("the lab did not say that" if not at else "these words are used twice" if fits else "that is not the answer to the action asked for" if not kind else
                       f"that answer does not speak of {' and '.join(sorted(named))}")
        if _CHANGE.match(demand) or changed and "state of matter" in demand:  # Solaceo has looked for itself, so the words that were picked do not matter
            missing, why = (max(missing, 1), still) if still else (0, "")
        if _SERIES.search(asked) and not many:
            missing, why = max(missing, 1), "nobody said how many there are, so it can't be shown that none is left out"
        if missing > 0:
            out[i] = why if missing == 1 else f"{missing} more are needed"
    met, against = _tested(demands, record)
    against += [dark] if (dark := _dark(demands, record)) else []
    out = {i: why for i, why in out.items() if i not in met}
    extra = strays(record)
    cases = [i for i, d in enumerate(demands) if d.lower().startswith("if ")]
    if any(i not in out for i in cases):  # the other cases did not arise
        out = {i: why for i, why in out.items() if i not in cases or not any(map(found, said[i]))}
    # "Find the oldest one. Focus on the oldest one.": what was found is what was focused on, the lab has no other words for it.
    if any("focus on" in d.lower() and i not in out for i, d in enumerate(demands)):
        out = {i: why for i, why in out.items() if not (demands[i].lower().startswith("find ") and "focus on" in " ".join(demands[i + 1:i + 2]).lower())}
    return [f"{demands[i]} ({why})" for i, why in out.items()] + [f"nothing else may be focused on, but {x} was, which is final" for x in extra] + against


def carry_out(request: str, call: Call, helper: Helper, gate_for: Callable[[list[Tool]], Gate]) -> dict[str, Any]:
    lab = _Lab(call, gate_for)
    trace: list[str] = []
    lab.explore()
    seen = _plain("\n".join(lab.seen.values()))
    if hidden := [t for t in wanted(parts(request), set()) if not re.search(rf"\b{re.escape(t)}\b", seen)]:
        lab.search(hidden)
        trace.append(f"looked into closed things for {hidden}")
    if any(_MADE.search(d) for d in parts(request)):
        lab.read_recipes()
    forms = "; ".join(f for f in call("actions") if "reset" not in f)
    explored = len(lab.record)
    demands = parts(request)
    if not demands:
        return {"status": "ask", "reason": "What exactly should be done?", "trace": trace}
    numbered = "\n".join(f"{i}. {d}" for i, d in enumerate(demands))
    said = helper.ask(LANGUAGE, f"{ABOUT}\n\nA request for this lab, sentence by sentence:\n{numbered}\n\nExplain each sentence in the same order: what has to be true in the lab for it "
                      "to be met, what must be done or known before it, and what \"it\" or \"the thing\" refers to. At most 25 words for each, and nothing of your own.", MEANT, 1000)
    trace.append(f"explained: {said['explained']}")
    listed = "\n".join(f"{i}. {d}" + (f" ({said['explained'][i]})" if i < len(said["explained"]) else "") for i, d in enumerate(demands))
    house = "\n".join(f"[{room}] {re.sub(chr(9), '  ', text + lab.inside.get(room, ''))}" for room, text in lab.seen.items())
    text = (f"You plan experiments in a simulated lab.\n\nThe request:\n{request}\n\nWhat it demands:\n{listed}\n\nEvery room, as first seen:\n{house[:16000]}\n\n"
            f"Forms of an action (OBJ is a thing by name): {forms}. \"go to ROOM\" works for any room, the doors are opened for you. Carry things by picking them "
            "up. \"look around\" shows the room again, \"look in OBJ\" what is in a thing, \"wait\" lets ten moments pass, \"wait until OBJ changes\" waits until the lab shows OBJ differently. After your actions you are shown what has changed "
            "in the room and in your hands, so don't look just for that. \"focus on OBJ\" is final: a wrong thing "
            "fails the task, so do it only when it is asked for and you know the right thing.\n"
            f"{ABOUT}\n"
            "Give up to 10 actions at a time. When the lab has shown that every demand is met, set finished and give for each demand its number and the "
            "lab's own words that show it, copied exactly from the answer to one of your actions, a different answer for each demand. For an \"if\" that did not come true "
            "give the words that show so. Keep thoughts short.\n")

    focused: list[str] = []
    held = 0  # how often the wish to focus first held something back: what is nowhere to be found may have to be made
    objected = claimed = False
    refused: dict[tuple[str, str], int] = {}  # (room, action) -> how often the lab did not take it
    around: dict[tuple[str, str], set[str]] = {}  # and what could be named there then
    focus_first = bool(re.search(r"\bfirst,? focus on\b", request, re.IGNORECASE))
    unsure = any(re.match(r"if\b.*\bfocus on\b", d, re.IGNORECASE) for d in demands)

    def sofar() -> str:
        return f"Focused on until now, in this order: {', then '.join(focused) or 'nothing'}."

    def unshown(evidence: list[dict[str, Any]]) -> list[str]:
        """What nothing shows yet. Words badly picked by the model don't count against work that is right: then every answer of the lab is looked at, under the same rules.
        How often wrong work would pass if all of it is offered is measured in evaluation/full_system/devil.py."""
        record, names = lab.record[explored:], [*lab.seen, *lab.names(), *lab.known]
        if missing := _unshown(demands, evidence, record, names):
            said = list(dict.fromkeys(told[:200] for action, told, _ in record if action != "(look)" and not re.match(r"open door|go to", action)))[-60:]
            missing = missing if _unshown(demands, [{"demand": d, "quote": q} for d in range(len(demands)) for q in said], record, names) else []
        return missing

    focuses = [d for d in demands if "focus on" in d.lower()]
    most = 0 if any(_SERIES.search(d) or re.search(r"\b(?:the|all) [2-9]\b|\bfocus on\b.*\b(?:and|then|each|every|all|both)\b", d, re.IGNORECASE) for d in focuses) else sum(not d.lower().startswith("if ") for d in focuses) + any(d.lower().startswith("if ") for d in focuses)

    def which(proposed: str, news: list[str]) -> str:
        """Empty if the request names this thing, or if a question without the proposal does."""
        if most and len(focused) >= most:
            return "everything the request wants to be focused on was focused on already, and one more would spoil the work"
        if _words(proposed) == named_next(demands, focused):
            return ""
        due = named_next(demands, focused)
        if set(due.split()) - _ANY - _KINDS and re.search(rf"\b{re.escape(due)}\b", _plain(" ".join([*lab.seen.values(), *lab.inside.values()]))) and not set(due.split()) <= set(re.split(r"[ -]", _words(proposed))):
            return f"what the request wants to be focused on next is the {due}"
        if _words(proposed) not in _plain(request) and (inside := lab.holds(_words(proposed))):
            return f"the {_words(proposed)} only holds something ({inside}), and the request does not name it. Focus on the thing itself, by its own name"
        ask = (text + "\n".join(news) + f"\nYou are in the {lab.room}. {sofar()} The next thing to focus on after that, as the request demands: which thing exactly, by the name the lab uses? "
               "known_well_enough: has the lab shown enough to be sure?")
        got = helper.ask(REASONING, ask, WHICH, 500)
        if _words(got["thing"]) in map(_words, focused) and _words(proposed) not in map(_words, focused):  # that one is done, the question was for the next
            got = helper.ask(REASONING, f"{ask} It is not {got['thing'][:60]}, that was focused on already: which one comes after it?", WHICH, 500)
        mine, other = set(_plain(proposed).split()), set(_plain(got["thing"]).split())
        if unsure and not got["known_well_enough"]:
            return "not enough is known yet"
        if mine and re.search(rf"\b{re.escape(_words(proposed))}\b", _plain(lab.holds(_words(got["thing"])))):
            return ""  # it named the cup, the proposal what is in it
        return "" if mine and other and (mine <= other or other <= mine) else f"a second look names another thing ({got['thing'][:60]})"

    def by_slope(proposed: str) -> tuple[str, str] | None:
        """For the slope with most or least friction, or the steepest: Solaceo compares them itself. What it saw, and what speaks against the proposal."""
        due = next(iter(focuses), "")
        if len(focuses) != 1 or focused or not _SLOPE.search(due) or bool(_QUICKEST.search(due)) == bool(_SLOWEST.search(due)) or not _SLOPE.search(proposed):
            return None
        told = lab.slopes()
        if not (seen := re.match(r"Quickest on the (.+?), slowest on the (.+?):", told)):
            return told, "" if told.startswith("not compared") else "the lab has shown no difference between them yet"
        right = seen[1] if _QUICKEST.search(due) else seen[2]
        return told, "" if re.sub(r" with an? ", " with ", _words(proposed)) == right else f"by this comparison the request means the {right}"

    before, stuck = list[str](), 0
    over = 0  # rounds since the lab's time ran out: what was done may still be shown, nothing more can be done
    for _ in range(ROUNDS):
        if over > 2:
            break
        plan = helper.ask(REASONING, text + f"\nYou are in the {lab.room}. {STEPS - lab.steps} steps are left. What next?", NEXT, 1500)
        news = [f"\nYour thought: {plan['thought'][:300]}"]
        again = bool(plan["actions"]) and plan["actions"] == before and not all(re.match(r"wait|\d+$|look", a) for a in before)
        stuck = stuck + 1 if again else 0
        if stuck == 3 and not plan["finished"]:
            return {"status": "ask", "reason": f"I keep coming back to the same actions ({'; '.join(before)[:200]}), and they get no further. What else could be done?", "trace": trace}
        if again:
            news.append("(Not carried out: these are the same actions as in the last turn, and doing them again gets no further. Read the lab's answers to them: which one did not do what you wanted? "
                        "Do something else next.)")
        before = plan["actions"]
        if lab.steps >= STEPS or lab.asked >= CALLS:
            over += 1
            news.append("(No time is left in the lab, nothing more can be done there. If every demand has been met, set finished and give the evidence.)")
        for action in [] if over or again else plan["actions"]:
            action = re.sub(r"\((containing (?!nothing\b)[\w -]+)\)", r" \1 ", action)
            action = re.sub(r"\s+", " ", re.sub(r"\([^()]*\)", " ", action)).strip().rstrip(".")  # what the lab shows in brackets is never part of a name
            action = _APART.sub(r"disconnect \1", _PUT.sub(r"move \1 to \2", action))  # the lab knows these only by such names
            if re.match(r"finished\b|\d+\.? \w", action.lower()):  # a remark or a claim among the actions, nothing the lab could do
                continue
            if lab.steps >= STEPS - 1 or lab.asked >= CALLS - 1:  # settling a question takes two
                lab.steps = STEPS
                break
            where = re.fullmatch(r"(?:go|move|walk)(?: to)?(?: the)? ([\w ]+)", action.lower())
            if where and where[1] in lab.seen:
                told = lab.go(where[1])
                news.append(f"> {action}\n{told}")
                continue
            if where and _words(where[1]) not in lab.doors and any(_words(where[1]) in _plain(n) for n in lab.names()):
                news.append(f"> {action}\n(no need to go to a thing: everything in this room can be used from where you are, for example \"move cup to {_words(where[1])}\")")
                continue
            if action.lower().startswith("reset"):
                news.append(f"> {action}\nnot allowed")
                break
            if focus_first and not focused and not _HARMLESS.match(action) and (held < 3 or named_next(demands, focused) in {_plain(n) for n in lab.names()}):
                held += 1
                news.append(f"> {action}\nheld back by the planner's own check, the lab was not asked: the request says to focus first, so find that thing and focus on it before "
                            "anything is changed")
                break
            if action.lower().startswith("focus on") and (held_by := _BY_CONTENT.search(action[8:])) and held_by[1].split()[-1] not in _plain(request).split():
                action = f"focus on {held_by[2]}"  # not the cup, what is in it
            if action.lower().startswith("focus on") and (inside := lab.holds(_words(action[8:]))) and "," not in inside and _words(action[8:]) not in _plain(request):
                action = f"focus on {_words(inside.removeprefix('a substance called '))}"  # the bowl only holds what is meant, and nothing else is in it
            if action.lower().startswith("focus on") and _words(action[8:]) in map(_words, focused):
                news.append(f"> {action}\n(not done again: that was focused on already, and once is enough. {sofar()} If the request wants another focus, it is on another thing)")
                continue
            slope = by_slope(action[8:]) if action.lower().startswith("focus on") else None
            if slope:
                news.append(f"(the planner compared them itself: {slope[0]})")
                if slope[1]:
                    news.append(f"> {action}\nheld back by the planner's own check, the lab was not asked: {slope[1]}")
                    break
            if action.lower().startswith("focus on") and not (slope and slope[0].startswith("Quickest")) and (why := which(action[8:], news[1:])):
                trace.append(f"held back: {action}: {why}")
                news.append(f"> {action}\nheld back by the planner's own check, the lab was not asked: {why}")
                break
            if refused.get(at := (lab.room, action.lower()), 0) > 1 and set(lab.names()) <= around[at]:  # nothing new is here, so the answer would be the same: on with the rest
                news.append(f"> {action}\n(not tried again: the lab has refused this {refused[at]} times here and nothing new is here. Do without it, or reach the same in another way)")
                continue
            chose = ""
            if action.lower() == "look around":
                told = lab.look()
            elif loop := _LOOP.match(action):
                told = lab.circuit([_words(t) for t in re.split(r",| and ", loop[1]) if t.strip()]) if lab.asked < CALLS - 25 else "no loop: too little time is left in the lab"
                if apart := [t for d in demands if (m := _CONDUCTS.match(d)) and (t := _words(m[1])) not in told.split(". One moment")[0]]:
                    chose = f"{apart[0]} is not in this loop, so this says nothing about it. Say \"test whether {apart[0]} conducts\""
            elif re.match(r"compare\b.*\binclined planes", action, re.IGNORECASE):
                told = lab.slopes()
            elif tested := _CONDUCTS.match(action):
                told = lab.conducts(_words(tested[1]))
            elif until := _UNTIL.match(action):
                told = lab.wait_until(until[1])
            else:
                once = (lambda a: (lab.do(a), "")) if action.lower().startswith("focus on") else lab.act
                told, chose = once(action)
                if _NOT_UNDERSTOOD.search(told) and not lab.open_question and (went := lab.fetch(action)):
                    news.append(f"({went})")
                    told, chose = once(action)
                if (laid := re.match(r"(?:put down|drop) (?:the )?(.+)", action, re.IGNORECASE)) and told.startswith("You move"):
                    chose = f"it lies on the floor now, not in anything; \"move {laid[1]} to CONTAINER\" puts it into something"
                if (mixed := re.match(r"mix (?:the )?(.+)", action, re.IGNORECASE)) and "anything new" in told:
                    chose = (f"{mixed[1]} now holds: {lab.holds(_words(mixed[1])) or 'nothing'}. Something new only comes of the right ingredients with nothing else among them. If anything else is in "
                             f"there, move the ingredients to an empty container and mix that. Empty here: {', '.join(lab.empty()) or 'none'}")
            if "melting point" in request.lower() and action.lower().startswith("use thermometer") and "measures a temperature" in told:
                chose = ("that is only how warm it is now. The lab shows its melting point only by melting it: if it is liquid already, freeze it in a freezer first. Put it in an oven, on a stove or in a furnace that is on, wait a moment, look whether it is solid or liquid and "
                         "measure, again and again. Its melting point lies between the last measurement while it was solid and the first while it was liquid")
            if action.lower().startswith("connect") and "is now connected" not in told:
                chose = "one action does all of this and connects the right ends: \"circuit SOURCE, WIRE, THING, WIRE, ...\", with every wire named once"
            news.append(f"> {action}\n{told[:SHOWN if action.lower() != 'look around' else 1500]}" + (f"\n({chose})" if chose else ""))
            if told.lower().startswith("you focus on"):
                focused.append(action[8:].strip())
            if _NOT_UNDERSTOOD.search(told):
                if lab.open_question:
                    if action.lower().startswith("focus on"):
                        lab.do(" ")
                        news.append("(the question was dropped, because a focus is final: name the thing exactly, with where it is, for example \"focus on apple in bowl\")")
                    else:
                        news.append("(answer with the number alone as your next action)")
                    break
                about = set(_plain(action).split()[1:])
                names = ", ".join(sorted(lab.names(), key=lambda n: -len(about & set(_plain(n).split()))))  # what comes closest first, the list may be cut
                key = lab.room, action.lower()
                refused[key] = refused.get(key, 0) + 1
                around[key] = set(lab.names())
                news.append(f"(stopped there; things that can be named here: {names[:900]})")
                news.append(f"The room as it is now, which counts more than what was first seen, because living things grow and others change with time:\n{lab.look()[:1200]}"
                            + (f"\n\"{action[:80]}\" was refused {refused[key]} times here. Never propose it here again." if refused[key] > 1 else ""))
                break
        if changed := lab.news():
            news.append(f"What has changed:\n{changed}")
        text += "\n".join(news) + "\n"
        trace.append(" ".join(news)[:1500])
        claimed = claimed or plan["finished"]
        if plan["finished"] or stuck and (plan["evidence"] or claimed and not unshown([])):  # who only repeats what was done has nothing left to do, so it is checked as if it were called finished
            own = [d for d in range(len(demands)) if "focus on" in demands[d].lower() and not demands[d].lower().startswith("if ")]
            told_so = [told for action, told, _ in lab.record[explored:] if told.lower().startswith("you focus on")]
            quoted = {_plain(e["quote"]).rstrip(" .") for e in plan["evidence"]}
            if len(own) == len(told_so) and all(_plain(t).rstrip(" .") in quoted for t in told_so):  # the right words, perhaps given for the sentence beside it
                plan["evidence"] = [*plan["evidence"], *({"demand": d, "quote": t} for d, t in zip(own, told_so, strict=True))]
            missing = unshown(plan["evidence"])
            against = "" if missing else objection(helper, request, lab.work(explored), "What was done in the lab, in order, with the lab's answers", SPEAKS)
            if against:
                trace.append(f"second look: {against}")
                if objected:
                    return {"status": "ask", "reason": f"I think it is done, but a second look says: {against} Is it?", "trace": trace}
                objected = True
                text += (f"\nNot finished yet. Somebody who inspected the work says: {against} If that is right, do what is missing. If it is wrong, change nothing, and set finished again with the "
                         f"same evidence. {sofar()}\n")
                continue
            if not missing:
                return {"status": "done", "reason": f"the lab's own words show all {len(demands)} demands", "trace": trace}
            text += (f"\nNot finished yet. No good evidence was given for: {'; '.join(missing)[:600]}. {sofar()} This says nothing about whether you did it right. The lab never says by itself that a "
                     "demand is met. Do what is missing, or if it was done, copy the answer of the lab that shows it best, also an earlier one, and set finished again.\n")
            trace.append(f"not shown: {missing}")
    if claimed and lab.asked < CALLS and not objected and not unshown([]):  # it was called finished once and then gone on with for no reason
        if not (against := objection(helper, request, lab.work(explored), "What was done in the lab, in order, with the lab's answers", SPEAKS)):
            return {"status": "done", "reason": f"the lab's own words show all {len(demands)} demands", "trace": trace}
        trace.append(f"second look: {against}")
    return {"status": "ask", "reason": "I could not show that everything asked for has happened", "trace": trace}
