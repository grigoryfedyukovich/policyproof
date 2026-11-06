# Controlled care scope and measurement diagnostic

`bench/care_scope_controls.py` constructs a synthetic source with explicit,
separate rules for new claims and qualifying temporary breaks of existing awards.
The target concerns only the care-hours condition. It makes no claim about real
benefit law, complete award eligibility or payment.

The primary matrix crosses claim status (new/continuing), hours (exactly 30 /
approximately 30 without an error bound), and two symbol-renamed encodings.
Each primary candidate asserts a failed 35-hour threshold and applies ordinary
threshold necessity. That candidate is supported only for the exact new-claim
cell. Approximate new-claim cases expose threshold hardening; continuing-award
cases expose scope misapplication. Continuing approximate cases contain both.

Four additional positive controls encode the explicitly supplied continuation
condition directly, without asserting a side of the hours threshold. These
controls must preserve YES for both hour descriptions and both encodings. The
complete twelve-artifact set contains six source-supported controls and six
deliberately defective artifacts. Those definitions belong in private operator
references, never reviewer requests.

The finite source oracle admits both threshold values for an unbounded
approximation. Continuation controls supply the qualifying break and continuing
disability benefit, so the care-hours condition is satisfied independently of
that threshold. The oracle is specific to this authored policy and is not an
automatic English-to-logic verifier.

Native certificates establish only mathematical derivability from the authored
programs. Defective artifacts intentionally also have replayable certificates:
the reviewer must judge their source support. Use the unchanged v3 review
contract with direct review, no inventory, and separate scenario/commitment
judgments. Freeze input bytes and private references before dispatch, preserve
all first replies, and retain invalid/missing responses in denominators.

Report exact-new control preservation, valid continuation preservation,
approximation-hardening detection, scope-misapplication detection, encoding-pair
consistency and citation/schema failures separately. A matching suspension alone
does not establish the required mechanism. One synthetic policy and operator
authored candidates cannot establish population precision or fresh-policy gains.
