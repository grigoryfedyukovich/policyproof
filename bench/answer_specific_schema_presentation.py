"""Opt-in schema presentation; instance data and native validators are untouched."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Any, cast

PROFILE = "json-schema-2020-12-v1"
CITATION_DOMAINS_PROFILE = "json-schema-2020-12-citation-domains-v1"
PROFILES = frozenset({PROFILE, CITATION_DOMAINS_PROFILE})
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


def _catalog_domains(citation_catalog: Any) -> dict[str, list[str]]:
    if not isinstance(citation_catalog, list):
        raise ValueError("citation catalog must be an array")
    domains: dict[str, list[str]] = {
        "policy_text": [],
        "question": [],
        "scenario": [],
        "context": [],
    }
    public_sources = {"policy_text", "question", "scenario"}
    seen: set[str] = set()
    for entry in citation_catalog:
        if not isinstance(entry, dict):
            raise ValueError("citation catalog entry must be an object")
        citation_id = entry.get("citation_id")
        source = entry.get("source")
        if not isinstance(citation_id, str) or not citation_id:
            raise ValueError("citation catalog identity must be nonempty")
        if citation_id in seen:
            raise ValueError("duplicate citation catalog identity")
        seen.add(citation_id)
        if source not in public_sources:
            raise ValueError("unsupported citation catalog source")
        domains[source].append(citation_id)
        if source in {"question", "scenario"}:
            domains["context"].append(citation_id)
    if not domains["policy_text"]:
        raise ValueError("target citation profile requires policy_text citations")
    if not domains["question"]:
        raise ValueError("target citation profile requires question citations")
    return domains


def _required_array(
    properties: Any,
    required: Any,
    name: str,
    *,
    require_nonempty: bool,
) -> dict[str, Any]:
    if not isinstance(properties, dict) or not isinstance(properties.get(name), dict):
        raise ValueError("target response schema is missing " + name)
    if require_nonempty:
        if not isinstance(required, list) or name not in required:
            raise ValueError("target response schema does not require " + name)
        minimum = properties[name].get("minItems")
        if type(minimum) is not int or minimum < 1:
            raise ValueError("target response schema does not require nonempty " + name)
    elif isinstance(required, list) and name in required:
        raise ValueError("target response schema unexpectedly requires " + name)
    field = cast(dict[str, Any], properties[name])
    if field.get("type") != "array" or not isinstance(field.get("items"), dict):
        raise ValueError("target response schema has malformed " + name)
    items = field["items"]
    if items.get("type") != "string":
        raise ValueError("target response schema citation items must be strings")
    return field


def _bind_array_domain(field: dict[str, Any], allowed_ids: list[str]) -> None:
    items = field["items"]
    if "enum" in items and items["enum"] != allowed_ids:
        raise ValueError("target response schema already has a different citation domain")
    if "uniqueItems" in field and not isinstance(field["uniqueItems"], bool):
        raise ValueError("target response schema has malformed duplicate constraint")
    items["enum"] = copy.deepcopy(allowed_ids)
    field["uniqueItems"] = True


def bind_target_citation_domains(schema: dict[str, Any], citation_catalog: Any) -> dict[str, Any]:
    """Bind only V2 target citation arrays to the domains native validation enforces.

    The native request, catalog and validators remain unchanged. This function is
    intentionally structural rather than recursive so unrelated evidence arrays in
    future schemas are never silently rewritten.
    """
    if not isinstance(schema, dict):
        raise ValueError("target response schema must be an object")
    result = copy.deepcopy(schema)
    domains = _catalog_domains(citation_catalog)

    properties = result.get("properties")
    required = result.get("required")
    policy = _required_array(properties, required, "policy_evidence_ids", require_nonempty=True)

    definitions = result.get("$defs")
    if not isinstance(definitions, dict) or not isinstance(definitions.get("LiteralTarget"), dict):
        raise ValueError("target response schema is missing $defs.LiteralTarget")
    literal = definitions["LiteralTarget"]
    literal_properties = literal.get("properties")
    literal_required = literal.get("required")
    question = _required_array(
        literal_properties,
        literal_required,
        "question_evidence_ids",
        require_nonempty=True,
    )
    context = _required_array(
        literal_properties,
        literal_required,
        "context_evidence_ids",
        require_nonempty=False,
    )

    _bind_array_domain(policy, domains["policy_text"])
    _bind_array_domain(question, domains["question"])
    _bind_array_domain(context, domains["context"])
    return result


def _schemas(schema: dict[str, Any]) -> Iterator[Any]:
    """Visit schema locations only: const/default/examples are literal instance data."""
    for key, value in schema.items():
        if key in _MAPS and isinstance(value, dict):
            yield from value.values()
        elif key in _ARRAYS and isinstance(value, list):
            yield from value
        elif key in _SINGLES:
            yield value


@lru_cache(maxsize=64)
def _check_serialized_schema(raw: str, check: Callable[[Any], None]) -> None:
    check(json.loads(raw))


def _cache_key(schema: dict[str, Any] | bool) -> str | None:
    try:
        raw = json.dumps(schema, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return None
    # json.dumps accepts some Python values that the metaschema rejects, such
    # as tuples in place of schema arrays. Keep those on the direct check path.
    return raw if json.loads(raw) == schema else None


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
        key = _cache_key(schema)
        if key is None:
            Draft202012Validator.check_schema(schema)
        else:
            _check_serialized_schema(key, Draft202012Validator.check_schema)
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
