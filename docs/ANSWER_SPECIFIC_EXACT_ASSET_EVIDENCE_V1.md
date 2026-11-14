# Exact primary-asset evidence resolution V1

`bench.answer_specific_asset_evidence` automates one bounded evidence-acquisition step for AIC records. It consumes a frozen artwork record, replays the existing typed document parser, and derives the image request only from that record's `image_id`. There is no caller-supplied asset selector and no search over associated images.

The resolver performs at most one HTTPS GET. Redirects are refused, the exact URL is checked, the response is byte-bounded, and the result freezes the fetch timestamp, URL, SHA-256, literal response bytes, typed observations, and the artwork/image join. A missing or malformed primary image, a failed work record, a failed fetch, or an asset record that does not satisfy the exact ID/join/credit contract stays `unresolved`.

The result is evidence, not a policy decision. It deliberately contains no eligibility, permission, licensing, designation, or all-rights-clearance verdict. `source_authenticity_verified` and `semantic_truth_verified` remain false. Downstream policy mapping and unchanged independent binary review remain separate stages.

Before fetching, the CLI reserves its output directory and writes `registration.json`, `artwork.raw`, and `fetch-intent.json`. An existing directory or failed intent write prevents another request. It then writes `resolution.json` and, after a captured response, `asset.raw`. An interrupted capture keeps the directory reserved rather than retrying silently.

`verify` replays the frozen work and asset bytes without a new network request and checks the CLI registration against the captured registration. Unresolved and zero-fetch records retain the same no-authority constraints as successful captures; extra fields and inconsistent asset fields fail replay. A fetch-failure record preserves the reported failure metadata; it cannot independently prove a past network failure. Oversize bodies are not retained. Request bounds must be positive integers, and the transport accepts only the exact UUID endpoint, without query strings or redirects.
