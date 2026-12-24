# Compare two Cedar policy revisions

The PolicyProof wheel includes an offline verifier for the 64 complete requests in the C2 document-sharing schema. Supply the two Cedar policy files and a reviewed Boolean allow formula for each. The verifier classifies the revision as equivalent, a tightening, a relaxation, or a mix of additions and withdrawals.

## Run the example

Install the PolicyProof wheel and obtain the [Cedar CLI 4.16.0 release](https://github.com/cedar-policy/cedar/releases/tag/cedar-policy-cli-v4.16.0). Verify the release archive against its published checksum. Set `cedar_cli` to the executable path. From the source checkout or with a copy of the example files, run the installed module.

```console
python -m app.verifier.cedar --cedar "$cedar_cli" \
  --before-policy examples/cedar_revision/before.cedar \
  --before-formula examples/cedar_revision/before.json \
  --after-policy examples/cedar_revision/after.cedar \
  --after-formula examples/cedar_revision/after.json
```

The example is a tightening. It withdraws requests `011010`, `101000`, `111000`, and `111010`, with an empty additions list. The JSON receipt includes both full allowlists, both directional change sets, the replayed before/after decisions for each witness, the tool versions, and input digests. Formula digests use the parsed AST serialized with default fields omitted and keys sorted. Standard output receives a receipt only after verification succeeds. Exit code 2 identifies input problems such as unreadable files or invalid formula JSON. Exit code 1 identifies verification failures such as a Cedar diagnostic, a mismatch, or an unresolved solver query.

## Request domain

| Bit | Value when set |
| --- | --- |
| `member` | Requester is a member |
| `owner` | The document owner is the requester |
| `restricted` | The document is restricted |
| `suspended` | Requester is suspended |
| `edit` | The action is edit, with read encoded as 0 |
| `approved` | The request has temporary approval |

The fixture uses `User::"alice"` as requester, `User::"bob"` as the other possible owner, and `Document::"doc"` as the document. The Cedar schema defines Boolean `member` and `suspended` on users, user-valued `owner` and Boolean `restricted` on documents, and Boolean `approved` in context. Entity parents are empty. Each bit varies independently. Results apply only to these generated requests.

The allow formula uses PolicyProof's JSON expression format with `ref`, `bool`, `not`, `and`, and `or`. References use the six bit names. A true formula permits the request. Write the formula to include Cedar's permit conditions, overriding forbids, and default denial.

The verifier checks both policies with Cedar's strict schema validation. It exhausts both directional queries with Z3, compares the results with all 128 independent Cedar decisions, checks the reviewed formulas against those decisions, and sends every changed profile back to Cedar for replay under both versions.

Python callers can use `app.verifier.cedar.compare_cedar_revisions` with two `CedarRevision` inputs. Each input contains the Cedar file's bytes and a typed `app.dsl.ast.Expr`. The function returns a `CedarComparison` receipt.
