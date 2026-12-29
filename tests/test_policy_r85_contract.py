from copy import deepcopy

import pytest

from bench.policy_disagreement import r85_contract
from bench.policy_disagreement.study import digest, stable

SOURCE = "A member may read the document. Deny by default."


def submission(source=SOURCE):
    packet = r85_contract.packet(source, "writer-1")
    reply = deepcopy(packet["response_example"])
    reply["packet_sha256"] = digest(stable(packet))
    reply["program"]["citations"][0]["excerpt"] = "A member may read the document."
    return packet, reply


def test_generated_example_binds_to_compiler_and_uses_singular_citation_id():
    packet, reply = submission()
    schema = packet["response_schema"]["$defs"]["Citation"]
    assert set(schema["required"]) == {"clause_id", "excerpt"}
    assert r85_contract.admit(stable(reply), packet)["status"] == "accepted"


@pytest.mark.parametrize(
    ("edit", "error"),
    [
        (lambda r: r["program"].pop("citations"), "citations"),
        (lambda r: r.update(packet_sha256="f" * 64), "bind"),
        (lambda r: r.update(author="another-writer"), "bind"),
        (lambda r: r["program"]["citations"][0].update(clause_id="unknown"), "unknown clause"),
    ],
)
def test_future_contract_rejects_missing_or_misbound_evidence(edit, error):
    packet, reply = submission()
    edit(reply)
    with pytest.raises(ValueError, match=error):
        r85_contract.admit(stable(reply), packet)


def test_future_contract_rejects_ambiguous_excerpt_and_duplicate_json_key():
    packet, reply = submission(SOURCE + " A member may read the document.")
    with pytest.raises(ValueError, match="excerpt ambiguous"):
        r85_contract.admit(stable(reply), packet)
    duplicate = stable(reply).replace(
        b'"status": "translated"', b'"status": "translated", "status": "abstain"'
    )
    with pytest.raises(ValueError, match="duplicate"):
        r85_contract.admit(duplicate, packet)


@pytest.mark.parametrize(
    ("keys", "error"),
    [
        ({"clause_ids": []}, "exactly one"),
        ({"clause_ids": ["a", "b"]}, "exactly one"),
        ({"clause_ids": "a"}, "exactly one"),
        ({"clause_ids": ["a"], "clause_id": "b"}, "conflicting"),
    ],
)
def test_archive_repair_rejects_ambiguous_source_ids(keys, error):
    reply = {"status": "translated", "program": {"citations": [keys | {"excerpt": "sentence"}]}}
    with pytest.raises(ValueError, match=error):
        r85_contract.normalize_archived_citations(reply)


def test_archive_repair_is_lossless_and_leaves_misplaced_fields_alone():
    _, reply = submission()
    program = reply["program"]
    program["citations"].append(program["citations"][0].copy())
    program["citations"][0]["clause_ids"] = [program["citations"][0].pop("clause_id")]
    archival = {"status": reply["status"], "program": program}
    before = deepcopy(archival)
    repaired, changed = r85_contract.normalize_archived_citations(archival)
    assert archival == before
    assert changed == [0]
    assert repaired["program"]["citations"][0] == program["citations"][1]
    assert repaired["program"]["steps"] == program["steps"]
    misplaced = archival | {"citations": program["citations"]}
    assert r85_contract.normalize_archived_citations(misplaced) == (misplaced, [])
