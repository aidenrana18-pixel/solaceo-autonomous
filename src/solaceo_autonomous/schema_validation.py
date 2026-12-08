"""Fail-closed validator for the JSON Schema subset used by research contracts.

This is deliberately not a general JSON Schema implementation. Unsupported
keywords are rejected so schema authors cannot assume unimplemented semantics.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

SUPPORTED = {
    "$schema", "title", "description", "type", "additionalProperties",
    "required", "properties", "enum", "const", "minLength", "maxLength",
    "pattern", "minItems", "maxItems", "items", "minimum", "maximum",
    "uniqueItems", "format", "allOf", "if", "then",
}
TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}


class SchemaValidationError(ValueError):
    """Raised when a schema or instance fails validation."""


def _matches_type(value: Any, expected: str) -> bool:
    target = TYPE_MAP[expected]
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, target)


def _json_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is bool and type(right) is bool and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_json_equal(left[k], right[k]) for k in left)
    return left == right


def _validate(schema: dict[str, Any], value: Any, path: str) -> None:
    if not isinstance(schema, dict):
        raise SchemaValidationError(f"{path}: schema must be an object")
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise SchemaValidationError(f"{path}: unsupported schema keywords: {sorted(unknown)}")

    expected = schema.get("type")
    if expected is not None:
        if expected not in TYPE_MAP:
            raise SchemaValidationError(f"{path}: unsupported schema type {expected!r}")
        if not _matches_type(value, expected):
            raise SchemaValidationError(f"{path}: expected {expected}")

    if "const" in schema and not _json_equal(value, schema["const"]):
        raise SchemaValidationError(f"{path}: value does not match const")
    if "enum" in schema and not any(_json_equal(value, option) for option in schema["enum"]):
        raise SchemaValidationError(f"{path}: value is not in enum")

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise SchemaValidationError(f"{path}: string is shorter than minLength")
        if len(value) > schema.get("maxLength", float("inf")):
            raise SchemaValidationError(f"{path}: string exceeds maxLength")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            raise SchemaValidationError(f"{path}: string does not match pattern")
        if schema.get("format") == "date-time":
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError as exc:
                raise SchemaValidationError(f"{path}: invalid date-time") from exc
            if "T" not in value or parsed.tzinfo is None:
                raise SchemaValidationError(f"{path}: date-time must include a timezone")
        elif "format" in schema:
            raise SchemaValidationError(f"{path}: unsupported format {schema['format']!r}")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", float("-inf")):
            raise SchemaValidationError(f"{path}: number is below minimum")
        if value > schema.get("maximum", float("inf")):
            raise SchemaValidationError(f"{path}: number exceeds maximum")

    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise SchemaValidationError(f"{path}: array has too few items")
        if len(value) > schema.get("maxItems", float("inf")):
            raise SchemaValidationError(f"{path}: array has too many items")
        if schema.get("uniqueItems"):
            canonical = [json.dumps(item, sort_keys=True, separators=(",", ":")) for item in value]
            if len(set(canonical)) != len(value):
                raise SchemaValidationError(f"{path}: array items are not unique")
        if "items" in schema:
            for index, item in enumerate(value):
                _validate(schema["items"], item, f"{path}[{index}]")

    if isinstance(value, dict):
        required = schema.get("required", [])
        if not isinstance(required, list) or any(not isinstance(k, str) for k in required):
            raise SchemaValidationError(f"{path}: invalid required declaration")
        missing = set(required) - set(value)
        if missing:
            raise SchemaValidationError(f"{path}: missing required properties {sorted(missing)}")
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            raise SchemaValidationError(f"{path}: properties must be an object")
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(properties)
            if extra:
                raise SchemaValidationError(f"{path}: unexpected properties {sorted(extra)}")
        for key, item in value.items():
            if key in properties:
                _validate(properties[key], item, f"{path}.{key}")

    for index, branch in enumerate(schema.get("allOf", [])):
        _validate(branch, value, f"{path}.allOf[{index}]")
    condition = schema.get("if")
    if condition is not None:
        try:
            _validate(condition, value, f"{path}.if")
        except SchemaValidationError:
            pass
        else:
            if "then" in schema:
                _validate(schema["then"], value, f"{path}.then")


def validate_instance(schema: dict[str, Any], instance: Any) -> None:
    """Validate one instance against the supported fail-closed schema subset."""
    _validate(schema, instance, "$")
