"""Constrain reviewer output while retaining the inline Cedar frame semantics."""

from jsonschema import Draft202012Validator, ValidationError

from . import r89_source_alternatives as legacy
from . import r812_frame_inline_targets as inline
from .authoring import parse_json
from .study import digest, stable

PROTOCOL = "policyproof-r814-structured-source-frame-v1"


def closed_object(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def constrained(node):
    """Project the current inline schema onto the native structured-output subset."""
    if "$ref" in node:
        return {"$ref": node["$ref"]}
    if choices := node.get("anyOf", node.get("oneOf")):
        # Inline oneOf branches have distinct kind or status tags.
        return {"anyOf": [constrained(branch) for branch in choices]}
    if "const" in node:
        return {"type": node["type"], "enum": [node["const"]]}
    kind = node["type"]
    if kind == "object":
        return closed_object({key: constrained(value) for key, value in node["properties"].items()})
    if kind == "array":
        return {"type": kind, "items": constrained(node["items"])}
    return {"type": kind, "enum": node["enum"]} if "enum" in node else {"type": kind}


def response_schema():
    """Keep every inline alternative, using null for an unspecified Boolean term."""
    schema = inline.REPLY.json_schema()
    definitions = schema.pop("$defs")
    terms = definitions["Condition"]["properties"]["terms"]
    attribute = terms["propertyNames"]["$ref"].removeprefix("#/$defs/")
    nullable_boolean = {"anyOf": [terms["additionalProperties"], {"type": "null"}]}
    definitions["Condition"]["properties"]["terms"] = closed_object(
        dict.fromkeys(definitions.pop(attribute)["enum"], nullable_boolean)
    )
    return closed_object({"response": constrained(schema)}) | {
        "$defs": {name: constrained(node) for name, node in definitions.items()}
    }


def packet(source, slot, capture_id):
    return inline.packet(source, slot, capture_id) | {
        "protocol": PROTOCOL,
        "instructions": inline.INSTRUCTIONS
        + " Put the reviewed or abstain object in response. Supply every schema field. "
        "Use null for inapplicable optional values, including unstated condition terms, "
        "and empty arrays for unresolved or excludes when there are none. Use false only "
        "for a negative condition.",
        "response_schema": response_schema(),
    }


def admit(raw, issued, *, limit=legacy.MAX_ASSIGNMENTS):
    """Validate raw bytes before unwrapping and passing the frame to the inline compiler."""
    source = issued["source"]
    if issued != packet(source, issued["reviewer"], issued["capture_id"]):
        raise ValueError("structured review packet changed")
    receipt = {
        "protocol": PROTOCOL,
        "packet_sha256": digest(stable(issued)),
        "schema_sha256": digest(stable(issued["response_schema"])),
        "response_sha256": digest(raw),
    }
    try:
        envelope = parse_json(raw)
    except (ValueError, RecursionError) as error:
        return receipt | {"status": "invalid_json", "error": str(error)}, None
    try:
        Draft202012Validator(issued["response_schema"]).validate(envelope)
    except ValidationError as error:
        return receipt | {"status": "invalid_schema", "error": error.message}, None

    response = envelope["response"]
    if response["status"] == "reviewed":
        frame = response["frame"]
        for rule in (*frame["grants"], *frame["barriers"], *frame["waivers"]):
            terms = rule["when"]["terms"]
            rule["when"]["terms"] = {
                key: value for key, value in terms.items() if value is not None
            }
    try:
        semantic_reply = stable(response)
    except UnicodeError:
        return receipt | {"status": "invalid_json", "error": "invalid Unicode in response"}, None
    prior_packet = inline.packet(source, issued["reviewer"], issued["capture_id"])
    result, compiled = inline.admit(semantic_reply, prior_packet, limit=limit)
    return result | receipt | {"semantic_reply_sha256": digest(semantic_reply)}, compiled
