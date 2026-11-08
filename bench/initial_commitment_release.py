"""Replay an initial commitment and finalize it without a model repair call.

This composes existing source and observation release boundaries. It never edits
an initial, a source hypothesis, a ledger or a historical collection directory.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from bench import source_observation_profile as profile  # noqa: E402

native, v1, digest = profile.native, profile.v1, profile.digest
FORMAT = "initial-commitment-finalization-v1"


def source_identity():
    return dict(
        profile=profile.source_identity(),
        finalizer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )


def uncertainty_witnesses(candidate, unknowns, timeout_ms):
    """Conservative two-point proof, not a completeness claim for the source.

    Find two consistent worlds agreeing on every other primitive fact, then
    require each full fact valuation to force its opposite target polarity.
    Mere decision nondeterminism cannot satisfy those latter checks.
    """
    z3 = v1.z3
    formula = v1._formula(candidate)
    facts = {
        d["symbol_id"]
        for d in formula["declarations"]
        if d.get("kind", "symbol") == "symbol" and d.get("role") == "fact"
    }
    unknown = {
        s for u in unknowns if u["kind"] == "primitive_fact" for s in u["affected_symbol_ids"]
    }
    if not unknown or not unknown <= facts:
        return dict(status="unproved", reason="no bound primitive uncertainty")
    logic = v1.Logic(formula, timeout_ms)
    pairs = [
        (symbol, z3.Const("finalizer-twin:" + digest(formula) + ":" + sid, symbol.sort()))
        for sid, symbol in logic.symbols.items()
    ]

    def other(term):
        return z3.substitute(term, *pairs)

    base = [*logic.base, *(r for _, r in logic.rules), logic.observed]
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(*base, *(other(t) for t in base), logic.query, z3.Not(other(logic.query)))
    solver.add(*(logic.symbols[s] == other(logic.symbols[s]) for s in facts - unknown))
    status = str(solver.check())
    if status != "sat":
        return dict(status="unproved", paired_world_check=status)
    model = solver.model()
    checks, worlds = [], []
    for positive in (True, False):
        values = {
            s: model.eval(
                logic.symbols[s] if positive else other(logic.symbols[s]), model_completion=True
            )
            for s in sorted(facts)
        }
        point = z3.Solver()
        point.set(timeout=timeout_ms)
        point.add(*base, *(logic.symbols[s] == value for s, value in values.items()))
        consistent = str(point.check())
        point.add(z3.Not(logic.query) if positive else logic.query)
        opposite = str(point.check())
        checks.append(dict(consistent=consistent, opposite_polarity=opposite))
        worlds.append(
            dict(
                answer="yes" if positive else "no",
                primitive_facts={s: str(v) for s, v in values.items()},
            )
        )
    proved = all(c == dict(consistent="sat", opposite_polarity="unsat") for c in checks)
    changed = [
        s
        for s in sorted(unknown)
        if worlds[0]["primitive_facts"][s] != worlds[1]["primitive_facts"][s]
    ]
    return dict(
        status="proved" if proved else "unproved",
        paired_world_check=status,
        allowed_change_symbols=sorted(unknown),
        changed_symbols=changed,
        point_checks=checks,
        worlds=worlds,
        qualification="Two decisive fact valuations within the encoding; not source completeness.",
    )


def finalize(public, target, source_contract, observation_profile, initial_job):
    initial_job = Path(initial_job)
    initial_result = profile._read(initial_job / "result.json")
    parent = initial_result.get("candidate")
    if parent is None:
        raise ValueError("initial has no executable candidate; preserve its failed collection")
    view = native.historical._load_initial(initial_job, public, parent, target)
    profile.verify_profile(public, target, parent, source_contract, observation_profile)
    timeout = view["timeout_ms"]
    authored = view["initial"]
    observed = authored["observations"]
    unknowns = authored.get("uncertainties", [])
    payload = dict(
        public=public,
        sealed_target=target,
        parent=parent,
        source_condition_contract=source_contract,
        authoring_view=view,
    )
    feedback = profile.feedback(payload, observation_profile, timeout)
    result = native._apply_release_boundary(
        initial_result,
        public=public,
        sealed_target=target,
        contract_parent=parent,
        source_contract=source_contract,
        observation_contract=observation_profile["release_observation_contract"],
        observations=observed,
        uncertainties=unknowns,
        timeout_ms=timeout,
    )
    qualified = profile.qualify(
        public,
        target,
        parent,
        source_contract,
        observation_profile,
        parent,
        observed,
        unknowns,
        timeout_ms=timeout,
    )
    inner = result.pop("certificate", None)
    result["native_certificate"] = inner
    result["profile_observation_qualification"] = qualified
    result["source_repair_feedback"] = feedback
    result["native_repair_agenda"] = view["repair_agenda"]
    gates_pass = (
        qualified["status"] == "qualified"
        and result["source_condition_qualification"]["status"] == "qualified"
    )
    uncertainty = None
    if inner and gates_pass:
        body = dict(
            format=profile.POLICY,
            source_identity=profile.source_identity(),
            native_certificate=inner,
            observation_profile=observation_profile,
            observation_qualification=qualified,
        )
        certificate = dict(body=body, sha256=digest(body))
        profile.verify_certificate(public, parent, target, certificate)
        result["certificate"] = certificate
        result["release_qualification"] = profile.POLICY
        status = "released"
    else:
        result.update(answer="abstain", applied=False, newly_validated=False)
        clean = (
            gates_pass
            and not initial_result.get("errors")
            and not initial_result.get("semantic_unresolved")
            and not initial_result.get("review_reasons")
            and not initial_result.get("uncertainty_review_reasons")
            and initial_result["answer"] == "abstain"
        )
        if clean:
            uncertainty = uncertainty_witnesses(parent, unknowns, timeout)
        status = (
            "clean_abstention"
            if uncertainty and uncertainty["status"] == "proved"
            else "repair_required"
            if feedback["source_repair_agenda"] or view["repair_agenda"]
            else "review_required"
        )
        result.pop("release_qualification", None)
        result["source_fidelity_qualified"] = gates_pass
        result["disposition"] = status.upper()
    receipt = dict(
        format=FORMAT,
        source_identity=source_identity(),
        public_sha256=digest(public),
        target_sha256=target["sha256"],
        candidate_sha256=digest(parent),
        initial_bundle_hashes=view["initial_bundle_hashes"],
        source_contract_sha256=source_contract["sha256"],
        observation_profile_sha256=observation_profile["sha256"],
        status=status,
        repair_required=status == "repair_required",
        model_calls=0,
        uncertainty_witnesses=uncertainty,
    )
    result["native_release_protocol"] = result["protocol"]
    result["protocol"] = FORMAT
    result["finalization"] = {**receipt, "sha256": digest(receipt)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("public", "target", "source-contract", "profile", "initial-job", "out"):
        parser.add_argument("--" + option, required=True, type=Path)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(args.initial_job.resolve()):
        raise ValueError("output cannot be inside the historical initial collection")
    if args.out.exists():
        raise ValueError("finalization output must be new; historical files are never overwritten")
    result = finalize(
        profile._read(args.public),
        profile._read(args.target),
        profile._read(args.source_contract),
        profile._read(args.profile),
        args.initial_job,
    )
    v1._write(args.out, profile.canonical(result))
    print(profile.canonical(result["finalization"]).decode())


if __name__ == "__main__":
    main()
