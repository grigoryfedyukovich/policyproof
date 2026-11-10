# Answer-specific V3.3: coverage and uncertainty revalidation

This additive development protocol reviews the actual support for a code-owned
literal target. It does not change earlier requests, replies, scores or global
answer admission. It needs the ordinary literal-answer bundle from
`answer_specific_policy_qualification_v32` and exact first-response bytes, not a
source graph or a purportedly validated artifact supplied by the caller.

The reviewer assesses six target fields against the decisive grounds. Merely
copying the right target into a packet does not establish that an inference
answers its full scope. Every included ground and the rationale also receive a
source-fidelity check; unsupported unused claims cannot be ignored when confirming
a revised answer.

The uncertainty catalog contains all answer uncertainties and all target-author
limitations. A known effect requires two policy-cited conditional answers under
the same hypothesis's true/false values. Different answers mean a reported
answer-changing uncertainty; equal answers mean reported invariance. Unknown
effects remain unresolved. These conditional judgments are **empirical source
reviews, not formally admitted counterexamples**. Code checks identities, complete
coverage, citation domains and consistency of the reported polarity pair. It
cannot establish natural-language entailment, relevance of the hypothesis,
exhaustiveness, or preservation of observed facts merely from these strings.

The code-derived action is:

| Review finding | Action |
|---|---|
| Binary answer, full coverage/fidelity and only matching invariant effects | retain |
| Only unresolved concerns | retain with concerns |
| Explicit narrowing, unsupported included claim, reported changing effect, or invariant answer opposite the parent | reconsider |
| Valid parent abstention | reconsider |
| Invalid review | operational failure; no new candidate |

Reconsideration is limited to one fresh answer attempt. It may change polarity,
correct a rationale, or resolve an abstention, while code retains the same literal
target. A binary revision receives a separate review of its exact bytes. That
confirmation sees the complete source and revised answer, but not earlier review
verdicts or correction instructions. Original and newly discovered uncertainties
remain mandatory in confirmation even if the revision omits them. Their
descriptions/evidence carry forward; their earlier assessments do not.

`select_answer` implements a **baseline-preserving experimental selection rule**:
only a fully source-reviewed binary revision replaces the original empirical
answer. Missing, malformed, abstaining or unconfirmed optional stages preserve
the original output and expose their statuses. Unresolved concerns do not create
automatic vetoes. This can retain an incorrect or unverified original; it must
not be presented as a certified answer or a production release gate. The returned
`selected_answer_source_review_complete` distinguishes reviewer-supported output
from preserved baseline output, and semantic truth/publication authority remain
false/none throughout. A different selection rule needs a separate prospective
comparison, not a retrospective change to scores.

```python
from bench import answer_specific_revalidation_v33 as check

bundle = check.prepare_review_bundle(
    answer_bundle, initial_first_bytes, protocol=check.PROTOCOL_V331
)
# Freeze and dispatch only bundle["request"] to a fresh isolated reviewer.
result = check.validate_review(bundle, review_first_bytes)
revision_first_bytes = confirmation_first_bytes = None

if result["status"] == "valid" and result["assessment"]["action"] == "reconsider":
    revision = check.prepare_revision_bundle(bundle, review_first_bytes)
    # Dispatch only revision["request"] once, in a fresh isolated context.
    candidate = check.validate_revision(revision, revision_first_bytes)
    if candidate["status"] == "valid" and candidate["native_parent"]["proposal"]["answer"] in {"yes", "no"}:
        confirmation = check.prepare_review_bundle(
            answer_bundle, revision_first_bytes, revision_bundle=revision
        )
        # Dispatch only confirmation["request"] to another isolated reviewer.

final = check.select_answer(
    bundle, review_first_bytes,
    raw_revision=revision_first_bytes,
    raw_confirmation=confirmation_first_bytes,
)
```

The low-level factories do not dispatch models or enforce a collection ledger.
The experiment operator must reserve at most **three new calls per frozen parent**
(review, conditional revision, conditional confirmation), capture one first reply
per stage exclusively, freeze whole raw waves before validation, and freeze all
downstream requests before dispatch. No retries, adapters, labels in responder
context, unused-slot reassignment or repeated revisions. Supply absent stages as
missing when finalizing; do not silently exclude their parents from the denominator.
Invalid revisions and valid revision abstentions must not receive confirmation.
If the first review never arrives, `select_answer(bundle, None)` records a missing
review and preserves the baseline without inventing raw reply bytes.

Actual model request hashes remain separate from the derived ordinary V3 native
representation used for validation. Bundle verification reconstructs from exact
parent/review bytes rather than trusting an edited result's status or judgments.
Confirmation request reconstruction checks the revision origin too.

Run the affected suite in the normal environment:

```sh
.venv/bin/python -B -m pytest tests/test_answer_specific*.py
.venv/bin/ruff check bench/answer_specific_revalidation_v33.py tests/test_answer_specific_revalidation_v33.py
.venv/bin/mypy --explicit-package-bases --follow-imports=silent bench/answer_specific_revalidation_v33.py
```

Synthetic controls exercise answer-changing registration, amount-only rate
uncertainty, target narrowing, omitted limitations, unused false commitments,
inherited uncertainty, confirmed polarity correction and abstention recovery.
They are contract tests, not a natural-language truth oracle or measured empirical
gain. A live comparison must preserve frozen parents and both reference views and
report gains, wrong introductions, correct losses, abstentions, source-review
status and operational attrition across every registered case. Keep generated
results and raw replies local and outside Git commits.

## Prospective V3.3.1 format

Select `protocol=PROTOCOL_V331` for the simplified prospective wire. The default
remains strict V3.3 for exact historical reconstruction. Neither version accepts
the other's replies or adapts closed results.

V3.3.1 has one coverage reason field; there is no separate `unsupported_step` to
duplicate or misclassify an explanation. Narrowing still requires a decisive
ground and policy evidence, while the already bound literal question need not be
cited again on every row. All six fields and every included commitment remain
mandatory. Missing, extra or foreign keys still fail.

Uncertainty assessments no longer author an `effect` label. Code derives it from
the two conditional answers. Branch `evidence_ids` can include both policy and
case handles, but must include policy evidence. A branch can be `undetermined`
when remaining unsettled necessary conditions prevent a categorical answer.
Either undetermined branch produces an unresolved assessment; two undetermined
branches do not establish invariance or qualify an affirmative/negative answer.
The exact wire, including such branches, remains in `wire_review`. No branches
also means unresolved. Partially supplied pairs, invented citations, case-only
branch provenance and extra proof metadata fail.

Reconsideration and confirmation preserve the selected version. Original strict
V3.3 raw bytes, request identities, invalid outcomes and scores remain unchanged.
V3.3.1 qualification is deterministic until a separately registered fresh model
check runs; successful unit tests must not be represented as live-model efficacy.

## Separate prediction experiment

The opt-in [binary-estimate comparison](ANSWER_SPECIFIC_BINARY_ESTIMATE.md) uses
the same V3.3.1 audit with a distinct reconstructible answer origin. It records
predictions and source qualification separately and does not use reconsideration
or `select_answer`. This leaves the original baseline-preserving protocol intact.
