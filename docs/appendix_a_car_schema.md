# CAR schema reference

The executable contract is `AtomListEnvelope` in `backend/app/llm/schemas.py`.
`AtomEnvelope`, `AtomCondition`, `ConditionExpression`, and `AtomAction` define
its records. Frontier prompts embed generated JSON Schema from that source.

Export the exact current schema from an installed checkout:

```bash
python - <<'PY'
import json
from app.llm.schemas import AtomListEnvelope
print(json.dumps(AtomListEnvelope.model_json_schema(), indent=2))
PY
```

The outer object contains `atoms`. Supported records retain conditions and their
Boolean structure, action/modality and participant roles, relation, inherited
scope, guards, exceptions, override references and quotations as allowed by the
schema. Unsupported records retain source text and a reason. This active CAR
grammar does not expose all arithmetic operations supported by PolicyDSL.

See [rule semantics](rule_encoding_semantics.md) and [the audit](GENERALITY_ARCHITECTURE_AUDIT.md).
This restored reference supersedes the missing historical appendix file; it is
not a replacement paper manuscript.
