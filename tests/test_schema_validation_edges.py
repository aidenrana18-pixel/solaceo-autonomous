"""The in-house JSON Schema subset: each keyword accepts and rejects as documented."""
from __future__ import annotations

import pytest

from solaceo_autonomous.schema_validation import SchemaValidationError, validate_instance

REJECT = [
    ("not a dict", 1),
    ({"bogus": 1}, 1),
    ({"type": "tuple"}, 1),
    ({"type": "integer"}, True),
    ({"const": 1}, True),
    ({"const": [1, 2]}, [1, 3]),
    ({"const": {"a": 1}}, {"b": 1}),
    ({"const": "1"}, 1),
    ({"enum": [1, 2]}, 3),
    ({"maxLength": 2}, "abc"),
    ({"pattern": "^a"}, "b"),
    ({"format": "date-time"}, "not a time"),
    ({"format": "date-time"}, "2026-12-17"),
    ({"format": "email"}, "x@y"),
    ({"minimum": 0}, -1),
    ({"maximum": 1}, 2),
    ({"minItems": 1}, []),
    ({"maxItems": 1}, [1, 2]),
    ({"uniqueItems": True}, [{"a": 1}, {"a": 1}]),
    ({"items": {"type": "string"}}, ["a", 1]),
    ({"required": "a"}, {}),
    ({"required": ["a"]}, {}),
    ({"properties": []}, {}),
    ({"properties": {}, "additionalProperties": False}, {"x": 1}),
]


@pytest.mark.parametrize("schema, value", REJECT)
def test_rejections(schema, value) -> None:
    with pytest.raises(SchemaValidationError):
        validate_instance(schema, value)


@pytest.mark.parametrize("schema, value", [
    ({"const": 1}, 1.0),
    ({"const": [1, {"a": True}]}, [1, {"a": True}]),
    ({"enum": ["x", 2]}, 2),
    ({"format": "date-time"}, "2026-12-17T00:00:00+11:00"),
    ({"uniqueItems": True, "items": {"type": "integer"}}, [1, 2]),
])
def test_acceptances(schema, value) -> None:
    validate_instance(schema, value)
