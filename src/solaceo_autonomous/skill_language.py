"""A small, safe, typed language for skills that are programs rather than advice.

Programs are nested tuples such as ``("take", ("int", 2), ("sort", ("x",)))``. They work on
whole numbers and lists of whole numbers, cannot loop forever, and reach nothing outside their
arguments. Every value has a size limit. A step that breaks a rule raises ``SkillRuntimeError``.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import operator
from typing import Any

MAX_LIST = 64
MAX_INT = 1_000_000
MAX_NODES = 80

# L list, I whole number, B yes/no, F number->number, P number->yes/no,
# G two numbers->number, H number->list.
TYPES = frozenset("LIBFPGH")
Expr = tuple[Any, ...]


class SkillRuntimeError(ValueError):
    """A program broke a size, range or type rule."""


@dataclass(frozen=True)
class Op:
    """One building block: a primitive, or a learned skill once it is in the library."""
    name: str
    args: str
    ret: str
    fn: Callable[..., Any]


def _int(value: int) -> int:
    if -MAX_INT <= value <= MAX_INT:
        return value
    raise SkillRuntimeError("number out of range")


def _list(value: tuple[int, ...]) -> tuple[int, ...]:
    if len(value) <= MAX_LIST:
        return value
    raise SkillRuntimeError("list too long")


def _nth(k: int, xs: tuple[int, ...]) -> int:
    if 1 <= k <= len(xs):
        return xs[k - 1]
    raise SkillRuntimeError("no such position")


def _nonempty(fn: Callable[[tuple[int, ...]], int]) -> Callable[[tuple[int, ...]], int]:
    def wrapped(xs: tuple[int, ...]) -> int:
        if xs:
            return fn(xs)
        raise SkillRuntimeError("empty list")
    return wrapped


def _count_arg(k: int) -> int:
    if 0 <= k <= MAX_LIST:
        return k
    raise SkillRuntimeError("bad count")


def _divisor(k: int) -> int:
    if k > 0:
        return k
    raise SkillRuntimeError("bad divisor")


def _range(a: int, b: int) -> tuple[int, ...]:
    if b - a >= MAX_LIST:
        raise SkillRuntimeError("list too long")
    return tuple(range(a, b + 1))


def _map(f: Callable[[int], int], xs: tuple[int, ...]) -> tuple[int, ...]:
    return tuple([_int(f(v)) for v in xs])


def _zip(g: Callable[[int, int], int], xs: tuple[int, ...], ys: tuple[int, ...]) -> tuple[int, ...]:
    return tuple([_int(g(a, b)) for a, b in zip(xs, ys)])


def _scan(g: Callable[[int, int], int], xs: tuple[int, ...]) -> tuple[int, ...]:
    out: list[int] = []
    for v in xs:
        out.append(_int(g(out[-1], v)) if out else v)
    return tuple(out)


def _flat(h: Callable[[int], tuple[int, ...]], xs: tuple[int, ...]) -> tuple[int, ...]:
    out: list[int] = []
    for v in xs:
        out.extend(h(v))
        if len(out) > MAX_LIST:
            raise SkillRuntimeError("list too long")
    return tuple(out)


def _mod(k: int) -> Callable[[int], int]:
    _divisor(k)
    return lambda v: v % k


def _div(k: int) -> Callable[[int], int]:
    _divisor(k)
    return lambda v: v // k


PRIMITIVES: dict[str, Op] = {op.name: op for op in (
    # lists
    Op("cons", "IL", "L", lambda v, xs: _list((v, *xs))),
    Op("snoc", "LI", "L", lambda xs, v: _list((*xs, v))),
    Op("concat", "LL", "L", lambda a, b: _list(a + b)),
    Op("take", "IL", "L", lambda k, xs: xs[:_count_arg(k)]),
    Op("drop", "IL", "L", lambda k, xs: xs[_count_arg(k):]),
    Op("reverse", "L", "L", lambda xs: xs[::-1]),
    Op("sort", "L", "L", lambda xs: tuple(sorted(xs))),
    Op("unique", "L", "L", lambda xs: tuple(dict.fromkeys(xs))),
    Op("range", "II", "L", _range),
    Op("repeat", "II", "L", lambda v, n: (v,) * _count_arg(n)),
    Op("map", "FL", "L", _map),
    Op("filter", "PL", "L", lambda p, xs: tuple([v for v in xs if p(v)])),
    Op("filter_position", "PL", "L",
       lambda p, xs: tuple([v for i, v in enumerate(xs, 1) if p(i)])),
    Op("zip_with", "GLL", "L", _zip),
    Op("scan", "GL", "L", _scan),
    Op("flat_map", "HL", "L", _flat),
    Op("if_list", "BLL", "L", lambda c, a, b: a if c else b),
    Op("nil", "", "L", lambda: ()),
    # numbers
    Op("length", "L", "I", len),
    Op("sum", "L", "I", lambda xs: _int(sum(xs))),
    Op("maximum", "L", "I", _nonempty(max)),
    Op("minimum", "L", "I", _nonempty(min)),
    Op("first", "L", "I", _nonempty(lambda xs: xs[0])),
    Op("last", "L", "I", _nonempty(lambda xs: xs[-1])),
    Op("nth", "IL", "I", _nth),
    Op("count", "PL", "I", lambda p, xs: sum(1 for v in xs if p(v))),
    Op("add", "II", "I", lambda a, b: _int(a + b)),
    Op("subtract", "II", "I", lambda a, b: _int(a - b)),
    Op("multiply", "II", "I", lambda a, b: _int(a * b)),
    # yes/no
    Op("equal", "II", "B", operator.eq),
    Op("less", "II", "B", operator.lt),
    Op("contains", "IL", "B", lambda v, xs: v in xs),
    # number -> number
    Op("plus", "I", "F", lambda k: lambda v: v + k),
    Op("minus", "I", "F", lambda k: lambda v: v - k),
    Op("times", "I", "F", lambda k: lambda v: v * k),
    Op("modulo", "I", "F", _mod),
    Op("divided_by", "I", "F", _div),
    Op("always", "I", "F", lambda k: lambda v: k),
    Op("occurrences_in", "L", "F", lambda xs: xs.count),
    Op("item_of", "L", "F", lambda xs: lambda k: _nth(k, xs)),
    Op("then", "FF", "F", lambda f, g: lambda v: g(f(v))),
    # number -> yes/no
    Op("is_even", "", "P", lambda: lambda v: v % 2 == 0),
    Op("greater_than", "I", "P", lambda k: lambda v: v > k),
    Op("less_than", "I", "P", lambda k: lambda v: v < k),
    Op("equals", "I", "P", lambda k: lambda v: v == k),
    Op("in_list", "L", "P", lambda xs: lambda v: v in xs),
    Op("negate", "P", "P", lambda p: lambda v: not p(v)),
    Op("test_after", "FP", "P", lambda f, p: lambda v: p(f(v))),
    # two numbers -> number
    Op("g_add", "", "G", lambda: operator.add),
    Op("g_subtract", "", "G", lambda: operator.sub),
    Op("g_multiply", "", "G", lambda: operator.mul),
    Op("g_max", "", "G", lambda: max),
    Op("g_min", "", "G", lambda: min),
    # number -> list
    Op("copies", "I", "H", lambda k: lambda v: (v,) * _count_arg(k)),
    Op("self_copies", "", "H", lambda: lambda v: (v,) * _count_arg(v)),
    Op("count_up_to", "", "H", lambda: lambda v: _range(1, v)),
    Op("followed_by", "F", "H", lambda f: lambda v: (v, _int(f(v)))),
)}


def return_type(expr: Expr, ops: Mapping[str, Op] = PRIMITIVES, holes: str = "") -> str:
    """Check a program completely and return its type."""
    nodes = 0

    def visit(node: Any) -> str:
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES or not isinstance(node, tuple) or not node or not isinstance(node[0], str):
            raise SkillRuntimeError("malformed or oversized program")
        head = node[0]
        if head == "x" and len(node) == 1:
            return "L"
        if head in {"int", "$"}:
            if len(node) != 2 or type(node[1]) is not int:
                raise SkillRuntimeError("malformed leaf")
            if head == "int":
                _int(node[1])
                return "I"
            if not 0 <= node[1] < len(holes):
                raise SkillRuntimeError("unknown argument")
            return holes[node[1]]
        op = ops.get(head)
        if op is None or len(node) - 1 != len(op.args):
            raise SkillRuntimeError(f"unknown step {head!r}")
        if any(visit(child) != want for child, want in zip(node[1:], op.args)):
            raise SkillRuntimeError(f"wrong argument type for {head!r}")
        return op.ret

    return visit(expr)


def evaluate(expr: Expr, x: tuple[int, ...] = (), args: tuple[Any, ...] = (),
             ops: Mapping[str, Op] = PRIMITIVES) -> Any:
    """Run a program that ``return_type`` accepts."""
    head = expr[0]
    if head == "x":
        return x
    if head == "int":
        return expr[1]
    if head == "$":
        return args[expr[1]]
    return ops[head].fn(*[evaluate(child, x, args, ops) for child in expr[1:]])


def size(expr: Expr) -> int:
    if expr[0] in {"x", "int", "$"}:
        return 1
    return 1 + sum(size(child) for child in expr[1:])


def fill(template: Expr, args: tuple[Expr, ...]) -> Expr:
    """Put argument programs into a skill's holes."""
    if template[0] == "$":
        return args[template[1]]
    if template[0] in {"x", "int"}:
        return template
    return (template[0], *[fill(child, args) for child in template[1:]])


def to_json(expr: Expr) -> list[Any]:
    return [to_json(part) if isinstance(part, tuple) else part for part in expr]


def from_json(data: Any) -> Expr:
    if not isinstance(data, list) or not data:
        raise SkillRuntimeError("malformed program")
    return tuple(from_json(part) if isinstance(part, list) else part for part in data)
