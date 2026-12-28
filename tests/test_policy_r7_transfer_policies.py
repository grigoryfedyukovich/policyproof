from itertools import combinations

from app.dsl.ast import Expr

from bench.policy_disagreement.authoring import Citation, clauses_for, resolve
from bench.policy_disagreement.fresh_policies import FAMILIES as ARCHIVE
from bench.policy_disagreement.transfer_policies import FAMILIES, qualified_panel
from bench.policy_disagreement.witness import cedar_domain


def test_fresh_families_have_independent_references_and_disjoint_profiles():
    panel = qualified_panel()
    assert len(FAMILIES) == 8
    assert not FAMILIES.keys() & ARCHIVE.keys()
    assert len(panel["case-custody.json"]) == 48
    domain = cedar_domain()
    decisions = []
    for family, source in panel["sources.json"].items():
        guard = panel["guard.json"][family]
        held_out = panel["hidden-reference.json"][family]
        assert panel["sources.json"][family]["source"] not in {
            policy.source for policy in ARCHIVE.values()
        }
        assert len(guard) == 16 and len(held_out["rows"]) == 48
        assert not guard.keys() & held_out["rows"].keys()
        assert set(guard) | set(held_out["rows"]) == set(map(str, range(64)))
        table = tuple((guard | held_out["rows"])[str(i)] for i in range(64))
        assert domain.table(Expr.model_validate(held_out["reviewed"])) == table
        decisions.append(table)
        manual = panel["manual-scopes.json"][family]
        document = {"source": source["source"]}
        span = resolve(Citation.model_validate(manual["citation"]), clauses_for(document), document)
        assert source["source"][span.start : span.end] == FAMILIES[family].scope_sentence
        profiles = domain.table(Expr.model_validate(manual["expression"]))
        assert any(profiles) and not all(profiles)
        assert all(not outcome for outcome, inside in zip(table, profiles, strict=True) if inside)
    assert all(a != b for a, b in combinations(decisions, 2))
    for case in panel["case-custody.json"].values():
        assert len(case["facts"]) in (5, 6)
        held_out = panel["hidden-reference.json"][case["family"]]
        assert set(map(str, case["completion_indices"])).issubset(held_out["rows"])
