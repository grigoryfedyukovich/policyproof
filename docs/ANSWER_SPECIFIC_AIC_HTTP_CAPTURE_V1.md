# First-attempt AIC HTTP source capture

`bench.answer_specific_aic_http.capture_get` reserves a new directory and writes
the exact GET intent before opening a connection. It accepts the AIC catalogue,
work-detail and exact-image endpoints with bounded supported query parameters.
It sends explicit `User-Agent` and `AIC-User-Agent` project identification.
Redirects, retries, alternate pages and alternate images are not automatic.

The receipt preserves status, final response URL, response headers including
duplicates, failure type, and the SHA-256 of captured bytes. HTTP errors retain
their literal bodies up to a separate error-byte cap. An oversized body is
explicitly a captured prefix; its hash does not claim to describe the complete
response. A transport failure without body bytes creates no fabricated empty
response or HTTP status. Receipts have no policy-publication authority.

`verify_capture` checks the stored intent, receipt and body offline. Integrity
is distinct from independent issuer authentication or policy truth. Existing
or interrupted output directories remain reserved and cannot silently refetch.
The collector can be supplied as the exact-asset resolver's fetcher while the
native observation and review contracts remain separate.

`capture_artwork_page` separately accepts a fixed HTTPS `www.artic.edu` artwork
page URL and its strict integer object ID. It binds both in the intent and uses
an HTML Accept header; the API entry point's host restrictions stay unchanged.
The page entry point records redirects without following them. It captures
bytes only, without inferring a displayed-image association or label.

The museum documents the listing `fields` parameter and `limit` up to 100 and
requests project identification via `AIC-User-Agent` in its
[API documentation](https://api.artic.edu/docs/#authentication). The collector
does not infer a contact email from local user identity.
