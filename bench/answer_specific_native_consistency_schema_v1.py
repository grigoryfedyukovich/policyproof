"""Schema-visible presentation of native caveat role/effect consistency.

This profile is additive. It does not replace the native runtime validator. It
publishes the already-enforced same-fact consistency rule so malformed replies
can be rejected by JSON Schema before native semantic validation.
"""

from __future__ import annotations

import copy
from typing import Any

from bench import answer_specific_schema_presentation as presentation

PROFILE = "json-schema-2020-12-native-caveat-consistency-v1"
GUIDANCE = """
Schema-visible native consistency: for each sealed fact/notice ID, a
contextual_procedural_note is non-substantive and therefore MUST NOT be paired
with answer_changes or unresolved for that same fact. Use a substantive source
role only when the existing predicate-specific evidence requirements are met.
Use unresolved_source_role, with an unknown fact and unresolved effect, when the
source role itself is genuinely unresolved. Do not relabel a notice merely to
satisfy this presentation constraint. The unchanged native runtime validator
remains authoritative.
"""

_FORBIDDEN_CONTEXTUAL_EFFECTS = ("answer_changes", "unresolved")


def _required_object_property(schema: dict[str, Any], name: str) -> dict[str, Any]:
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not isinstance(properties.get(name), dict):
        raise ValueError("native consistency schema is missing " + name)
    value = properties[name]
    if value.get("type") != "object" or not isinstance(value.get("properties"), dict):
        raise ValueError("native consistency schema has malformed " + name)
    return value


def bind_same_fact_role_effect(
    schema: dict[str, Any], *, fact_ids: list[str] | tuple[str, ...]
) -> dict[str, Any]:
    """Expose the existing contextual-role/effect guard in JSON Schema.

    The fact IDs are code-owned and must be present in both the native
    ``fact_assessments`` object and the caveat ``source_caveat_assessments``
    object. The transformation is presentation-only and never mutates the input.
    """

    if not fact_ids or len(set(fact_ids)) != len(fact_ids):
        raise ValueError("native consistency profile requires unique fact identities")
    result = copy.deepcopy(schema)
    facts = _required_object_property(result, "fact_assessments")
    caveats = _required_object_property(result, "source_caveat_assessments")
    fact_properties = facts["properties"]
    caveat_properties = caveats["properties"]
    if any(fid not in fact_properties or fid not in caveat_properties for fid in fact_ids):
        raise ValueError("native consistency profile fact identity is not schema-owned")

    constraints = list(result.get("allOf", []))
    if not isinstance(constraints, list):
        raise ValueError("native consistency schema has malformed root allOf")
    for fact_id in fact_ids:
        constraints.append(
            {
                "if": {
                    "properties": {
                        "source_caveat_assessments": {
                            "properties": {
                                fact_id: {
                                    "properties": {
                                        "role": {"const": "contextual_procedural_note"}
                                    },
                                    "required": ["role"],
                                }
                            },
                            "required": [fact_id],
                        }
                    },
                    "required": ["source_caveat_assessments"],
                },
                "then": {
                    "properties": {
                        "fact_assessments": {
                            "properties": {
                                fact_id: {
                                    "not": {
                                        "properties": {
                                            "effect": {
                                                "enum": list(_FORBIDDEN_CONTEXTUAL_EFFECTS)
                                            }
                                        },
                                        "required": ["effect"],
                                    }
                                }
                            },
                            "required": [fact_id],
                        }
                    },
                    "required": ["fact_assessments"],
                },
            }
        )
    result["allOf"] = constraints
    return presentation.present_schema(result)
