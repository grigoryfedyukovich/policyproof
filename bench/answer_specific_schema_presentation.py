"""Opt-in schema presentation; instance data and native validators are untouched."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

PROFILE = "json-schema-2020-12-v1"
DIALECT = "https://json-schema.org/draft/2020-12/schema"
_MAPS = {"$defs", "definitions", "properties", "patternProperties", "dependentSchemas"}
_ARRAYS = {"allOf", "anyOf", "oneOf", "prefixItems"}
_SINGLES = {
    "additionalProperties",
    "unevaluatedProperties",
    "unevaluatedItems",
    "items",
    "contains",
    "not",
    "if",
    "then",
    "else",
    "propertyNames",
    "contentSchema",
}


class SchemaDependencyError(RuntimeError):
    """Required formal validation is unavailable; no dispatch may proceed."""


def _schemas(schema: dict[str, Any]) -> Iterator[Any]:
    """Visit schema locations only: const/default/examples are literal instance data."""
    for key, value in schema.items():
        if key in _MAPS and isinstance(value, dict):
            yield from value.values()
        elif key in _ARRAYS and isinstance(value, list):
            yield from value
        elif key in _SINGLES:
            yield value


def check_schema(schema: Any) -> None:
    """Check the supported declared dialect, without a dependency install or fallback.

    Research dispatch requires the already-declared ``dev`` extra. Legacy capture
    and replay never call this opt-in boundary and remain dependency-independent.
    """
    if not isinstance(schema, (dict, bool)):
        raise ValueError("response schema must be an object or Boolean")
    if isinstance(schema, dict) and schema.get("$schema", DIALECT) != DIALECT:
        raise ValueError("only the JSON Schema 2020-12 dialect is supported")

    def check_enums(value: Any) -> None:
        if not isinstance(value, dict):
            return
        # Empty enum is unsatisfiable (though permitted by the 2020-12
        # metaschema). This dispatch profile rejects it, never deletes it.
        if value.get("enum") == []:
            raise ValueError("empty enum is unsupported by the dispatch profile")
        for child in _schemas(value):
            check_enums(child)

    check_enums(schema)
    try:
        from jsonschema import Draft202012Validator, SchemaError
    except ImportError as error:
        raise SchemaDependencyError(
            "schema preflight requires the declared jsonschema dev dependency"
        ) from error
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        raise ValueError("invalid response schema: " + error.message) from error


def present_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Remove only empty allOf at schema locations and declare/check the dialect.

    An empty allOf imposes no predicates, but is invalid schema syntax. Empty
    anyOf/oneOf/enum and every other malformed constraint still fail preflight.
    The input, including all literal data, is never mutated.
    """
    result = copy.deepcopy(schema)

    def visit(value: Any) -> None:
        if not isinstance(value, dict):
            return
        if value.get("allOf") == []:
            del value["allOf"]
        for child in _schemas(value):
            visit(child)

    visit(result)
    result.setdefault("$schema", DIALECT)
    check_schema(result)
    return result
