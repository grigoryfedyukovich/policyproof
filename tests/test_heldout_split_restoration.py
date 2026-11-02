"""Integrity boundaries for the restored partition helper."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bench.make_heldout_split import _bucket, build_manifest, main


def test_membership_is_stable_when_unrelated_rows_or_labels_change():
    rows = [{"id": f"opaque-{i}", "answers": [["yes"]]} for i in range(60)]
    initial = build_manifest(rows, 0.35, "preregistered", ["opaque-3"])
    relabeled = [{"id": row["id"], "answers": [["no"]]} for row in reversed(rows)]
    assert initial == build_manifest(relabeled, 0.35, "preregistered", ["opaque-3"])
    extended = build_manifest(
        relabeled + [{"id": "new-unrelated-id"}], 0.35, "preregistered", ["opaque-3"]
    )
    for partition in ("development", "heldout"):
        assert set(initial[partition]) == set(extended[partition]) - {"new-unrelated-id"}


@pytest.mark.parametrize("fraction", [float("nan"), float("inf"), -0.01, 1.01, True])
def test_invalid_fraction_is_rejected(fraction):
    with pytest.raises(ValueError, match="heldout_fraction"):
        build_manifest([{"id": "opaque"}], fraction, "frozen")


@pytest.mark.parametrize("rows", [[{}], [{"id": ""}], [{"id": 1}], ["opaque"]])
def test_invalid_ids_are_rejected(rows):
    with pytest.raises(ValueError, match="item ID"):
        build_manifest(rows, 0.5, "frozen")


def test_duplicate_ids_are_rejected_instead_of_losing_a_row():
    with pytest.raises(ValueError, match="duplicate item ID"):
        build_manifest([{"id": "opaque", "answer": "yes"}, {"id": "opaque"}], 0.5, "frozen")


def test_boundaries_and_exclusions_cover_exactly_the_input_cohort():
    rows = [{"id": item} for item in ("a", "b", "c")]
    excluded = ["b", "absent", "b"]
    all_dev = build_manifest(rows, 0, "frozen", excluded)
    all_eligible_heldout = build_manifest(rows, 1, "frozen", excluded)
    assert all_dev["development"] == ["a", "b", "c"]
    assert all_dev["heldout"] == []
    assert all_eligible_heldout["development"] == ["b"]
    assert all_eligible_heldout["heldout"] == ["a", "c"]
    assert all_eligible_heldout["excluded_from_heldout"] == ["b"]


def test_salt_and_id_are_framed_without_delimiter_ambiguity():
    assert _bucket("b:c", "a") != _bucket("c", "a:b")
    assert 0 <= _bucket("\N{SNOWMAN}", "frozen") < 1


def test_cli_refuses_to_overwrite_existing_output(tmp_path: Path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "arbitrary.json").write_text('[{"id":"opaque"}]', encoding="utf-8")
    output = tmp_path / "manifest.json"
    args = [
        "--base",
        str(corpus),
        "--split",
        "arbitrary",
        "--salt",
        "frozen",
        "--output",
        str(output),
    ]
    assert main(args) == 0
    first = output.read_bytes()
    assert json.loads(first)["salt_sha256"]
    with pytest.raises(SystemExit) as error:
        main(args + ["--heldout-fraction", "1"])
    assert error.value.code == 2
    assert output.read_bytes() == first


def test_invalid_input_cannot_publish_a_manifest(tmp_path: Path):
    (tmp_path / "dev.json").write_text('[{"id":"same"},{"id":"same"}]', encoding="utf-8")
    output = tmp_path / "manifest.json"
    with pytest.raises(SystemExit) as error:
        main(["--base", str(tmp_path), "--salt", "frozen", "--output", str(output)])
    assert error.value.code == 2
    assert not output.exists()
