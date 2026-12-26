"""Jobs on a page in anybody's words: a scripted model, and a page that only exists as a list of things."""
from __future__ import annotations

import json
from typing import Any

import pytest

from solaceo_autonomous import helped_pages
from solaceo_autonomous.model_help import Helper
from solaceo_autonomous.pilot import Unclear


def thing(ref: int, tag: str, text: str = "", **more: Any) -> dict[str, Any]:
    return {"ref": ref, "tag": tag, "text": text, "value": None, "type": None, "checked": None, "class": None, "color": None, "name": None, "hint": None, "options": None, "chosen": None,
            "range": None, "pressable": False, "box": [10, 30 * ref, 100, 20], **more}


class Shop:
    """A color, a number, a box and a button. ``dead``: the button does nothing that one can see."""

    def __init__(self, dead: bool = False) -> None:
        self.items = [thing(0, "h1", "Classic shirt"), thing(1, "select", name="Color", options=["Blue", "Red"], chosen="Blue", value="b"), thing(2, "input", name="Quantity", type="number", value="1"),
                      thing(3, "input", name="Gift wrap", type="checkbox", checked=False), thing(4, "button", "Add to cart")]
        self.dead, self.pressed, self.focus = dead, list[Any](), 0

    def __call__(self, tool: str, **a: Any) -> Any:
        if tool == "look":
            return [dict(i) for i in self.items]
        if tool == "screenshot":
            return ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC")
        if tool == "click":
            self.focus = a["ref"]
            if self.focus == 3:
                self.items[3]["checked"] = not self.items[3]["checked"]
            if self.focus == 4:
                self.pressed.append((self.items[1]["chosen"], self.items[2]["value"], self.items[3]["checked"]))
                self.items[4]["text"] = "Add to cart" if self.dead else "Added"
        elif tool == "select":
            self.items[a["ref"]]["chosen"] = a["option"]
        elif tool == "type":
            self.items[self.focus]["value"] = a["text"]
        return "ok"


def plan(*steps: tuple[str, int, str], **more: Any) -> dict[str, Any]:
    return {"steps": [{"do": d, "thing": t, "value": v} for d, t, v in steps], "finished": True, "not_offered": "", "unclear": "", **more}


RIGHT = plan(("choose", 1, "Red"), ("fill", 2, "2"), ("press", 4, ""))
TWO = "Could you get me two red shirts?"


def run(request: str, shop: Shop, *plans: dict[str, Any]) -> dict[str, Any]:
    left = list(plans)
    return helped_pages.work(request, shop, Helper(lambda *_: {"text": json.dumps(left.pop(0))} if left else {"error": "away"}))


def test_a_request_in_free_words_is_done_and_checked() -> None:
    shop = Shop()
    other_order = plan(("fill", 2, "2"), ("choose", 1, "Red"), ("press", 4, ""))
    assert run(TWO, shop, RIGHT, other_order)["status"] == "done"
    assert shop.pressed == [("Red", "2", False)]


@pytest.mark.parametrize(("plans", "says"), [
    ((RIGHT, plan(("choose", 1, "Red"), ("press", 4, ""))), "two ways"),  # the second reading is another one
    ((plan(("choose", 1, "Red"), ("press", 4, "")),) * 2, "nothing about 'two'"),  # something the person said is left out
    ((plan(("choose", 1, "Green"), ("press", 4, "")),) * 2, "no option"),
    ((plan(("fill", 2, "3"), ("press", 4, "")),) * 2, "does not say '3'"),  # a value nobody asked for
    ((plan(("press", 0, "")),) * 2, "nothing numbered 0"),
    ((plan(("tick", 4, "")),) * 2, "is for: press"),
    ((plan(("tick", 3, "Express")),) * 2, "is called 'Gift wrap'"),
    ((plan(not_offered="express delivery"),), "express delivery"),
    ((plan(unclear="Which size?"),), "Which size"),
    ((plan(),) * 2, "nothing about")])
def test_a_doubtful_plan_touches_nothing(plans: tuple[dict[str, Any], ...], says: str) -> None:
    shop = Shop()
    before = shop("look")
    with pytest.raises(Unclear, match=says):
        run(TWO, shop, *plans)
    assert shop("look") == before
    assert not shop.pressed


def test_a_wrong_plan_may_be_put_right_once() -> None:
    assert run(TWO, Shop(), plan(("press", 4, "")), RIGHT, RIGHT)["status"] == "done"


def test_a_last_press_without_any_reaction_is_not_called_done() -> None:
    with pytest.raises(Unclear, match="no reaction"):
        run(TWO, Shop(dead=True), RIGHT, RIGHT)


def test_what_the_rules_understand_needs_no_model() -> None:
    shop = Shop()
    assert run('Press "Add to cart".', shop)["status"] == "done"
    assert shop.pressed == [("Blue", "1", False)]


def test_what_has_to_turn_up_in_a_plan() -> None:
    assert helped_pages.named_in("Book 'The Ritz' in Paris from October 1st, for two adults. Then I pay") == ["The Ritz", "1", "Paris", "October", "two"]
    assert helped_pages._date("October 5th, 2023") == "2023-10-05" == helped_pages._date("2023-10-05")


def test_the_same_press_is_never_made_twice() -> None:
    shop = Shop()
    again = plan(("press", 4, ""), finished=False)
    shop.dead = False
    shop.items[4]["name"] = "Add to cart"  # its name stays, only what it shows changes
    assert run("Add the shirt to the cart, please", shop, again, again, plan(("press", 4, "")), plan())["status"] == "done"
    assert len(shop.pressed) == 1


@pytest.mark.parametrize("later", [
    (plan(("press", 4, ""), finished=False, not_offered="copy the first meaning"),),  # it knows that something is open
    (plan(("press", 4, ""), finished=False),) * 2,  # it says that it is not through
    (plan(), plan(finished=False)),  # the second reading says so
])
def test_half_a_job_is_not_called_done(later: tuple[dict[str, Any], ...]) -> None:
    shop = Shop()
    shop.items[4]["name"] = "Add to cart"
    first = plan(("press", 4, ""), finished=False)
    with pytest.raises(Unclear):
        run("Add the shirt to the cart, please", shop, first, first, *later)
    assert len(shop.pressed) == 1


def test_steps_that_change_nothing_do_not_make_two_plans_differ() -> None:
    shop = Shop()
    more = plan(("choose", 1, "Red"), ("fill", 2, "2"), ("untick", 3, ""), ("press", 4, ""))
    assert run(TWO, shop, RIGHT, more)["status"] == "done"
    assert shop.pressed == [("Red", "2", False)]


def test_what_appears_only_after_a_press_is_done_in_a_second_look() -> None:
    class Folded(Shop):
        def __init__(self) -> None:
            super().__init__()
            self.hidden = [self.items.pop(1)]
            self.items.append(thing(9, "button", "Options"))

        def __call__(self, tool: str, **a: Any) -> Any:
            if tool == "click" and a["ref"] == 9 and self.hidden:
                self.items.insert(1, self.hidden.pop())
                return "ok"
            return super().__call__(tool, **a)
    shop = Folded()
    opens = (plan(("press", 9, ""), finished=False), plan(("press", 9, ""), ("choose", 1, "Red"), ("fill", 2, "2"), ("press", 4, "")))
    assert run("Open the options and get me two red shirts.", shop, *opens, RIGHT, RIGHT)["status"] == "done"
    assert shop.pressed == [("Red", "2", False)]


def test_a_wish_that_the_page_never_mentions_is_told_to_the_person() -> None:
    end = run("Add two red silk shirts to the cart, please", Shop(), RIGHT, RIGHT)
    assert end["status"] == "done"
    assert '"silk"' in end["reason"]
    assert "said nothing" not in run(TWO.replace("get me", "add"), Shop(), RIGHT, RIGHT)["reason"]
