# Source-scoped field packets

`bench.answer_specific_source_field_packet` adds an opt-in source-reference
presentation. It addresses inconsistent treatment of institution-specific fields
without changing historical references, uncertainty gates or native binary review.

The helper handles supported **structured institutional records** already included
in a defined V2 `supplied_snapshot` payload. HTML/page intake remains separate.
`prepare_packet` verifies the original source request seal, full literal target,
public/policy hashes, exact document bytes and the existing typed record parse.
It matches the record's URL, hash, observations and quote spans to the evidence
already shown in the public scenario. A second valid record from another object
cannot silently replace that snapshot. Candidate/evaluator labels are rejected
structurally; free-text semantic leakage still requires operator review.

## Relationships and scope

Each `SourceRelationship` names observed field paths, exact policy quote spans,
a condition proposition, a policy proposition, implication direction and scope
limits. For condition C and policy proposition P:

| Relation | Claim for independent assessment |
| --- | --- |
| `necessary` | P implies C |
| `sufficient` | C implies P |
| `equivalent` | Both directions |
| `no_qualified_relation` | No implication is asserted |

Supported scope labels distinguish API access to CC0 imagery, image-program
designation, work public-domain status and catalogue-data licensing. Different
scope labels cannot claim `same_scope`. `not_established` states that the packet
makes no transfer claim; the reviewer must independently assess whether the full
policy supports a bridge. It does not require an undetermined answer.

A field attached to an artwork is not automatically irrelevant to image access
when its institution documents that relationship. Conversely, an API availability
condition is not automatically equivalent to designation of the exact image.
Dataset licensing does not license every depicted image. Required third-party
rights remain separate from image-program status, including when the original
question explicitly asks for their conjunction.

Packets carry **operator-reviewed hypotheses for independent review**, not
machine-verified semantic implications or an answer oracle. Their scope applies
only to the image-program component; `publication_authority` remains `none`.
Reviewer identity/timestamps remain evaluator-side provenance. The model receives
the observed fields, source quotes, relations and limits, with explicit guidance
to reject unsupported relationships and explain any counterexample or scope gap.

## Library sequence

```python
from bench.answer_specific_source_field_packet import (
    prepare_packet, verify_packet, prepare_reference_request,
)

# base_request is a newly prepared source-only request with the full literal_target,
# complete original public input and unchanged response schema. Build from the
# source builder, rather than editing an already dispatched/frozen request.
packet = prepare_packet(base_request, literal_target, parsed_record,
                        literal_document_bytes, reviewed_packet_specification)
verify_packet(packet, base_request, literal_target, parsed_record,
              literal_document_bytes)
request = prepare_reference_request(base_request, packet, literal_target,
                                    parsed_record, literal_document_bytes)
```

Export `PacketSpecification.model_json_schema()` for the full specification.
New request protocols are `answer-specific-source-field-packet-v1/reference`.
Public text, full target and response schema stay unchanged; packet/prompt bytes
and all bindings enter the new request hash. No raw reply is edited or rewrapped.
Use [P0 dispatch preflight](ANSWER_SPECIFIC_EXPERIMENT_IO.md#schema-and-dispatch-preflight)
to freeze and recheck every new request before sending it.

Failed source mapping stays in the experiment's denominator. Rechecking exposed
cases under this new presentation is a separately registered development test,
with a new call cap and no retries. Agreement does not establish population
precision or justify overwriting an old reference disagreement or TP/TN score.

The optional [CMA primary-image observation profile](ANSWER_SPECIFIC_FACT_COMPLETION_V2.md#opt-in-cma-primary-image-observations)
can supply literal image URL/file observations alongside object status. Packet
verification replays that explicit parser profile and binds the complete
observation list to the same V2 public snapshot. Structural annotations on present
fields remain visible; top-level missing-field diagnostics remain evaluator-only.
Image observations provide evidence for independent scope assessment, without
changing a packet's necessary/sufficient direction or declaring a licence grant.
