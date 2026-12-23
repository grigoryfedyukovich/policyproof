"""Verify the small synthetic replay bundle using an installed PolicyProof wheel."""

import hashlib
import json
from importlib.metadata import version
from pathlib import Path

from app.dsl.ast import Claim, PolicyModule
from app.verifier.verification import verify_claim


def main():
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "manifest.json").read_bytes())
    if manifest["format"] != "policyproof-synthetic-replay-v1":
        raise ValueError("Unknown synthetic replay manifest format")
    if manifest["policyproof_version"] != version("policyproof"):
        raise ValueError("Install the PolicyProof version recorded in the manifest")

    data = {}
    for name, entry in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or path != root / name:
            raise ValueError(f"Invalid replay member: {name}")
        raw = path.read_bytes()
        if len(raw) != entry["bytes"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"Changed replay member: {name}")
        data[name] = raw

    inputs = manifest["input"]
    policy = PolicyModule.model_validate_json(data[inputs["policy"]])
    claim = Claim.model_validate_json(data[inputs["claim"]])
    result = verify_claim(policy, claim, timeout_ms=manifest["solver"]["timeout_ms"])
    if result.finding.value != manifest["expected_finding"] or not result.independently_validated:
        raise ValueError(f"Unexpected replay finding: {result.finding.value}")
    print(f"{claim.claim_id}: {result.finding.value}")


if __name__ == "__main__":
    main()
