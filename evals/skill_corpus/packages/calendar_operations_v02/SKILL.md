---
name: calendar_operations_v02
description: Calendar operations Variant 2 skill for inspect availability and create calendar events safely.
---

# Calendar operations Variant 2

Use this skill to inspect availability and create calendar events safely.

## Required rules

1. After creating calendar event, compute its checksum.
2. Every created calendar event must carry a SHA-256 property.
3. Validate each created calendar event before completion.
4. Provide a user-visible download link for every created calendar event.
5. A passing lint run must precede artifact creation.

## Evidence

Record the relevant events and preserve hashes for generated artifacts.
