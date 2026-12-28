"""Lock the proposal treatments and score the fresh-family transfer comparison."""

from __future__ import annotations

from collections import Counter

from app.dsl.ast import Expr

from .authoring import Citation, clauses_for, resolve
from .fresh_score import decisions, expected_answer, usage
from .fresh_trial import guard_decision
from .r7_replay import mapped_verdict, scope_proofs
from .r7_transfer import ARMS, STAGES, TREATMENTS, ensure_independent, sealed, verified
from .scope import Scope, extract_scope
from .study import digest, file_hash, read, stable, write
from .witness import Theory, cedar_domain


def retain(path, row):
    if not path.exists():
        write(path, row)
    elif path.read_bytes() != stable(row):
        raise ValueError(f"locked output differs: {path.name}")


def manual_scope(source, citation, registered):
    if citation != registered["citation"]:
        return None
    support = Citation.model_validate(citation)
    documents = {"source": source}
    provenance = resolve(support, clauses_for(documents), documents)
    return Scope(
        Expr.model_validate(registered["expression"]),
        "withdrawals",
        "manual_control",
        "registered_full_sentence",
        digest(source.encode()),
        support,
        (provenance,),
    )


def freeze_proposals(sources, offers, rows, manual, domain):
    proposals = {}
    for slot, row in rows.items():
        family = slot.split(".", 1)[1]
        offer = offers[family]
        result = {"status": row["status"], "parent": offer.get("original")}
        if row["status"] == "accepted":
            source = sources[family]["source"]
            parent = Expr.model_validate(offer["original"])
            proposal = Expr.model_validate(row["formula"])
            citation = row["citation"]
            automatic = extract_scope(source, citation, domain.fields)
            manual_choice = manual_scope(source, citation, manual[family])
            result.update(
                proposed=row["formula"],
                citation=citation,
                automatic=scope_proofs(parent, proposal, automatic, domain),
                manual=scope_proofs(parent, proposal, manual_choice, domain),
            )
        proposals[slot] = result
    return proposals


def apply_treatments(proposal, parent, guard, domain):
    if proposal["status"] != "accepted":
        return {
            method: {"formula": parent, "action": f"kept_{proposal['status']}"}
            for method in TREATMENTS
        }
    result = {"original_guard": guard_decision(parent, proposal["proposed"], guard, domain)}
    for method, proof, use_restriction in (
        ("scope_rejection", proposal["automatic"], False),
        ("scope_limited", proposal["automatic"], True),
        ("manual_limited", proposal["manual"], True),
    ):
        query = proof.get("restricted_check", proof["check"]) if use_restriction else proof["check"]
        if query["status"] == "preserved":
            candidate = proof["restricted"] if use_restriction else proposal["proposed"]
            result[method] = guard_decision(parent, candidate, guard, domain)
        else:
            result[method] = {"formula": parent, "action": f"kept_{query['status']}"}
    return result


def lock(root):
    verified(root)
    phases = {phase: sealed(root, phase) for phase in STAGES if phase != "case"}
    ensure_independent(phases.values())
    sources, offers = read(root / "sources.json"), read(root / "offers.json")
    domain = cedar_domain()
    for family, offer in offers.items():
        if offer["status"] == "eligible" and (
            offer["witness_index"] not in sources[family]["guard"]
            or offer["random_index"] not in sources[family]["guard"]
        ):
            raise ValueError("review offer contains a held-out profile")
    proposals = freeze_proposals(
        sources, offers, phases["review"], read(root / "manual-scopes.json"), domain
    )
    retain(root / "proposals.json", proposals)
    # The proposal expressions and source scopes are fixed before guard labels are opened.
    truth = read(root / "guard.json")
    locks = {}
    for slot, proposal in proposals.items():
        family = slot.split(".", 1)[1]
        initial, correction = (
            phases[phase][f"author.{family}"] for phase in ("author", "correction")
        )
        parent = (
            correction["formula"] if correction["status"] == "accepted" else initial.get("formula")
        )
        if proposal["parent"] != parent or set(map(int, truth[family])) != set(
            sources[family]["guard"]
        ):
            raise ValueError("proposal parent or guard labels differ from the frozen partition")
        locks[slot] = apply_treatments(proposal, parent, truth[family], domain)
    retain(root / "lock.json", locks)
    retain(
        root / "lock-receipt.json",
        {
            name: file_hash(root / name)
            for name in (
                "freeze.json",
                "guard.json",
                "offers.json",
                "proposals.json",
                "lock.json",
                "author/sealed.json",
                "correction/sealed.json",
                "review/sealed.json",
            )
        },
    )
    print(
        "lock",
        {
            arm: {
                method: sum(
                    locks[slot][method]["action"] == "adopted"
                    for slot in locks
                    if slot.startswith(f"{arm}.")
                )
                for method in TREATMENTS
            }
            for arm in ARMS
        },
        flush=True,
    )


def locked(root):
    receipt = read(root / "lock-receipt.json")
    for name, expected in receipt.items():
        if file_hash(root / name) != expected:
            raise ValueError(f"treatment custody changed: {name}")
    return read(root / "lock.json")


def index_truth(hidden, partition):
    truth = {int(index): value for index, value in hidden["rows"].items()}
    guard = set(partition["guard"])
    if set(truth) != set(partition["reserved"]) or guard & truth.keys() or len(truth) != 48:
        raise ValueError("held-out labels differ from the disjoint frozen partition")
    return truth


def policy_models(family, reference, first, correction, locks):
    expressions = {
        "first": first.get("formula"),
        "author": correction["formula"]
        if correction["status"] == "accepted"
        else first.get("formula"),
        "reviewed": reference["reviewed"],
        **{
            f"{arm}_{method}": locks[f"{arm}.{family}"][method]["formula"]
            for arm in ARMS
            for method in TREATMENTS
        },
    }
    return {
        key: Expr.model_validate(value) if value is not None else None
        for key, value in expressions.items()
    }


def paired_families(fixed, results):
    return {
        arm: {
            family: {
                method: {
                    "net_correct_vs_original_guard": (
                        fixed[family][f"{arm}_{method}"]["correct"]
                        - fixed[family][f"{arm}_original_guard"]["correct"]
                    ),
                    "held_out_corrections_preserved": len(
                        set(results[f"{arm}.{family}"]["original_guard"]["corrected"])
                        & set(results[f"{arm}.{family}"][method]["corrected"])
                    ),
                    "held_out_regressions_prevented": len(
                        set(results[f"{arm}.{family}"]["original_guard"]["regressed"])
                        - set(results[f"{arm}.{family}"][method]["regressed"])
                    ),
                    "held_out_new_regressions": len(
                        set(results[f"{arm}.{family}"][method]["regressed"])
                        - set(results[f"{arm}.{family}"]["original_guard"]["regressed"])
                    ),
                }
                for method in TREATMENTS
                if method != "original_guard"
            }
            for family in fixed
        }
        for arm in ARMS
    }


def changed_indices(reference, parent, candidate):
    if parent is None or candidate is None:
        return {"corrected": [], "regressed": []}
    return {
        "corrected": [
            i for i, val in reference.items() if parent[i] != val and candidate[i] == val
        ],
        "regressed": [
            i for i, val in reference.items() if parent[i] == val and candidate[i] != val
        ],
    }


def score(root):
    study = verified(root, deep=True)
    locks = locked(root)
    phases = {phase: sealed(root, phase) for phase in STAGES}
    sessions = ensure_independent(phases.values())
    domain = cedar_domain()
    sources, held_out = read(root / "sources.json"), read(root / "hidden-reference.json")
    cases, proposals = read(root / "case-custody.json"), read(root / "proposals.json")
    models, references, fixed, proposal_scores = {}, {}, {}, {}
    for family, partition in sources.items():
        truth = index_truth(held_out[family], partition)
        references[family] = truth
        key = f"author.{family}"
        models[family] = policy_models(
            family, held_out[family], phases["author"][key], phases["correction"][key], locks
        )
        tables = {
            method: domain.table(expr) if expr is not None else None
            for method, expr in models[family].items()
        }
        if any(tables["reviewed"][i] != value for i, value in truth.items()):
            raise ValueError("reviewed policy differs from its independent Cedar qualification")
        fixed[family] = {
            method: decisions(table, truth, tables["author"]) for method, table in tables.items()
        }
        for arm in ARMS:
            slot = f"{arm}.{family}"
            proposal = proposals[slot]
            raw = (
                domain.table(Expr.model_validate(proposal["proposed"]))
                if "proposed" in proposal
                else None
            )
            proposal_scores[slot] = {
                "status": proposal["status"],
                "scope_status": proposal.get("automatic", {}).get("check", {}).get("status"),
                "raw": changed_indices(truth, tables["author"], raw),
                **{
                    method: changed_indices(truth, tables["author"], tables[f"{arm}_{method}"])
                    | {"action": locks[slot][method]["action"]}
                    for method in TREATMENTS
                },
            }
    verdicts = {}
    for key, case in cases.items():
        family = case["family"]
        truth = references[family]
        possible = {truth[index] for index in case["completion_indices"]}
        if (
            set(domain.possible(Theory(models[family]["reviewed"]), case["facts"]).values)
            != possible
        ):
            raise ValueError("narrative completions differ from the qualified reference")
        direct, mapped = (phases["case"][f"{role}.{key}"] for role in ("direct", "map"))
        answers = {
            "direct": direct["verdict"] if direct["status"] == "accepted" else "unanswered",
            **{
                method: mapped_verdict(
                    [expr.model_dump(mode="json")] if expr is not None else [], mapped, domain
                )
                for method, expr in models[family].items()
            },
        }
        answer = expected_answer(possible)
        verdicts[key] = {
            "family": family,
            "truth": answer,
            "answers": answers,
            "mapping": mapped["status"],
            "reference_facts": case["facts"],
            "mapped_facts": mapped.get("facts"),
            "mapping_exact": mapped.get("facts") == case["facts"],
            "classes": {
                method: "unanswered"
                if value == "unanswered"
                else "correct"
                if value == answer
                else "wrong"
                for method, value in answers.items()
            },
        }
    methods = next(iter(fixed.values())).keys()
    all_rows = [row for slots in phases.values() for row in slots.values()]
    return {
        "study_sha256": file_hash(root / "freeze.json"),
        "treatment_lock_sha256": file_hash(root / "lock-receipt.json"),
        "planned_slots": sum(map(len, study["slots"].values())),
        "unique_native_sessions": sessions,
        "status_by_stage": {
            phase: dict(Counter(row["status"] for row in slots.values()))
            for phase, slots in phases.items()
        },
        "coverage": {
            method: sum(family[method] is not None for family in models.values())
            for method in methods
        },
        "fixed_totals": {
            method: {
                field: sum(family[method][field] for family in fixed.values())
                for field in ("correct", "wrong", "unanswered", "exact", "corrected", "regressed")
            }
            for method in methods
        },
        "fixed_by_family": fixed,
        "proposals": proposal_scores,
        "paired_family_results": paired_families(fixed, proposal_scores),
        "narrative_totals": {
            method: {
                "classes": dict(Counter(value["classes"][method] for value in verdicts.values())),
                "answers": dict(Counter(value["answers"][method] for value in verdicts.values())),
            }
            for method in ("direct", *methods)
        },
        "narratives": verdicts,
        "cost": {
            "total": usage(all_rows),
            "by_role": {
                "author_first": usage(phases["author"].values()),
                "author_correction": usage(phases["correction"].values()),
                **{
                    role: usage(
                        row for key, row in phases[phase].items() if key.startswith(f"{role}.")
                    )
                    for phase, roles in (("review", ARMS), ("case", ("direct", "map")))
                    for role in roles
                },
            },
            "by_family": {
                family: usage(
                    row
                    for phase, slots in phases.items()
                    for key, row in slots.items()
                    if slot_family(phase, key, cases) == family
                )
                for family in sources
            },
        },
    }


def slot_family(phase, slot, cases):
    task = slot.split(".", 1)[1]
    return cases[task]["family"] if phase == "case" else task
