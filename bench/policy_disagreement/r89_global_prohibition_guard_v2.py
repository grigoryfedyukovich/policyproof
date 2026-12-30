"""Check explicit conditional suspension denials in the final Cedar decision."""

from __future__ import annotations

import re

from . import r89_global_prohibition_guard as prior

PROTOCOL = "policyproof-r89-global-prohibition-guard-v2"
CONDITIONAL_DOCUMENT_DENIAL = re.compile(
    r"If (?:a|the) suspended requester accesses (?:a|an|the) "
    r"(?P<document>restricted|unrestricted) document, "
    r"deny the request regardless of any grant",
    re.IGNORECASE,
)


def conditional_prohibition(text):
    match = CONDITIONAL_DOCUMENT_DENIAL.fullmatch(text.strip().removesuffix("."))
    if match is None:
        return None
    return {"suspended": True, "restricted": match["document"].lower() == "restricted"}


def admit(raw, packet):
    return prior.admit(
        raw, packet, recognize_prohibition=conditional_prohibition, protocol=PROTOCOL
    )


if __name__ == "__main__":
    prior.main(admit)
