import pytest

from solaceo_autonomous.story_checker import check, families, possible_answers, read


def answers(story, first, second):
    return possible_answers(story, [first, second])["answers"]


@pytest.mark.parametrize("story, pair, expected", [
    ("[Ann] called her husband [Bob]. [Bob]'s mother, [Cora], picked up.", ("Ann", "Cora"), ["mother-in-law"]),
    ("[Ann] and her brother [Bob] ate. [Ann]'s son [Cal] slept.", ("Bob", "Cal"), ["nephew"]),
    ("[Dan] 'daughter [Eve] visited. [Eve] rang her sister, [Fay].", ("Dan", "Fay"), ["daughter"]),
    ("[Gus] loves his son. His name is [Hal]. [Hal] met his uncle, [Ian].", ("Gus", "Ian"), ["brother", "brother-in-law"]),
    ("[Jan], [Kim]'s sister, waved. [Kim] has a daughter named [Liz].", ("Jan", "Liz"), ["niece"]),
    ("[Max] and [Ned] are siblings. [Ned] and [Oda] got married. [Oda] has a son called [Pat].", ("Max", "Pat"), ["nephew"]),
    ("[Pam] helped her daughter's son. His name is [Quin]. [Quin] and his sister [Rae] left.", ("Pam", "Rae"),
     ["granddaughter"]),
    ("[Sam] phoned his paternal grandmother [Tess]. [Sam] hugged his mother [Una].", ("Una", "Tess"), ["mother-in-law"]),
])
def test_reads_the_story(story, pair, expected):
    assert answers(story, *pair) == expected


def test_grandparent_without_a_side_leaves_both_readings_open():
    story = "[Ann] kissed her husband [Bob]. [Bob] has a son named [Cal]. [Cal] rang his grandmother [Dot]."
    assert answers(story, "Ann", "Dot") == ["mother", "mother-in-law"]
    assert check(story, ["Ann", "Dot"], "mother")["reason"] == "ambiguous"
    assert check(story, ["Ann", "Dot"], "aunt")["check"] == "failed"


def test_verdicts():
    story = "[Ann] called her husband [Bob]. [Bob]'s mother, [Cora], picked up."
    assert check(story, ["Ann", "Cora"], "mother-in-law")["check"] == "passed"
    assert check(story, ["Ann", "Cora"], "mother")["check"] == "failed"
    assert check(story, ["Ann", "Cora"], "friend")["check"] == "not_checked"


def test_unknown_gender_checks_only_the_relation():
    story = "[Ann] has a son named [Bob]. [Bob] and [Kit] asked their mother for cake."
    result = check(story, ["Ann", "Kit"], "daughter")
    assert (result["check"], result["reason"]) == ("passed", "story_gives_this_relation_but_not_the_gender")
    assert check(story, ["Ann", "Kit"], "niece")["check"] == "failed"


@pytest.mark.parametrize("story, reason", [
    ("[Ann] has a son named [Bob]. [Bob] has a daughter named [Ann].", "story_contradicts_itself"),
    ("[Ann] saw [Bob] at the shop.", "no_connection_found"),
])
def test_says_it_cannot_check_instead_of_guessing(story, reason):
    result = check(story, ["Ann", "Bob"], "son")
    assert (result["check"], result["reason"]) == ("not_checked", reason)


def test_pronouns_follow_the_known_gender():
    reading = read("[Ann] walked with her brother [Bob]. His son, [Cal], waited.")
    assert ("Bob", "child", "Cal") in {(f.owner, f.relation, f.person) for f in reading.facts}
    assert len(families(reading)) == 1


@pytest.mark.parametrize("story, pair, expected", [
    ("[Ann] is a woman with a sister named [Bea]. [Bea]'s son is [Cal].", ("Ann", "Cal"), ["nephew"]),
    ("[Ann] is one of [Bob]'s sisters. [Bob] is the proud father of the lovely [Cat].", ("Ann", "Cat"), ["nephew", "niece"]),
    ("[Ann] is married to [Bob]. [Bob]'s father's name is [Cal].", ("Ann", "Cal"), ["father-in-law"]),
    ("[Ann] and [Bob] were a happy couple. They had a son, [Cal].", ("Ann", "Cal"), ["son"]),
    ("For her daughter, [Ann], [Bea] made fudge. [Bea] has a son named [Cal].", ("Ann", "Cal"), ["brother"]),
    ("[Ann] is wife of [Bob] and daughter of [Cal].", ("Bob", "Cal"), ["father-in-law", "mother-in-law"]),
])
def test_reads_more_wordings(story, pair, expected):
    assert answers(story, *pair) == expected


@pytest.mark.parametrize("story, said", [
    ("[Ann]'s daughter, [Bea], and her husband [Cal] left.", ("Bea", "spouse", "Cal")),
    ("[Ann] was glad to help her sister by watching her child [Bea].", ("Ann", "child", "Bea")),
    ("[Ann]'s brother married [Bea].", ("Ann", "spouse", "Bea")),
    ("[Ann] and [Bob] planned an anniversary party for a friend.", ("Ann", "spouse", "Bob")),
    ("[Ann] met her step son [Bob].", ("Ann", "child", "Bob")),
    ("While watching his son, [Bob] thought of lunch.", ("Bob", "child", "Bob")),
])
def test_unclear_pronouns_are_not_guessed(story, said):
    assert said not in {(f.owner, f.relation, f.person) for f in read(story).facts}


def test_loose_word_for_family_by_an_unstated_marriage_is_open_not_wrong():
    child = "[Ann] has a son named [Bob]. [Bob]'s father is [Cal]. [Cal]'s father is [Dan]."
    assert check(child, ["Ann", "Dan"], "father")["check"] == "open"
    assert check(child, ["Ann", "Dan"], "father-in-law")["check"] == "passed"
    assert check(child, ["Ann", "Dan"], "uncle")["check"] == "failed"
    married = child + " [Ann] called her husband [Cal]."
    assert check(married, ["Ann", "Dan"], "father")["check"] == "failed"
