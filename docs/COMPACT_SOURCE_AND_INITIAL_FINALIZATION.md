# Compact source authoring and initial finalization

`bench/compact_source_authoring.py` defines the prospective
`compact-source-authoring-v1` input format. Its strict materializer derives
predicate inventories from unchanged executable expressions and the authored
symbol bindings. Observation IDs use `obs_0000`, required uncertainty IDs use
`unc_0000`; an explicit supplementary review refers to a zero-based observation
index. Required uncertainties name authored primitive `symbol_ids`.

Expressions, source citations, variable meanings, necessary conditions, world
expectations, source issues and scope choices remain source-authoring work. The
materializer checks executable types and factual roles, then invokes the existing
strict V2 condition, V1 observation and scoped observation validators. It does not
fill missing semantics, accept extra historical metadata or retry a model. Original
strict protocols and historical replies retain their original interpretation.

`materialize_bytes` binds both the first response's actual bytes and normalized
typed value. Its receipt also binds the public input, target, source request,
strict drafts, scope reviews, generated metadata and implementation identity.
`verify_materialization_bytes` recomputes that complete result. The value-level
`materialize`/`verify_materialization` pair is intended for already captured typed
envelopes and explicitly labeled offline migrations. `from_strict_drafts` is an
offline development migration helper, never a historical response decoder.

```sh
.venv/bin/python -B bench/compact_source_authoring.py --schema
.venv/bin/python -B bench/compact_source_authoring.py \
  --public public.json --target target.json --parent skeleton.json \
  --source-request source-request.json --response first-response.json \
  --out materialization.json
```

Freeze source requests, actual response bytes, materialized semantic drafts,
independent references and scope decisions before candidate generation. A neutral
declaration skeleton can support pre-generation admission. Later seals may bind
those same frozen drafts to the actual initial candidate; changing a source
hypothesis after seeing a candidate is a new development evaluation. Hash binding
does not establish chronological independence on its own; the staged collector
must preserve that ordering.

`bench/initial_commitment_release.py` composes existing release boundaries without
a repair-model response. It replays the complete native initial bundle, verifies
target/parent/source/profile bindings and evaluates the rule, mandatory-observation,
uncertainty and supplementary-observation checks. A qualified mathematical
certificate is wrapped and replayed using the existing observation-profile
certificate verifier. An incomplete or altered initial bundle is rejected.

For a nondecisive initial, `clean_abstention` additionally requires passing source
gates, no unresolved native semantic review, explicit primitive uncertainty and a
two-point solver proof. The two consistent worlds agree on every primitive fact
outside the declared unknown set; fixing all primitive facts in either world must
force its respective target polarity. Free decision variables cannot supply that
proof. Failure or solver uncertainty stays conservative. This proof establishes
variation within the encoding, not completeness of the English interpretation.

`repair_required` preserves the frozen source agenda and native repair agenda.
`review_required` is used when neither a release nor a proved clean abstention nor
an actionable agenda is available. The finalizer never dispatches a model, changes
the candidate or drops unknown inputs. Callers dispatch at most a separately
authorized repair for an actionable defect, rather than requesting a no-op retain.
Missing required facts, contradictions and possible source overrides still block.

```sh
.venv/bin/python -B bench/initial_commitment_release.py \
  --public public.json --target target.json --source-contract source-contract.json \
  --profile profile.json --initial-job initial/ --out finalized.json
```

The output must be new and outside the historical initial directory. The
finalization receipt separately records the implementation, initial artifact
hashes, source/profile hashes, routing outcome and zero model calls. Original
experiment costs and scores must remain unchanged. Local migrations and replays
measure compatibility and possible avoided calls; fresh source-format reliability,
coverage and precision require a separately frozen live evaluation. Source
contracts and AI reference judgments remain fallible and snapshot-relative.
