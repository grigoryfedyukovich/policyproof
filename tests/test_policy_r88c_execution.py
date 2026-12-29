from copy import deepcopy
from types import SimpleNamespace

import pytest

from bench.policy_authoring_feedback.logic import formula
from bench.policy_disagreement import r88c_run as run
from bench.policy_disagreement import r88c_score, r88c_trial
from bench.policy_disagreement.mutations import expr_data
from bench.policy_disagreement.study import digest, read, stable, write
from bench.policy_disagreement.witness import cedar_domain

MEMBER = "An active member may read an unrestricted document."
OWNER = "Any active owner independently qualifies to read either kind of document."
SOURCE = f"{MEMBER} {OWNER}"
CASES = {
    "one": {
        "member": "Lee is not a member.",
        "owner": "Lee owns the document.",
        "restricted": "The document is restricted.",
        "suspended": "Lee is active.",
        "edit": "Lee asks to read the document.",
        "approved": "Lee has no temporary approval.",
    },
    "two": {
        "member": "Lee is not a member.",
        "owner": "Lee owns the document.",
        "restricted": "The document is restricted.",
        "edit": "Lee asks to read the document.",
        "approved": "Lee has no temporary approval.",
    },
}
MEMBER_TERMS = {"member": True, "restricted": False, "suspended": False}
OWNER_TERMS = {"owner": True, "suspended": False}
REVIEW = {
    "readings": [
        {
            "name": "independent-grants",
            "grants": [
                {
                    "key": key,
                    "when": {"quote": sentence, "terms": terms | {"edit": False}},
                }
                for key, sentence, terms in (
                    ("member", MEMBER, MEMBER_TERMS),
                    ("owner", OWNER, OWNER_TERMS),
                )
            ],
            "barriers": [],
            "grants_complete": True,
            "barriers_complete": True,
        }
    ],
    "note": "The owner grant is independent.",
}
VALUES = {
    "member": False,
    "owner": True,
    "restricted": True,
    "suspended": False,
    "edit": False,
    "approved": False,
}
USAGE = {"input_tokens": 10, "output_tokens": 2}


def references(sources):
    domain = cedar_domain()
    cases = {}
    for key, words in CASES.items():
        facts = {name: VALUES[name] for name in words}
        completions = [
            index
            for index, profile in enumerate(domain.rows)
            if all(profile[name] == value for name, value in facts.items())
        ]
        cases[key] = {"facts": facts, "completions": completions}
    result = {}
    for family in sources:
        prefix = "not suspended and not edit and "
        if family == "reference-gap":
            text = (
                f"({prefix}(member and not restricted or owner and not approved))"
                " or (member and restricted and edit and not owner and not suspended and not approved)"
            )
            cedar = (
                '(!principal.suspended && action == Action::"read" && '
                "((principal.member && !resource.restricted) || "
                "(resource.owner == principal && !context.approved))) || "
                '(principal.member && resource.restricted && action == Action::"edit" && '
                "!(resource.owner == principal) && !principal.suspended && !context.approved)"
            )
        else:
            text = f"{prefix}(member and not restricted or owner)"
            cedar = (
                '!principal.suspended && !(action == Action::"edit") && '
                "((principal.member && !resource.restricted) || resource.owner == principal)"
            )
        expr = formula(text, domain.fields)
        result[family] = {
            "vector": "".join("1" if val else "0" for val in domain.table(expr)),
            "cedar": f"permit(principal, action, resource) when {{ {cedar} }};",
            "reviewed": expr_data(expr),
            "reserved": list(range(48)),
            "requests": cases,
        }
    return result


def author_reply(packet, *, overlaps):
    first = [MEMBER_TERMS, OWNER_TERMS] if overlaps else [MEMBER_TERMS]
    return {
        "status": "translated",
        "author": packet["author"],
        "packet_sha256": digest(stable(packet)),
        "meanings": {
            key: {"kind": "rules", "grants": [{"action": "read", "groups": groups}]}
            for key, groups in zip(packet["focus"], (first, [OWNER_TERMS]), strict=True)
        },
    }


def test_sealed_scope_trial_end_to_end(tmp_path, monkeypatch):
    families = ("restored", "reference-gap", "reader-failure", "unavailable")
    sources = {family: {"source": SOURCE} for family in families}
    narratives = {
        family: {key: " ".join(fields.values()) for key, fields in CASES.items()}
        for family in families
    }
    target = references(sources)
    panel = tmp_path / "panel"
    panel.mkdir()
    write(panel / "freeze.json", {})
    study = tmp_path / "study"
    monkeypatch.setattr(r88c_trial.custody, "verify_custody", lambda _: None)
    monkeypatch.setattr(run.r86_run, "FAMILIES", len(sources))
    monkeypatch.setattr(run.r86_run, "REQUESTS_PER_FAMILY", len(CASES))

    def public(path, *, narratives=False, labels=False):
        assert path == panel
        if labels:
            assert (study / "narrative-lock.json").is_file()
            return sources, narratives_rows, target, {}
        return (sources, narratives_rows) if narratives else (sources,)

    narratives_rows = narratives
    sessions = []
    original_transport = run.r86_transport.transport

    def transport():
        runner = SimpleNamespace(MODEL=None)

        def execute(batch, binary, job):
            stage, key = batch.name, job["task"]
            assert runner.MODEL == run.phase_model(stage)
            assert stage in run.AUTHORS or (study / "author-lock.json").is_file()
            assert (
                stage not in (*run.NARRATIVES, *run.NARRATIVES.values())
                or (study / "policy-lock.json").is_file()
            )
            folder = batch / "jobs" / job["job_id"]
            packet = read(folder / "packet.json")
            thread = f"fixture:{stage}:{key}"
            sessions.append(thread)
            verdict, payload = "captured", None
            complete = {"type": "turn.completed", "usage": USAGE}
            if stage in run.AUTHORS:
                if key == "unavailable" and stage == "author-sol":
                    runner.write(folder / "claim.json", {"started": 0})
                    events = [
                        {"type": "thread.started", "thread_id": thread},
                        complete,
                    ]
                    (folder / "events.jsonl").write_bytes(
                        b"".join(stable(event).replace(b"\n", b"") + b"\n" for event in events)
                        + b'{"type":'
                    )
                    original_transport().execute(batch, binary, job)
                    return
                payload = (
                    b"{"
                    if key == "unavailable"
                    else author_reply(packet, overlaps=stage == "author-sol")
                )
            elif stage in run.READERS:
                assert set(packet) == {"instructions", "inputs", "source"}
                assert key != "unavailable"
                payload = b"[]" if key == "reader-failure" and stage == "reader-2" else REVIEW
            elif stage.startswith("mapping"):
                family, case = key.split("/")
                assert family != "unavailable"
                facts = target[family]["requests"][case]["facts"]
                payload = {"status": "mapped", "facts": facts}
                if stage == "mapping" and key == "restored/one":
                    verdict = "timeout"
                if stage == "mapping-retry":
                    assert key == "restored/one"
                    payload["support"] = CASES[case]
            else:
                direct = "yes" if key.endswith("/two") else "no"
                if stage == "direct-luna" and key == "unavailable/one":
                    verdict = "timeout"
                if stage == "direct-luna" and key == "unavailable/two":
                    verdict = "interrupted"
                if stage == "direct-retry-luna":
                    assert key == "unavailable/one"
                    direct = "yes"
                if stage == "direct-sol" and key == "restored/two":
                    direct = "open"
                payload = {"verdict": direct, "reason": "Fixture"}
            terminal = {"status": verdict, "sessions": [thread], "elapsed_ms": 10}
            if verdict == "captured":
                raw = payload if isinstance(payload, bytes) else stable(payload)
                (folder / "first-message.bin").write_bytes(raw)
                terminal.update(
                    usage=USAGE,
                    observed={"model": runner.MODEL, "effort": run.native.SETTINGS["effort"]},
                    response_sha256=digest(raw),
                )
            runner.write(folder / "terminal.json", terminal)

        runner.execute = execute
        return runner

    monkeypatch.setattr(run.panel, "read_panel", public)
    monkeypatch.setattr(run.r86_transport, "transport", transport)
    r88c_trial.freeze(study, panel)
    run.run(study, "prepare", 1)
    assert not (study / "batches").exists()
    run.run(study, "source", 1)
    assert not (study / "narrative-lock.json").exists()
    assert not run.batch_path(study, "direct-luna").exists()
    run.run(study, "run", 1)
    before = list(sessions)
    run.run(study, "run", 1)
    assert before == sessions
    _, policies, receipts = run.sealed(study)
    assert policies["author-sol"]["reader-failure"]["revised"]["status"] == "flagged"
    assert receipt_statuses(receipts, "unavailable") == ("invalid", "interrupted")
    assert receipts["author-sol"]["unavailable"]["terminal"]["usage"] == USAGE
    assert receipts["author-sol"]["unavailable"]["terminal"]["sessions"] == [
        "fixture:author-sol:unavailable"
    ]
    assert list(receipts["direct-retry-luna"]) == ["unavailable/one"]
    assert not receipts["direct-retry-sol"]
    scored = r88c_score.score(study)
    assert scored == r88c_score.score(study)
    assert scored["primary_sol_exact"] | {"interval": None} == {
        "original": 0,
        "revised": 1,
        "delta": 1,
        "denominator": 4,
        "interval": None,
    }
    assert scored["regressions"]["sol"] == {
        "newly_admitted": 2,
        "newly_admitted_inexact": 1,
        "new_false_allows": 3,
        "new_false_denials": 1,
    }
    gap = scored["families"]["reference-gap"]["regressions"]["sol"]
    assert len(gap["witnesses"]) == 4 and all(
        w["cedar"] != w["predicted"] for w in gap["witnesses"]
    )
    assert (
        scored["families"]["restored"]["requests"]["restored/two"]["answers"]["sol_revised"]
        == "open"
    )
    assert (
        scored["families"]["unavailable"]["requests"]["unavailable/two"]["answers"]["sol_revised"]
        == "unanswered"
    )
    costs = scored["families"]["restored"]["cost"]["standalone"]
    assert costs["sol_original"]["mapping"] == {}
    assert costs["sol_original"]["direct"]["attempts"] == 2
    assert costs["sol_revised"]["mapping"]["attempts"] == 3
    assert costs["sol_revised"]["source_review"]["attempts"] == 2
    assert costs["sol_revised"]["direct"] == {}
    assert scored["cost"]["research"]["attempts"] == len(sessions)
    write(tmp_path / "fixture-score.json", scored)
    job = read(run.batch_path(study, "direct-sol") / "registration.json")["jobs"][0]
    response = run.batch_path(study, "direct-sol") / "jobs" / job["job_id"] / "first-message.bin"
    response.write_bytes(b'{"verdict":"no"}')
    with pytest.raises(ValueError, match="registered settings, bytes or usage"):
        run.sealed(study)


def receipt_statuses(receipts, key):
    return tuple(receipts[f"author-{model}"][key]["status"] for model in ("luna", "sol"))


def test_score_checks_each_new_regression_against_native_cedar(monkeypatch):
    domain = cedar_domain()
    reference = references(("reference-gap",))["reference-gap"]
    fake = deepcopy(reference)
    index = next(i for i, bit in enumerate(reference["vector"]) if bit == "1")
    # Deliberately give the native checker a false frozen label.
    fake["vector"] = "0" * len(domain.rows)
    with pytest.raises(ValueError, match="did not reproduce"):
        r88c_score.native_regressions([index], fake, domain, "1" * len(domain.rows))
