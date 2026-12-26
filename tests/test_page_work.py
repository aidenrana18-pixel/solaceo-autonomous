from __future__ import annotations

import base64
import struct
import zlib
from typing import Any

import pytest

from solaceo_autonomous import page_work
from solaceo_autonomous.pilot import Unclear, Unheard


def png(rows: list[bytes], width: int) -> str:
    def part(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + b"\0\0\0\0"
    head = struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0)
    return base64.b64encode(b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head) + part(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows))) + part(b"IEND", b"")).decode()


class Form:
    """Two text fields, two boxes and a button, as a browser would list them."""

    def __init__(self, **odd: Any) -> None:
        self.text, self.ticked, self.focus, self.sent, self.log = {1: "", 2: ""}, {3: False, 4: False}, 0, False, list[str]()
        self.whole, self.odd = False, odd

    def __call__(self, need: str, **args: Any) -> Any:
        self.log.append(need)
        if need == "look":
            def one(ref: int, tag: str, text: str, kind: str | None, box: list[int], **more: Any) -> dict[str, Any]:
                return {"ref": ref, "tag": tag, "text": text, "type": kind, "value": None, "checked": None, "class": None, "color": None, "box": box} | more
            return [one(0, "div", "", None, [0, 0, 20, 20]), one(9, "label", "Name", None, [0, 0, 5, 5]), one(1, "input", "", "text", [8, 0, 5, 5], value=self.text[1]),
                    one(2, "input", "", "password", [8, 40, 5, 5], value=self.text[2]), one(3, "input", "", "checkbox", [0, 60, 5, 5], checked=self.ticked[3]),
                    one(4, "input", "", "checkbox", [10, 60, 5, 5], checked=self.ticked[4]), one(5, "button", "Submit", None, [0, 80, 9, 9])]
        if need == "screenshot":
            return png([(b"\0\0\0" if self.sent and not self.odd.get("dead") else b"\xff\xff\xff") * 20] * 20, 20)
        if need == "click":
            self.focus, self.whole = args["ref"], False
            if self.focus in self.ticked:
                self.ticked[self.focus] = not self.ticked[self.focus]
            self.sent |= self.focus == 5
        elif need == "press":
            self.whole = args["key"] == "Control+A"
        elif need == "type" and not self.odd.get("deaf"):
            self.text[self.focus] = ("" if self.whole else self.text[self.focus]) + args["text"]
            self.whole = False
        return "ok"


def test_a_request_is_taken_apart_but_not_what_stands_in_quotes() -> None:
    assert page_work.steps('Enter "a, then press b" into the text field, tick the 2nd checkbox, and press Submit.') == [
        'Enter "a, then press b" into the text field', "tick the 2nd checkbox", "press Submit"]


def test_it_fills_ticks_and_sends_and_a_text_that_stood_there_is_replaced() -> None:
    form = Form()
    form.text[1] = "left from before"
    end = page_work.carry_out('Enter "Ann" into the Name field, click the 2nd checkbox and press submit.', form)
    assert end["status"] == "done" and form.text == {1: "Ann", 2: ""} and form.ticked == {3: False, 4: True} and form.sent


def test_a_box_that_is_ticked_already_stays_ticked() -> None:
    form = Form()
    form.ticked[3] = True
    page_work.carry_out("Tick the first checkbox and press Submit", form)
    assert form.ticked[3]


@pytest.mark.parametrize("request_", ['Enter "a" into the Name field and juggle.', "Book me the cheapest flight.", ""])
def test_nothing_is_touched_before_every_step_is_understood(request_: str) -> None:
    form = Form()
    with pytest.raises(Unclear):
        page_work.carry_out(request_, form)
    assert form.log == []


def test_it_asks_if_a_name_is_not_there_or_a_field_does_not_keep_its_text_or_the_page_does_not_answer() -> None:
    for request, form in (('Click on "Delete"', Form()), ('Enter "a" into the text field', Form()), ('Enter "a" into the Name field', Form(deaf=True)),
                          ("Press submit", Form(dead=True))):
        with pytest.raises(Unclear):
            page_work.carry_out(request, form)


def test_pictures_are_read() -> None:
    step, rows = page_work.pixels(png([b"\1\2\3" * 4, b"\4\5\6" * 4], 4))
    assert step == 3 and rows == [b"\1\2\3" * 4, b"\4\5\6" * 4]


@pytest.mark.parametrize("happened", [True, False])
def test_a_last_press_that_was_interrupted_is_only_made_again_if_the_page_has_not_answered(happened: bool) -> None:
    form, died = Form(), []

    def call(need: str, **args: Any) -> Any:
        if need == "click" and not died:
            died.append(1)
            if happened:
                form(need, **args)
            raise Unheard("interrupted")
        return form(need, **args)
    assert page_work.carry_out("Press submit", call)["status"] == "done"
    assert form.log.count("click") == 1 and form.sent
