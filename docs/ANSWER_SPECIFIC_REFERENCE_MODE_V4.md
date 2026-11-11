# Answer-specific reference/mode cleanup V4

The broader binary-estimate comparison exposed a scoring ambiguity that should be
fixed before further tuning: a historical dataset label can denote a different
**answer mode** from the source-qualified literal target.  For example, a label
about whether an application route exists is not automatically a label about
whether an appointment is actually approved.

`bench.answer_specific_reference_v4` is evaluator-side research machinery.  It
leaves all V3 target and reference protocols unchanged and adds a separately
versioned reference binding and pack.  The V4 mapping records the proposition
that historical YES is understood to denote, including its answer mode, time,
scope, citations and limitations.  The sealed literal target remains the V3
target and cannot be rewritten by this mapping.

The pack records two independent relations:

- `polarity_relation`: aligned/reversed/unresolved between the original binary
  label and the separately qualified literal reference;
- `mode_relation`: aligned/conflict/unresolved between the literal target mode
  and the proposition attributed to the historical label.

`reference_coherent` is deliberately narrow: both reference values must be
binary and the modes must align.  A mode conflict is retained for sensitivity
analysis rather than silently scored as a literal-target error.  This flag does
not certify the English interpretation or make the historical label gold.

This change performs no model calls, rewrites no historical evidence, and does
not alter binary-estimate generation or support-audit selection.  A disputed
reference proposition should be replaced only in a new versioned mapping pack;
old packs and results remain replayable.
