# Exact primary-asset evidence resolution V1

`bench.answer_specific_asset_evidence` automates one bounded evidence-acquisition step for AIC records. It consumes a frozen artwork record, replays the existing typed document parser, and derives the image request only from that record's `image_id`. There is no caller-supplied asset selector and no search over associated images.

The resolver performs at most one HTTPS GET. Redirects are refused, the exact URL is checked, the response is byte-bounded, and the result freezes the fetch timestamp, URL, SHA-256, literal response bytes, typed observations, and the artwork/image join. A missing or malformed primary image, a failed work record, a failed fetch, or an asset record that does not satisfy the exact ID/join/credit contract stays `unresolved`.

The result is evidence, not a policy decision. It deliberately contains no eligibility, permission, licensing, designation, or all-rights-clearance verdict. `source_authenticity_verified` and `semantic_truth_verified` remain false. Downstream policy mapping and unchanged independent binary review remain separate stages.

The CLI writes new files only: `artwork.raw`, `resolution.json`, and, after a captured response, `asset.raw`. `verify` replays the frozen work and asset bytes without a new network request.
