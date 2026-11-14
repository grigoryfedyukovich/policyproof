# Exact primary-gallery page observations

`bench.answer_specific_image_page_v356.observe_page_label` binds a frozen
museum artwork page to an already verified API work/primary-image pair. It
requires the exact canonical artwork URL, one closed `headerGallery`, one hero
image, and one caption in that same gallery. The hero's IIIF identifier and all
supported lazy-source URLs must identify the expected primary UUID. Conflicting
images, alternate picture sources, duplicate attributes, duplicate galleries,
missing captions and malformed gallery structure remain unresolved.

Only server-HTML gallery captions are observed. Unrelated page text, API data
licensing, social metadata, scripts, styles and template content cannot supply
the label. Entity decoding and normal HTML whitespace folding are explicit;
the canonical, image tag and complete caption retain exact character-span
quotes. An empty caption is a literal empty observation, never an automatic NO.

This is direct snapshot evidence, separate from V3.5.6's conditional computation
using published website code. It does not assert that the pinned code is deployed,
that a browser executed the page, or that all third-party permissions are cleared.
The output has no policy-publication authority; policy mapping and unchanged
independent binary review must follow before any answer is released.
