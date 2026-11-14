# Conditional exact-image label bridge (V3.5.6)

`bench.answer_specific_image_label_v356` is additive. It does not change legacy
document parsing, closed replies, eligibility facts, or independent review.

`observe_pair` binds the exact artwork ID, its primary image UUID, the image ID,
and the reverse `artwork_ids` join. It preserves typed values and character-span
quotes for the image credit, work copyright notice and public-domain flag.
Missing fields differ from explicit nulls. A null image credit does not erase a
successful identity join; malformed IDs, hashes, URLs and joins remain unresolved.

`compute_label` computes the known published function's conditional output:
image credit takes precedence, then work copyright notice, then the work
public-domain flag; otherwise the label is empty. It follows PHP string
truthiness (`"0"` and `""` are false; whitespace is true), without trimming,
coercing invalid types, or replacing unknown fields with false. A known earlier
branch does not require unknown fields from branches that cannot be reached.

The profile pins the complete `Artwork.php` and `Image.php` files from museum
commit `ee2c11a64f56f124be34e56402380be83af8f3de`. Optional `mapping_sources`
bytes must match both pinned hashes to mark source bytes verified; omitting
them leaves that verification false. No PHP code is executed. The external
files remain local evidence rather than copied repository fixtures.

The published `allImages` path applies this credit computation to the main
image, while `imageFront` can replace the displayed media with augmented
content. The module therefore always preserves unverified deployment and
displayed-asset correspondence. It emits neither a policy answer nor a rights
clearance verdict. An empty or non-CC0 computed label is not an automatic NO.

Before using a result as an observed website label, obtain a frozen page label
bound to the same primary UUID or independently qualify the mapping's deployment
and media correspondence. Keep any required third-party-clearance fact separate.
`verify_observations` and `verify_result` replay canonical bytes, including the
no-authority constraints; a rehashed assertion cannot bypass those constraints.

Published sources:
[Artwork model](https://github.com/art-institute-of-chicago/artic.edu/blob/ee2c11a64f56f124be34e56402380be83af8f3de/app/Models/Api/Artwork.php),
[Image model](https://github.com/art-institute-of-chicago/artic.edu/blob/ee2c11a64f56f124be34e56402380be83af8f3de/app/Models/Api/Image.php).
