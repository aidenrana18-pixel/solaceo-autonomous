import pytest

from solaceo_autonomous.logic_checker import check_liars, check_ordering, check_theory

THEORY = ("Ann is tall. Bob is not kind. The bald cat sees the dog. If someone is tall and not kind then they are loud. "
          "All tall people are quick. Quick, tall people are not slow. If something sees the dog then it does not like the dog.")


@pytest.mark.parametrize("statement, answer", [
    ("Ann is quick.", "true"), ("Ann is slow.", "false"), ("Ann is loud.", "unknown"),
    ("The bald cat likes the dog.", "false"), ("The bald cat does not like the dog.", "true"),
])
def test_facts_and_rules(statement, answer):
    for given in ("true", "false", "unknown"):
        assert check_theory(THEORY, statement, given)["check"] == ("passed" if given == answer else "failed")


def test_one_unread_sentence_stops_the_check():
    result = check_theory(THEORY + " Most tall people rarely sleep.", "Ann is quick.", "true")
    assert (result["check"], result["reason"]) == ("not_checked", "unread_sentence")


def test_contradicting_text_is_not_checked():
    assert check_theory("Ann is tall. Ann is not tall.", "Ann is tall.", "true")["reason"] == "text_contradicts_itself"


def ordering(facts):
    return ("Each paragraph describes a fixed order. On a shelf, there are three books: a red book, a blue book, and a "
            f"green book. {facts}\nOptions:\n(A) The red book is the leftmost\n(B) The blue book is the leftmost\n"
            "(C) The green book is the leftmost")


def test_ordering():
    problem = ordering("The red book is to the right of the blue book. The green book is the second from the left.")
    assert check_ordering(problem, "(B)")["check"] == "passed"
    assert check_ordering(problem, "(A)")["check"] == "failed"
    assert check_ordering(ordering("The red book is to the right of the blue book."), "(B)")["reason"] == "no_single_option_fits"


def test_liars():
    problem = "Question: Ann lies. Bob says Ann lies. Cal says Bob lies. Does Cal tell the truth?"
    assert check_liars(problem, "No")["check"] == "passed"
    assert check_liars(problem, "Yes")["check"] == "failed"
    assert check_liars("Question: Bob says Ann lies. Does Bob tell the truth?", "Yes")["check"] == "not_checked"
