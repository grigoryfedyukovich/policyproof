#!/usr/bin/env python3
"""Additive profile selection with pinned historical source recovery.

The original loader and registry remain unchanged. Historical base metadata and
overlay files can come from their exact pinned archives when live bytes differ.
All registered inventories and runtime identities are preserved. Native arguments
follow -- unchanged; no model is invoked here.
"""

from __future__ import annotations

import argparse
import io
import json
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bench import policyproof_profiles as historical  # noqa: E402

RUNTIME_MANIFEST = historical.RUNTIME_MANIFEST
REGISTRY_FORMAT = "policyproof-profile-registry-v2"
INVENTORY_FORMAT = historical.INVENTORY_FORMAT
RUNTIME_FORMAT = historical.RUNTIME_FORMAT
REGISTRY_PATH = "profiles/registry-v2.json"
PARENT_REGISTRY_PATH = "profiles/registry.json"
RECOVERED_METADATA = "CHANGELOG.md"
ProfileError = historical.ProfileError
_digest, _canonical = historical._digest, historical._canonical
_relative, _no_symlinks, _under = historical._relative, historical._no_symlinks, historical._under
_json, _hash_string = historical._json, historical._hash_string
_check_extra_python = historical._check_extra_python


def _descriptor(value, label):
    if not isinstance(value, dict) or set(value) != {"path", "sha256"}:
        raise ProfileError(f"Invalid {label} descriptor")
    _relative(value["path"])
    _hash_string(value["sha256"], label)
    return value


def _registry(repo_root: Path) -> dict:
    successor = _json(_under(repo_root, REGISTRY_PATH))
    if (
        not isinstance(successor, dict)
        or set(successor)
        != {"format", "parent_registry", "base_metadata_recovery", "source_manifests", "profiles"}
        or successor["format"] != REGISTRY_FORMAT
        or not isinstance(successor["source_manifests"], dict)
        or not isinstance(successor["profiles"], dict)
    ):
        raise ProfileError("Invalid successor profile registry")
    parent_descriptor = _descriptor(successor["parent_registry"], "parent registry")
    if parent_descriptor["path"] != PARENT_REGISTRY_PATH:
        raise ProfileError("Successor must name the unchanged historical parent registry")
    parent_raw = _under(repo_root, PARENT_REGISTRY_PATH).read_bytes()
    if _digest(parent_raw) != parent_descriptor["sha256"]:
        raise ProfileError("Historical parent registry hash changed")
    # Parse the bytes just pinned, rather than asking the historical loader to
    # read the path again and potentially load a different parent object.
    try:
        parent = json.loads(parent_raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ProfileError("Invalid historical parent registry JSON") from exc
    if (
        not isinstance(parent, dict)
        or parent.get("format") != historical.REGISTRY_FORMAT
        or not isinstance(parent.get("source_manifests"), dict)
        or not isinstance(parent.get("profiles"), dict)
        or parent.get("base_manifest") not in parent["source_manifests"]
    ):
        raise ProfileError("Invalid historical parent registry")
    recovery = _descriptor(successor["base_metadata_recovery"], "base metadata recovery")
    if set(successor["source_manifests"]) & set(parent["source_manifests"]):
        raise ProfileError("Successor source manifests cannot replace historical entries")
    if set(successor["profiles"]) & set(parent["profiles"]):
        raise ProfileError("Successor profiles cannot replace historical definitions")
    return {
        **parent,
        "source_manifests": {**parent["source_manifests"], **successor["source_manifests"]},
        "profiles": {**parent["profiles"], **successor["profiles"]},
        "base_metadata_recovery": recovery,
    }


def list_profiles(*, repo_root: Path = ROOT) -> list[dict]:
    registry = _registry(Path(repo_root).absolute())
    return [{"profile_id": name, **value} for name, value in registry["profiles"].items()]


def _base_metadata_sources(root: Path, entries: list[dict], descriptor: dict) -> dict[str, bytes]:
    # Keep the existing strict retired-document recovery untouched. Its old
    # archive already supplies the four superseded historical documentation files.
    result = historical._retired_base_sources(root, entries)
    selected = [entry for entry in entries if entry.get("source") == RECOVERED_METADATA]
    if len(selected) != 1 or selected[0].get("path") != RECOVERED_METADATA:
        raise ProfileError("Base inventory must identify exactly the historical CHANGELOG.md")
    entry = selected[0]
    size = entry.get("size")
    if type(size) is not int or size < 0:
        raise ProfileError("Invalid recovered metadata size")
    expected_sha = _hash_string(entry.get("sha256"), "recovered metadata")
    descriptor = _descriptor(descriptor, "base metadata recovery")
    archive = _under(root, descriptor["path"])
    raw = archive.read_bytes()
    if _digest(raw) != descriptor["sha256"]:
        raise ProfileError("Base metadata recovery archive hash changed")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as saved:
            members = saved.infolist()
            if len(members) != 1 or members[0].filename != RECOVERED_METADATA:
                raise ProfileError("Recovery archive must contain only CHANGELOG.md")
            member = members[0]
            mode = (member.external_attr >> 16) & 0o170000
            if member.is_dir() or mode not in {0, stat.S_IFREG} or member.flag_bits & 1:
                raise ProfileError("Recovery member must be a regular unencrypted file")
            if member.file_size != size:
                raise ProfileError("Recovered metadata size differs from historical inventory")
            data = saved.read(member)
            if len(data) != size or _digest(data) != expected_sha:
                raise ProfileError("Recovered metadata bytes differ from historical inventory")
            result[RECOVERED_METADATA] = data
    except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError) as exc:
        raise ProfileError(f"Cannot read metadata recovery archive: {archive}") from exc
    return result


def _overlay_sources(root: Path, manifest_path: Path, manifest: dict) -> dict[str, bytes]:
    """Recover only registered overlay bytes from the already pinned archive."""
    suffix = "-manifest.json"
    if not manifest_path.name.endswith(suffix):
        raise ProfileError("Overlay recovery requires a registered sibling archive")
    archive = _under(
        root,
        str(manifest_path.relative_to(root).with_name(manifest_path.name[: -len(suffix)] + ".zip")),
    )
    try:
        raw = archive.read_bytes()
        if _digest(raw) != manifest["archive_sha256"]:
            raise ProfileError("Overlay recovery archive hash changed")
        allowed = {}
        for entry in manifest["files"]:
            if not isinstance(entry, dict) or set(entry) != {"path", "source", "sha256", "size"}:
                raise ProfileError("Invalid overlay inventory entry")
            name = _relative(entry["path"])
            if name in allowed or type(entry["size"]) is not int or entry["size"] < 0:
                raise ProfileError("Duplicate overlay path or invalid source size")
            _hash_string(entry["sha256"], name)
            allowed[name] = entry
        recovered = {}
        with zipfile.ZipFile(io.BytesIO(raw)) as saved:
            for member in saved.infolist():
                name = _relative(member.filename)
                mode = (member.external_attr >> 16) & 0o170000
                if name in recovered or name not in allowed:
                    raise ProfileError("Unexpected or duplicate overlay archive member")
                if member.is_dir() or mode not in {0, stat.S_IFREG} or member.flag_bits & 1:
                    raise ProfileError("Overlay member must be a regular unencrypted file")
                entry = allowed[name]
                if member.file_size != entry["size"]:
                    raise ProfileError("Overlay archive member size changed")
                data = saved.read(member)
                if len(data) != entry["size"] or _digest(data) != entry["sha256"]:
                    raise ProfileError("Overlay archive member bytes changed")
                recovered[name] = data
        if set(recovered) != set(allowed):
            raise ProfileError("Overlay archive is missing registered members")
        return recovered
    except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError) as exc:
        raise ProfileError(f"Cannot read overlay recovery archive: {archive}") from exc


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
    base_source_paths: set[str] = set()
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
        retired = (
            _base_metadata_sources(repo_root, manifest["files"], registry["base_metadata_recovery"])
            if index == 0
            else {}
        )
        recovered_overlay = None
        seen = set()
        for entry in manifest["files"]:
            if not isinstance(entry, dict) or set(entry) != {"path", "source", "sha256", "size"}:
                raise ProfileError(f"Invalid source inventory entry: {name}")
            destination = _relative(entry["path"])
            if destination == RUNTIME_MANIFEST or destination in seen:
                raise ProfileError(f"Duplicate or reserved inventory path: {destination}")
            seen.add(destination)
            source = _under(repo_root, entry["source"])
            if index == 0 and not source.is_file() and entry["source"] not in retired:
                raise ProfileError(f"Registered source file is missing: {entry['source']}")
            expected_size = entry["size"]
            if (
                isinstance(expected_size, bool)
                or not isinstance(expected_size, int)
                or expected_size < 0
            ):
                raise ProfileError(f"Invalid source size: {destination}")
            expected_sha = _hash_string(entry["sha256"], destination)
            data = (
                retired[entry["source"]]
                if entry["source"] in retired
                else source.read_bytes()
                if source.is_file()
                else None
            )
            if index > 0 and (
                data is None or len(data) != expected_size or _digest(data) != expected_sha
            ):
                if recovered_overlay is None:
                    recovered_overlay = _overlay_sources(repo_root, path, manifest)
                data = recovered_overlay[destination]
            if len(data) != expected_size or _digest(data) != expected_sha:
                raise ProfileError(f"Registered source bytes changed: {entry['source']}")
            if index == 0:
                base_source_paths.add(entry["source"])
            effective[destination] = {
                "path": destination,
                "sha256": expected_sha,
                "size": expected_size,
            }
            contents[destination] = data
        source_manifests.append({"name": name, **descriptor})
    _check_extra_python(repo_root, base_source_paths, ("backend",))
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
            if receipt.resolve().is_relative_to(
                runtime.resolve()
            ) or receipt.resolve().is_relative_to(Path(repo_root).resolve()):
                raise ProfileError(
                    "Execution receipt must be outside the source checkout and runtime"
                )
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
