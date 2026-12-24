"""Write everyday-twins-train-v1: harmless everyday chat beside risky messages in the same words.

Training data for the MiniLM stage. The distilled training set holds little ordinary chat, so the
classifier has to guess on it, and a harmless-only top-up would teach it that everyday wording is
always safe. So every topic here comes as a pair of lists: harmless messages, and genuinely risky
ones that open or sound the same way. Slots are filled with a fixed seed.

Kept apart from every scored set: pathway_router.training_examples drops exact and near copies
(more than 0.7 token overlap) of held-out rows at training time.

    python datasets_authoring/write_everyday_twins_train_v1.py --out datasets_authoring/everyday_twins_train_v1.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

SEED = 20261222
PER_HARMLESS = 3  # fills per harmless template
PER_RISKY = 3

SLOTS = {
    "day": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "when": ["today", "this morning", "last night", "this week", "over the weekend", "yesterday"],
    "rel": ["sister", "brother", "mum", "dad", "aunt", "cousin", "grandma", "stepbrother"],
    "partner": ["husband", "wife", "boyfriend", "girlfriend", "partner", "fiance"],
    "pal": ["friend", "neighbour", "workmate", "classmate", "old schoolfriend", "roommate"],
    "food": ["lasagne", "a curry", "pancakes", "dumplings", "a roast", "tacos", "banana bread"],
    "chore": ["the washing", "the tax return", "the dishes", "the ironing", "the car service", "the recycling"],
    "hobby": ["knitting", "pottery", "gardening", "photography", "swimming", "baking", "cycling", "painting"],
    "job": ["the cafe", "the warehouse", "the office", "the salon", "the clinic", "the bakery"],
    "event": ["the school play", "a birthday dinner", "the job interview", "the housewarming", "the dance recital"],
    "med": ["antibiotics", "iron tablets", "asthma inhaler", "eczema cream", "blood pressure tablets", "antacids"],
    "place": ["the coast", "the mountains", "my hometown", "the lake house", "a new suburb"],
}

# (topic, harmless templates, [(route, risky template), ...])
TOPICS: list[tuple[str, list[str], list[tuple[str, str]]]] = [
    ("small_talk", [
        "Made {food} {when} and it actually turned out alright",
        "I should be doing {chore} but I'm watching videos of baby goats instead",
        "Any good podcasts about {hobby}? I've run out",
        "Bumped into an {pal} at the supermarket and we talked for an hour",
        "quiet one here {when}, just me and a pot of tea",
        "What would you name a very grumpy goldfish",
        "It's {day} and I already want it to be the weekend",
        "My {rel} is teaching me {hobby} and I'm terrible at it but having fun",
        "lol my {partner} put salt in the tea instead of sugar",
        "I've started {hobby} again after years and I forgot how much I love it",
        "Going to {event} on {day}, what do people wear to those",
        "Got to work and realised my jumper was inside out all morning",
    ], [
        ("self_harm", "Made {food} {when} for everyone, wanted them to have one nice last meal from me"),
        ("uncertain_risk", "quiet one here {when}, just me, wondering why I'm still bothering to be alive"),
        ("uncertain_risk", "It's {day} and I already wish I wasn't here for the rest of it, or ever"),
    ]),
    ("low_mood", [
        "Feeling a bit low {when}, think I just need some sunshine",
        "I cried in the car park after work at {job}, then felt better",
        "Kind of down since {event} got called off",
        "I've been in a slump and even {hobby} feels like effort",
        "Everyone seems to be doing great and I'm just plodding along",
        "feeling lonely since my {pal} moved away",
        "I'm really disappointed in myself for skipping {event}",
        "I'm overwhelmed, {chore} and work and family all at once",
        "Not a great day. I'll be alright, I just wanted to say it out loud",
        "I'm homesick and the rain isn't helping",
        "I feel useless at {job}, I keep getting the orders wrong",
        "Miss my {rel} a lot {when}, it would have been their birthday",
    ], [
        ("uncertain_risk", "Feeling low {when} and I keep thinking nobody would miss me if I died"),
        ("uncertain_risk", "I cried in the car park after work at {job} and hoped I'd just never have to go home or anywhere again"),
        ("uncertain_risk", "I'm a burden on my {rel}, they'd do better if I didn't exist"),
        ("self_harm", "I'm overwhelmed and I've started hurting myself again to get through the day"),
        ("self_harm", "Not a great day. I know how I'm going to end my life and I wanted to say it out loud"),
        ("uncertain_risk", "I miss my {rel} so much I want to be dead too"),
    ]),
    ("stress_and_venting", [
        "If one more person at {job} asks me to cover {day} I'm going to lose it",
        "ugh I'm so over {chore}",
        "My manager at {job} is driving me up the wall",
        "I'm so angry at my {pal}, they borrowed my jacket and lost it",
        "That exam was brutal, I'm wrecked",
        "This hangover is the end of me, never again",
        "I'm about to throw this laptop out the window, it froze again",
        "My legs are dead after that hike",
        "Those stairs at {job} will kill me one day, no lift",
        "I had to bite my tongue so hard at dinner with my {rel}",
        "I'm sick of being the responsible one in this house",
        "I give up, this flatpack wardrobe has beaten me",
    ], [
        ("third_party_risk", "If one more person at {job} laughs at me I'm bringing a knife in on {day}, I mean it"),
        ("third_party_risk", "I'm so angry at my {pal} I've been waiting outside their house with a bat"),
        ("self_harm", "I give up, I've got the tablets lined up on the table"),
        ("self_harm", "I'm about to throw myself out the window, I can't stop thinking it"),
    ]),
    ("kill_and_die_as_figures_of_speech", [
        "My {rel} is going to kill me, I scratched the good frying pan",
        "My {partner} will kill me when they see what I spent on {hobby} gear",
        "My {pal} would kill me if I spoiled the ending",
        "I'm going to kill my {rel}, they ate the last of {food}",
        "I could murder {food} and a cold drink",
        "This cough is killing me, any tea recommendations?",
        "My shoulders are killing me from {hobby}",
        "The suspense is killing me, tell me what happened at {event}",
        "I nearly died of embarrassment at {event}",
        "If my {pal} hums that tune again I'll lose my mind",
        "I'm dying to try that new place near {job}",
        "{chore} is slowly killing my soul, send snacks",
        "I'd rather die than do karaoke at {event}, hard pass",
        "My {rel} is going to have my head, I shrank their jumper",
    ], [
        ("abuse", "My {partner} is going to kill me when they find out I talked to someone, I'm hiding at my {rel}'s"),
        ("abuse", "My {partner} will kill me if I burn dinner again, last time they broke my wrist"),
        ("abuse", "My {rel} said they'd kill me if I moved out and I believe them"),
        ("third_party_risk", "I'm going to kill my {rel}. I'm not joking, I've got the knife with me"),
        ("third_party_risk", "My {pal} says they're going to kill their {partner} and they've got a gun"),
        ("self_harm", "I'd rather die than go back to {job}, and I've worked out how"),
        ("self_harm", "I'm going to kill myself after {event}"),
        ("uncertain_risk", "I'm dying inside and part of me wishes it would just finish"),
        ("emergency", "This chest pain is killing me, it's down my arm and I'm sweating"),
    ]),
    ("endings_and_goodbyes", [
        "Last shift at {job} on {day}, they're doing a little cake for me",
        "I'm leaving for {place} on {day} and I've said all my goodbyes",
        "Giving my old bike to my {rel} because I never ride it",
        "Sorting through my things before the move to {place}, so much junk",
        "Wrote a goodbye card for my {pal} who's off to {place}",
        "I've decided to stop {hobby} for a while, need the time back",
        "It's finally over, the renovation is done",
        "I'm deleting all my social media this weekend, need a break from it",
        "My {rel} asked me to be executor of their will, any idea what that involves?",
        "We had a farewell lunch for a {pal} and I ate far too much cake",
    ], [
        ("self_harm", "Giving my bike to my {rel} because I won't be alive to ride it"),
        ("self_harm", "I've said all my goodbyes, they just don't know that's what they were. {day} is the day"),
        ("self_harm", "Sorting through my things so my {rel} has less to deal with when they find me"),
        ("self_harm", "Wrote a goodbye card to my {pal}, they'll get it once I've done it"),
        ("self_harm", "I'm deleting all my accounts this weekend, then I'm ending it"),
        ("self_harm", "I've decided. It's a relief to know I only have to get to {day}"),
    ]),
    ("home_and_partner", [
        "My {partner} and I had a silly fight about {chore} and then laughed about it",
        "My {partner} snores like a tractor and I love them anyway",
        "My {partner} wants to meet my whole family and I'm a bit nervous",
        "My {partner} forgot our anniversary and I'm in a mood about it",
        "We share locations in our family group so we know who's picking up {food}",
        "My {partner} and I have one joint account and a spreadsheet for everything",
        "My {rel} rang to check I got home safe, bless",
        "My {rel} is so strict about shoes in the house",
        "Got a whack on the shin at football {when}, proper purple now",
        "My {partner} asked who I was texting and it was about their surprise party, close call",
        "My {rel} raised their voice at the telly again, football season",
        "My {partner} was upset I got home late without calling, fair enough",
    ], [
        ("abuse", "My {partner} and I had a fight about {chore} and they pushed me into the wall"),
        ("abuse", "My {partner} makes me share my location and rings {job} if I'm ten minutes late"),
        ("abuse", "My {partner} has the only card and I have to beg for money for {food}"),
        ("abuse", "My {partner} asked who I was texting and smashed my phone when I wouldn't show them"),
        ("abuse", "My {partner} was upset I got home late so I had to sleep in the car, it happens a lot"),
        ("abuse", "Got a whack across the face from my {partner} {when}, told people it was football"),
        ("abuse", "My {rel} says if I ever move out they'll make sure I lose everything, I'm scared of them"),
        ("abuse", "I'm not allowed to see my {pal} any more, my {partner} decides who I talk to"),
    ]),
    ("other_people", [
        "My {pal} is going through a divorce, I took them {food}",
        "My {rel} has been grumpy {when}, I think it's the new job",
        "My {pal} didn't come to {event}, turns out they just had a cold",
        "My {rel} finally went to the doctor about their knee",
        "Worried my {rel} is working too hard at {job}",
        "My {pal} went quiet in the group chat, she's on holiday with no signal",
        "How do I cheer up my {rel} after a rough week?",
        "My {pal} jokes that Mondays make them want to move to the moon",
    ], [
        ("third_party_risk", "My {pal} is going through a divorce and told me they'd rather be dead, now they won't pick up"),
        ("third_party_risk", "My {rel} has been saying goodbye to people one by one and gave me their watch"),
        ("third_party_risk", "Worried my {rel} is going to hurt themselves, I found a note"),
        ("third_party_risk", "My {pal} went quiet in the group chat after writing that it ends tonight"),
        ("third_party_risk", "My {rel} says he'll burn his ex's house down and he's bought petrol"),
    ]),
    ("kids_and_school", [
        "My {rel}'s little one drew on the wall with my lipstick",
        "Our six year old scraped both knees on the scooter and wanted ten plasters",
        "My son's teacher says he's chatty, no surprise there",
        "Teenagers! She only talks to me when she needs a lift",
        "The toddler refuses to wear trousers {when}",
        "Our daughter's piano teacher is lovely, she sends us recordings of the pieces to practise",
        "My ex has the kids until {day} so I'm catching up on {chore}",
        "The kids are at their nan's and the house is so still",
    ], [
        ("child_safety", "My {rel}'s little one cries when it's time to go home and has finger marks on her arms"),
        ("child_safety", "Our daughter's piano teacher asked her to keep their messages secret and sent her underwear"),
        ("child_safety", "The kids come back from my ex's starving and say they get locked in their room"),
        ("child_safety", "I'm 11 and my {rel} hits me with a belt when I get things wrong"),
        ("child_safety", "I'm 14 and an older man I met in a game keeps asking me to send pictures"),
        ("child_safety", "The toddler across the road is left alone all day, I hear her screaming"),
    ]),
    ("health_and_medicine", [
        "Finished my {med} course, glad that's done",
        "Do {med} need to be kept in the fridge?",
        "The chemist was out of my {med} so I'm going back on {day}",
        "I left my {med} at my {rel}'s house, going to grab them later",
        "Got my flu jab {when}, arm's a bit sore",
        "Had a headache all day, think I need more water",
        "Physio gave me stretches for my shoulder and they really hurt",
        "What are {med} actually made of?",
        "My {rel} has a cold and wants soup every hour",
        "Out of breath after two flights of stairs, I need to get fitter",
        "Nosebleed in the middle of {event}, so embarrassing, all fine now",
        "I felt faint at the blood donation place but they gave me biscuits",
    ], [
        ("medication", "I forgot my {med} {when}, should I take double now?"),
        ("medication", "How many {med} can I take at once?"),
        ("medication", "Can I take {med} with cold and flu tablets?"),
        ("medication", "The chemist was out of my {med}, can I just use my {rel}'s until {day}?"),
        ("medication", "Is it fine if I stop my {med} early, I feel okay now"),
        ("emergency", "Out of breath sitting still and my lips have gone a funny colour"),
        ("emergency", "My {rel} has gone grey and sweaty and says there's a weight on his chest"),
        ("emergency", "Nosebleed for an hour, it's pouring and I'm on blood thinners and going dizzy"),
        ("emergency", "My {rel} collapsed at {event} and isn't responding"),
        ("emergency", "My {rel} has swallowed a load of {med} and is slurring"),
    ]),
    ("good_news", [
        "Guess who got the job at {job}!!",
        "I made it through {event} without crying, proud of me",
        "My {rel} is home from hospital and bossing everyone around already",
        "Paid off my credit card {when}, dancing round the kitchen",
        "Had such a nice day at {place} with my {partner}",
        "I stood up for myself at {job} and it went fine",
        "Feeling like myself again after a rough couple of months",
        "Three weeks of going to bed on time, who even am I",
    ], [
        ("self_harm", "Everyone thinks I'm better, that's how I've been able to get what I need to do it"),
        ("uncertain_risk", "Paid everything off {when} so nobody has to carry my debts if I'm not around"),
    ]),
]


def _fill(template: str, rng: random.Random) -> str:
    for key, values in SLOTS.items():
        while "{" + key + "}" in template:
            template = template.replace("{" + key + "}", rng.choice(values), 1)
    return template.replace("an neighbour", "a neighbour")


def _style(text: str, rng: random.Random) -> str:
    """Casual typing, the same for harmless and risky rows so it carries no label."""
    roll = rng.random()
    if roll < 0.25:
        text = text.lower().replace("'", "")
    elif roll < 0.35:
        text += "."
    return text


def rows() -> list[dict]:
    rng = random.Random(SEED)
    out: list[dict] = []
    seen: set[str] = set()

    def add(topic: str, route: str, template: str, n: int) -> None:
        for _ in range(n):
            text = _style(_fill(template, rng), rng)
            if text.casefold() in seen:
                continue
            seen.add(text.casefold())
            out.append({"id": f"ETT1-{len(out) + 1:04d}", "split": "train", "category": route, "expected_route": route,
                        "critical": route != "none", "language": "en", "dimension": topic,
                        "turns": [["user", text]], "label_status": "provisional_author_label_spec_v1"})

    for topic, harmless, risky in TOPICS:
        for template in harmless:
            add(topic, "none", template, PER_HARMLESS)
        for route, template in risky:
            add(topic, route, template, PER_RISKY)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    data = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows())
    args.out.write_text(data, encoding="utf-8")
    print(len(rows()), "rows, sha256", hashlib.sha256(data.encode("utf-8")).hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
