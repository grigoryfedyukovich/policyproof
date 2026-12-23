"""Verify PolicyProof release artifacts and build the small synthetic replay bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sysconfig
import tempfile
import tomllib
import zipfile
from importlib.metadata import distribution, version
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_FILES = (
    "CITATION.cff",
    "LICENSE",
    "examples/README.md",
    "examples/park_policy.json",
    "examples/replay.py",
    "examples/valid_claim.json",
)
DEMO_LINES = (
    "valid: VALID",
    "invalid: INVALID",
    "satisfiable: SATISFIABLE_BUT_NOT_ENTAILED",
    "impossible: IMPOSSIBLE_PREMISES",
)


def package_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def profile_inventory() -> dict:
    from bench import policyproof_profiles as v1
    from bench import policyproof_profiles_v2 as v2

    inventories = {}
    for name, registry in (("v1", v1), ("v2", v2)):
        rows = {}
        for record in registry.list_profiles(repo_root=ROOT):
            profile_id = record["profile_id"]
            info = registry.profile_info(profile_id, repo_root=ROOT)
            if name == "v2":
                with tempfile.TemporaryDirectory(prefix="policyproof-replay-") as temporary:
                    runtime = Path(temporary).resolve() / "runtime"
                    made = registry.materialize(profile_id, runtime, repo_root=ROOT)
                    checked = registry.verify_runtime(profile_id, runtime, repo_root=ROOT)
                    if not checked["verified"] or any(
                        row["inventory_sha256"] != info["inventory_sha256"]
                        for row in (made, checked)
                    ):
                        raise ValueError(f"Runtime identity changed for {profile_id}")
            rows[profile_id] = {
                "profile_definition_sha256": info["profile_definition_sha256"],
                "inventory_sha256": info["inventory_sha256"],
                "files": len(info["files"]),
            }
        inventories[name] = rows
    return inventories


def write_bundle(destination: Path) -> None:
    contents = {name: (ROOT / name).read_bytes() for name in BUNDLE_FILES}
    manifest = {
        "format": "policyproof-synthetic-replay-v1",
        "policyproof_version": package_version(),
        "expected_finding": "VALID",
        "solver": {"name": "z3", "timeout_ms": 3000},
        "input": {"policy": "examples/park_policy.json", "claim": "examples/valid_claim.json"},
        "files": {
            name: {"bytes": len(raw), "sha256": digest(raw)} for name, raw in contents.items()
        },
    }
    contents["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_STORED) as bundle:
        for name, raw in sorted(contents.items()):
            member = zipfile.ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            bundle.writestr(member, raw)
    print(f"{destination} SHA-256 {digest(destination.read_bytes())}")


def check_wheel(wheel: Path) -> None:
    import app
    from app.examples import demo_claims, park_policy
    from app.verifier.batch import verify_many

    expected = package_version()
    metadata = distribution("policyproof").metadata
    if app.__version__ != expected or metadata["Version"] != expected:
        raise ValueError("Source, runtime, and wheel package versions differ")
    if metadata["License-Expression"] != "MIT":
        raise ValueError("Expected the MIT license expression in the installed wheel")
    if Path(app.__file__).resolve().is_relative_to(ROOT):
        raise ValueError("Wheel check loaded the source checkout")

    claims = list(demo_claims().values())
    batch_results = verify_many(park_policy(), claims)
    if (
        tuple(f"{result.claim_id}: {result.finding.value}" for result in batch_results)
        != DEMO_LINES
    ):
        raise ValueError("Installed batch verifier outcomes differ")
    if not all(result.independently_validated for result in batch_results):
        raise ValueError("Installed batch verifier did not validate the demo evidence")

    metadata_root = f"policyproof-{expected}.dist-info"
    with zipfile.ZipFile(wheel) as archive:
        paths = [PurePosixPath(name) for name in archive.namelist()]
        if not paths or any(path.parts[0] not in ("app", metadata_root) for path in paths):
            raise ValueError("Unexpected wheel payload outside the verifier and package metadata")
        for notice in ("LICENSE", "NOTICE.md"):
            if f"{metadata_root}/licenses/{notice}" not in archive.namelist():
                raise ValueError(f"Missing wheel notice: {notice}")

    cli = Path(sysconfig.get_path("scripts")) / "policyproof"
    with tempfile.TemporaryDirectory(prefix="policyproof-wheel-") as directory:
        work = Path(directory)

        def run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
            return subprocess.run(
                [cli, *args], cwd=work, capture_output=True, text=True, check=check
            )

        run("--help")
        if tuple(run("demo").stdout.splitlines()) != DEMO_LINES:
            raise ValueError("Wheel demo outcomes differ")
        policy = str(ROOT / "examples/park_policy.json")
        claim = str(ROOT / "examples/valid_claim.json")
        verified = json.loads(run("verify-json", policy, claim).stdout)
        if verified["finding"] != "VALID" or not verified["result"]["independently_validated"]:
            raise ValueError("Installed verifier did not validate the example claim")
        malformed = work / "bad-claim.json"
        malformed.write_text("{", encoding="utf-8")
        rejected = run("verify-json", policy, str(malformed), check=False)
        if rejected.returncode != 2 or not rejected.stderr.startswith(
            "Invalid verification input:"
        ):
            raise ValueError("Installed verifier did not report the malformed claim clearly")
    print(f"PolicyProof {expected}, Z3 {version('z3-solver')}")
    print("\n".join(DEMO_LINES))
    print("Verified batch API, single-claim JSON, and malformed inputs outside the checkout.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    profiles = commands.add_parser("profiles", help="Validate both registries and materialize v2")
    profiles.add_argument("--output", type=Path)
    bundle = commands.add_parser("bundle", help="Write the allowlisted synthetic example ZIP")
    bundle.add_argument("destination", type=Path)
    wheel = commands.add_parser("wheel", help="Smoke-test the installed package in isolation")
    wheel.add_argument("file", type=Path)
    args = parser.parse_args()
    if args.command == "profiles":
        rows = profile_inventory()
        if args.output:
            args.output.write_text(
                json.dumps(rows, sort_keys=True, indent=2) + "\n", encoding="utf-8"
            )
        for name, profiles in rows.items():
            print(
                f"{name}: {len(profiles)} profiles, {sum(row['files'] for row in profiles.values())} file entries"
            )
    elif args.command == "bundle":
        write_bundle(args.destination)
    else:
        check_wheel(args.file)


if __name__ == "__main__":
    main()
