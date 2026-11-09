# Zipcar Canada duration semantics — 2026-11-09

This note records the source-semantic issue exposed by the frozen V2 prospective policy-program pilot. It does **not** alter, rescore, or repair that historical run.

## Current Canada contract

Source checked: Zipcar Canada Membership Contract, effective July 31, 2026:

- https://www.zipcar.com/en-ca/membership-contract

Schedule 1, section 3 distinguishes reservation mechanics from vehicle use. It states a minimum reservable period (normally one hour, with thirty minutes in some circumstances), permits extensions when conditions are met, and separately says that vehicle **use** longer than fourteen consecutive days may be authorized by Zipcar. Consecutive reservations in the same vehicle are treated as a single reservation with continuous usage.

Therefore the fourteen-day sentence is not an unconditional source bound of `reserved_interval_duration <= 14 days`. It is an actual-use rule with an authorization path for longer use. It cannot by itself justify a categorical negative for a request or reservation above fourteen days.

## Generic booking help

A separate Zipcar Help Center article, last updated January 19, 2022, says a Zipcar can be booked for as long as fourteen days at a time:

- https://support.zipcar.com/hc/en-us/articles/220676227-Is-there-a-maximum-or-minimum-booking-length

That wording is closer to a booking/reservation ceiling, but it is a separate generic support page rather than the frozen Canadian full-rules source bundle. It must not be imported retroactively to repair or rescore the pilot. Before a new Canadian upper-duration reference is frozen, source authority, jurisdiction, and the apparent difference between this help wording and the current Canada contract must be explicitly reviewed. If unresolved, the target stays blocked.

## Implementation consequence

The typed successor represents duration meaning independently of its unit:

- `requested_duration` — the duration demanded by the input/request.
- `reserved_interval_duration` — the interval actually reserved/booked.
- `actual_use_duration` — how long the vehicle/service is used.

An independent source review classifies each primitive necessity into one of these roles. Code then applies the frozen request/reservation relationship. Cross-role transfer involving `actual_use_duration` is blocked. Under `minimum_coverage`, an upper reservation bound can constrain the request because the chosen reservation must cover the request, but a reservation-slot lower bound does not become a lower bound on demanded duration.

This is intentionally additive: old V1/V2 serialized paths, old references, and old scores remain unchanged.
