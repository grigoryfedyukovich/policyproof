#!/usr/bin/env python3
"""Select preserved PolicyProof pipelines using verified isolated source runtimes.

The original entry points and their defaults remain unchanged. This dispatcher
does not rewrite checkpoint fingerprints, invoke a model, or score model replies.
Native controller arguments follow ``--`` and are passed through unchanged.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_MANIFEST = "policyproof-runtime.json"
REGISTRY_FORMAT = "policyproof-profile-registry-v1"
INVENTORY_FORMAT = "policyproof-source-inventory-v1"
RUNTIME_FORMAT = "policyproof-runtime-v1"
RETIRED_BASE_ARCHIVE = "profiles/base-stage2/retired-artifacts.zip"
RETIRED_BASE_METADATA_ARCHIVE = "profiles/base-stage2/retired-metadata.zip"
RETIRED_BASE_METADATA = frozenset({"CHANGELOG.md", "README.md", "pyproject.toml"})
RETIRED_BASE_TOOLING_ARCHIVE = "profiles/base-stage2/retired-tooling.zip"
RETIRED_BASE_TOOLING = frozenset({"tools/arcbench_split/split_cli.py"})
RETIRED_BASE_RELEASE_ARCHIVE = "profiles/base-stage2/retired-release-sources.zip"
RETIRED_BASE_RELEASE = frozenset(
    {
        "CONTRIBUTING.md",
        "backend/app/__init__.py",
        "backend/app/cli.py",
        "backend/app/dsl/canonicalize.py",
        "backend/app/translation/sat_diagnostics.py",
        "docs/rule_encoding_semantics.md",
        "evals/corpus/v0.1/README.md",
        "tests/test_arc_cli_phases.py",
        "tests/test_checkpoint_0101_logic.py",
        "tests/test_sat_diagnostics.py",
        "tools/arcbench_split/verify_contract.py",
    }
)


def _read_retired_archive(
    root: Path,
    entries: list[dict],
    archive_relative: str,
    allowed_sources: set[str] | frozenset[str],
    *,
    require_all: bool = False,
) -> dict[str, bytes]:
    """Read byte-pinned historical payloads without trusting mutable live files."""
    archive = _under(root, archive_relative)
    if not archive.exists():
        return {}
    allowed = {entry["source"]: entry for entry in entries if entry["source"] in allowed_sources}
    result: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(archive) as saved:
            for member in saved.infolist():
                name = _relative(member.filename)
                if name in result or name not in allowed:
                    raise ProfileError(f"Unexpected or duplicate retired artifact: {name}")
                mode = (member.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise ProfileError(f"Symlink in retired artifacts: {name}")
                if member.is_dir() or mode not in {0, stat.S_IFREG} or member.flag_bits & 1:
                    raise ProfileError(f"Non-regular retired artifact: {name}")
                entry = allowed[name]
                if member.file_size != entry["size"]:
                    raise ProfileError(f"Retired artifact size changed: {name}")
                data = saved.read(member)
                if len(data) != entry["size"] or _digest(data) != entry["sha256"]:
                    raise ProfileError(f"Retired artifact bytes changed: {name}")
                result[name] = data
    except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError) as exc:
        raise ProfileError(f"Cannot read retired artifacts: {archive}") from exc
    if require_all and set(result) != set(allowed):
        missing = sorted(set(allowed) - set(result))
        raise ProfileError(f"{archive_relative} is missing registered members: {missing}")
    return result


def _retired_base_sources(root: Path, entries: list[dict]) -> dict[str, bytes]:
    """Read immutable historical payloads against the unchanged base inventory."""
    documentary_sources = {
        entry["source"]
        for entry in entries
        if entry["source"].startswith("docs/")
        or entry["source"] == "tools/arcbench_split/README.md"
    }
    archives = (
        (RETIRED_BASE_ARCHIVE, documentary_sources, False),
        (RETIRED_BASE_METADATA_ARCHIVE, RETIRED_BASE_METADATA, True),
        (RETIRED_BASE_TOOLING_ARCHIVE, RETIRED_BASE_TOOLING, True),
        (RETIRED_BASE_RELEASE_ARCHIVE, RETIRED_BASE_RELEASE, True),
    )
    result: dict[str, bytes] = {}
    for archive, allowed, require_all in archives:
        contents = _read_retired_archive(root, entries, archive, allowed, require_all=require_all)
        if overlap := result.keys() & contents.keys():
            raise ProfileError(f"Duplicate retired source payloads: {sorted(overlap)}")
        result.update(contents)
    return result


class ProfileError(ValueError):
    """A profile, registered source, or materialized runtime failed validation."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _relative(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ProfileError(f"Unsafe registered relative path: {value!r}")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or not path.parts
        or str(path) != value
        or any(part in {"", ".", ".."} for part in path.parts)
        or any(ord(c) < 32 for c in value)
    ):
        raise ProfileError(f"Unsafe registered relative path: {value!r}")
    return value


def _no_symlinks(path: Path) -> None:
    # Check existing ancestors as well as the final leaf, including dangling links.
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ProfileError(f"Symlink paths are not accepted: {item}")


def _under(root: Path, relative: Any) -> Path:
    path = root / _relative(relative)
    _no_symlinks(path)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ProfileError(f"Registered path escapes source root: {relative!r}")
    return path


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"Cannot read valid JSON from {path}: {exc}") from exc


def _hash_string(value: Any, what: str) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise ProfileError(f"Invalid SHA-256 for {what}")
    return value


def _registry(repo_root: Path) -> dict:
    value = _json(_under(repo_root, "profiles/registry.json"))
    if (
        not isinstance(value, dict)
        or value.get("format") != REGISTRY_FORMAT
        or not isinstance(value.get("source_manifests"), dict)
        or not isinstance(value.get("profiles"), dict)
        or value.get("base_manifest") not in value["source_manifests"]
    ):
        raise ProfileError("Invalid profile registry")
    return value


def list_profiles(*, repo_root: Path = ROOT) -> list[dict]:
    """List registered profiles without loading or changing a checkpoint."""
    registry = _registry(Path(repo_root).absolute())
    return [{"profile_id": name, **value} for name, value in registry["profiles"].items()]


def _check_extra_python(
    root: Path,
    expected: set[str],
    directories: tuple[str, ...],
    *,
    include_root: bool = False,
) -> None:
    if include_root:
        for path in root.iterdir():
            if path.suffix not in {".py", ".pyc", ".so", ".pyd"}:
                continue
            if path.is_symlink() or path.relative_to(root).as_posix() not in expected:
                raise ProfileError(f"Unregistered Python source at runtime root: {path.name}")
    for directory in directories:
        base = root / directory
        if not base.exists():
            continue
        _no_symlinks(base)
        for path in base.rglob("*"):
            if path.is_symlink():
                raise ProfileError(f"Symlink in registered Python tree: {path}")
            executable_source = path.suffix in {".py", ".so", ".pyd"} or (
                path.suffix == ".pyc" and "__pycache__" not in path.relative_to(root).parts
            )
            if path.is_file() and executable_source:
                relative = path.relative_to(root).as_posix()
                if relative not in expected:
                    raise ProfileError(f"Unregistered Python source changes runtime semantics: {relative}")


def _expected(profile_id: str, repo_root: Path) -> tuple[dict, dict[str, bytes]]:
    repo_root = Path(repo_root).absolute()
    _no_symlinks(repo_root)
    registry = _registry(repo_root)
    if profile_id not in registry["profiles"]:
        raise ProfileError(f"Unknown profile: {profile_id}")
    definition = registry["profiles"][profile_id]
    if not isinstance(definition, dict) or not isinstance(definition.get("overlays"), list):
        raise ProfileError("Invalid profile definition")
    commands = definition.get("commands")
    if (
        not isinstance(commands, dict)
        or not commands
        or definition.get("default_command") not in commands
    ):
        raise ProfileError("Profile commands/default are invalid")
    manifest_names = [registry["base_manifest"], *definition["overlays"]]
    if len(manifest_names) != len(set(manifest_names)):
        raise ProfileError("Duplicate source manifests in profile")
    effective: dict[str, dict] = {}
    contents: dict[str, bytes] = {}
    source_manifests = []
    for index, name in enumerate(manifest_names):
        try:
            descriptor = registry["source_manifests"][name]
        except (KeyError, TypeError) as exc:
            raise ProfileError(f"Unknown source manifest: {name!r}") from exc
        path = _under(repo_root, descriptor["path"])
        raw = path.read_bytes()
        expected_hash = _hash_string(descriptor["sha256"], name)
        if _digest(raw) != expected_hash:
            raise ProfileError(f"Source manifest hash changed: {name}")
        try:
            manifest = json.loads(raw)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ProfileError(f"Invalid source inventory JSON: {name}") from exc
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != INVENTORY_FORMAT
            or not isinstance(manifest.get("files"), list)
            or not manifest["files"]
            or manifest.get("archive_sha256") != descriptor.get("archive_sha256")
        ):
            raise ProfileError(f"Invalid source inventory: {name}")
        _hash_string(manifest["archive_sha256"], f"{name} archive")
        retired = _retired_base_sources(repo_root, manifest["files"]) if index == 0 else {}
        seen = set()
        for entry in manifest["files"]:
            if not isinstance(entry, dict) or set(entry) != {"path", "source", "sha256", "size"}:
                raise ProfileError(f"Invalid source inventory entry: {name}")
            destination = _relative(entry["path"])
            if destination == RUNTIME_MANIFEST or destination in seen:
                raise ProfileError(f"Duplicate or reserved inventory path: {destination}")
            seen.add(destination)
            source = _under(repo_root, entry["source"])
            if not source.is_file() and entry["source"] not in retired:
                raise ProfileError(f"Registered source file is missing: {entry['source']}")
            expected_size = entry["size"]
            if isinstance(expected_size, bool) or not isinstance(expected_size, int) or expected_size < 0:
                raise ProfileError(f"Invalid source size: {destination}")
            expected_sha = _hash_string(entry["sha256"], destination)
            data = retired[entry["source"]] if entry["source"] in retired else source.read_bytes()
            if len(data) != expected_size or _digest(data) != expected_sha:
                raise ProfileError(f"Registered source bytes changed: {entry['source']}")
            effective[destination] = {"path": destination, "sha256": expected_sha, "size": expected_size}
            contents[destination] = data
        source_manifests.append({"name": name, **descriptor})
    for command, script in commands.items():
        if not isinstance(command, str) or not command or _relative(script) not in effective:
            raise ProfileError(f"Unregistered controller for command {command!r}")
    files = [effective[name] for name in sorted(effective)]
    manifest = {
        "format": RUNTIME_FORMAT,
        "profile_id": profile_id,
        "profile_definition_sha256": _digest(_canonical(definition)),
        "source_manifests": source_manifests,
        "files": files,
    }
    manifest["inventory_sha256"] = _digest(_canonical(manifest))
    return {**manifest, "profile": definition}, contents


def profile_info(profile_id: str, *, repo_root: Path = ROOT) -> dict:
    """Validate registered source bytes and return the profile and effective inventory."""
    info, _ = _expected(profile_id, repo_root)
    return info


def _metadata(info: dict) -> dict:
    return {key: value for key, value in info.items() if key != "profile"}


def materialize(profile_id: str, runtime: Path, *, repo_root: Path = ROOT) -> dict:
    """Create a new isolated runtime; never overwrite an existing directory."""
    info, contents = _expected(profile_id, repo_root)
    runtime = Path(runtime).absolute()
    _no_symlinks(runtime)
    if runtime.exists():
        raise ProfileError(f"Runtime destination already exists: {runtime}")
    if runtime.resolve().is_relative_to((Path(repo_root) / "backend/app").resolve()):
        raise ProfileError("Runtime must be outside the source backend/app fingerprint tree")
    # All sources are validated and captured before creating any destination files.
    runtime.parent.mkdir(parents=True, exist_ok=True)
    runtime.mkdir()
    for relative, data in contents.items():
        path = _under(runtime, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
    with (runtime / RUNTIME_MANIFEST).open("x", encoding="utf-8") as stream:
        json.dump(_metadata(info), stream, indent=2, sort_keys=True)
        stream.write("\n")
    return {
        "profile_id": profile_id,
        "runtime": str(runtime),
        "files": len(contents),
        "inventory_sha256": info["inventory_sha256"],
        "lineage": info["profile"]["lineage"],
        "commands": info["profile"]["commands"],
        "default_command": info["profile"]["default_command"],
    }


def verify_runtime(profile_id: str, runtime: Path, *, repo_root: Path = ROOT) -> dict:
    """Validate against source manifests, not merely a runtime's own metadata."""
    info, _ = _expected(profile_id, repo_root)
    runtime = Path(runtime).absolute()
    _no_symlinks(runtime)
    if not runtime.is_dir():
        raise ProfileError(f"Runtime directory is missing: {runtime}")
    actual = _json(_under(runtime, RUNTIME_MANIFEST))
    if actual != _metadata(info):
        raise ProfileError("Runtime profile or registered source inventory differs")
    for entry in info["files"]:
        path = _under(runtime, entry["path"])
        if not path.is_file():
            raise ProfileError(f"Registered runtime file is missing: {entry['path']}")
        data = path.read_bytes()
        if len(data) != entry["size"] or _digest(data) != entry["sha256"]:
            raise ProfileError(f"Registered runtime bytes changed: {entry['path']}")
    expected = {entry["path"] for entry in info["files"]}
    _check_extra_python(runtime, expected, ("backend", "bench"), include_root=True)
    return {
        "verified": True,
        "profile_id": profile_id,
        "runtime": str(runtime),
        "files": len(info["files"]),
        "inventory_sha256": info["inventory_sha256"],
        "lineage": info["profile"]["lineage"],
        "commands": info["profile"]["commands"],
        "default_command": info["profile"]["default_command"],
    }


def run_profile(
    profile_id: str,
    runtime: Path,
    native_args: list[str],
    *,
    command: str | None = None,
    receipt: Path | None = None,
    repo_root: Path = ROOT,
) -> int:
    """Run an unmodified native entry point, inheriting its streams and environment."""
    verified = verify_runtime(profile_id, runtime, repo_root=repo_root)
    selected = command or verified["default_command"]
    if selected not in verified["commands"]:
        raise ProfileError(f"Unknown command {selected!r} for profile {profile_id}")
    runtime = Path(verified["runtime"])
    # -B alone still reads existing bytecode. A fresh empty prefix also prevents
    # a stale or altered __pycache__ entry from substituting unverified code.
    with tempfile.TemporaryDirectory(prefix="policyproof-bytecode-") as bytecode_cache:
        argv = [
            sys.executable,
            "-B",
            "-X",
            f"pycache_prefix={bytecode_cache}",
            str(runtime / verified["commands"][selected]),
            *native_args,
        ]
        value = {
            "format": "policyproof-profile-execution-v1",
            **verified,
            "command": selected,
            "argv": argv,
            "cwd": str(runtime),
            "started_utc": datetime.now(UTC).isoformat(),
        }
        stream = None
        if receipt is not None:
            receipt = Path(receipt).absolute()
            _no_symlinks(receipt)
            if receipt.resolve().is_relative_to(runtime.resolve()) or receipt.resolve().is_relative_to(
                Path(repo_root).resolve()
            ):
                raise ProfileError("Execution receipt must be outside the source checkout and runtime")
            receipt.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive creation prevents overwriting a previous execution receipt.
            stream = receipt.open("x", encoding="utf-8")
        try:
            completed = subprocess.run(argv, cwd=runtime, check=False)
            value["returncode"] = completed.returncode
            return completed.returncode
        except BaseException as exc:
            value["interruption"] = type(exc).__name__
            raise
        finally:
            if stream is not None:
                value["finished_utc"] = datetime.now(UTC).isoformat()
                with stream:
                    json.dump(value, stream, indent=2, sort_keys=True)
                    stream.write("\n")


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    native_args = []
    if "--" in arguments:
        separator = arguments.index("--")
        arguments, native_args = arguments[:separator], arguments[separator + 1 :]
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="List available profiles and their provenance")
    show = actions.add_parser("show", help="Validate and describe one registered profile")
    show.add_argument("profile")
    show.add_argument("--files", action="store_true", help="Include the complete source inventory")
    for name in ("materialize", "verify", "run"):
        child = actions.add_parser(name)
        child.add_argument("profile")
        child.add_argument("--runtime", type=Path, required=True)
        if name == "run":
            child.add_argument("--command", help="Registered controller or scorer name")
            child.add_argument("--receipt", type=Path, help="New optional execution-receipt path")
    args = parser.parse_args(arguments)
    if native_args and args.action != "run":
        parser.error("Native arguments after -- are only accepted for run")
    try:
        if args.action == "list":
            result = list_profiles()
        elif args.action == "show":
            result = profile_info(args.profile)
            if not args.files:
                result["file_count"] = len(result.pop("files"))
        elif args.action == "materialize":
            result = materialize(args.profile, args.runtime)
        elif args.action == "verify":
            result = verify_runtime(args.profile, args.runtime)
        else:
            returncode = run_profile(
                args.profile,
                args.runtime,
                native_args,
                command=args.command,
                receipt=args.receipt,
            )
            return returncode if returncode >= 0 else 128 - returncode
    except (ProfileError, OSError, KeyError, TypeError) as exc:
        print(f"policyproof-profiles: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
