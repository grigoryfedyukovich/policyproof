"""Historical B0 simulation for comparison only; never a production compiler."""

from __future__ import annotations

from typing import Any

from app.policy_builder.b0plus import fold_conditions


def _true_condition(cond: dict[str, Any]) -> bool:
    expr = cond.get("expression") if isinstance(cond, dict) else None
    return isinstance(expr, dict) and expr.get("op") == "bool" and expr.get("bool_value") is True


def compose_b0_collapse(
    atoms: list[dict[str, Any]],
    *,
    proposal_id: str,
    document_id: str,
    span_id: str,
    source_text: str | None = None,
    proposer_id: str = "b0-collapse",
) -> dict[str, Any]:
    """Replay B0 composer mistakes so the explorer can compare encodings.

    Not used in the live B0+ path. Behaviour (verified against the B0 design):

    * a multi-condition atom is split into one rule per condition (OR collapse)
    * ``relation=exception`` becomes a standalone ``implies(¬C, A)``
    * ``Rule.exceptions`` is never populated
    * actor is dropped from symbol ids
    * swallowed-scope labels are accepted
    * provenance is the whole span
    """
    from app.dsl.deontic import deontic_split
    from app.policy_builder.relation_rules import (
        action_display_name,
        bool_symbol_decl,
        close_action_modalities,
        compile_car_condition,
        default_condition_id,
        ref,
        relation_expr,
        resolved_action_identity,
    )

    _ = source_text
    declarations: dict[str, dict] = {}
    action_labels: dict[str, str] = {}
    rules: list[dict] = []
    unsupported: list[dict] = []

    def register(sid: str, declaration: dict) -> str:
        declarations.setdefault(sid, declaration)
        return sid

    def ensure_condition(
        label: str,
        sid: str | None = None,
        group: dict | None = None,
        actor: str | None = None,
        actor_label: str | None = None,
    ) -> str:
        # Historical B0 simulation intentionally ignores typed actors.
        _ = group, actor, actor_label
        sid = sid or default_condition_id(label)
        return register(
            sid,
            bool_symbol_decl(
                sid,
                name=label,
                description=f"Whether {label}.",
                span_id=span_id,
            ),
        )

    def ensure_action(action: dict, relation: str | None) -> str:
        label, modality, sid = resolved_action_identity(
            action["label"],
            action.get("modality"),
            relation=relation,
            symbol_id=action.get("symbol_id"),
        )
        declaration = bool_symbol_decl(
            sid,
            name=action_display_name(label, modality),
            description=f"Whether {modality} {label}.",
            span_id=span_id,
        )
        explicit_action_id = str(action.get("action_id") or "")
        semantic_action_id = explicit_action_id or deontic_split(sid)[1]
        declaration.update(action_id=semantic_action_id, modality=modality)
        action_labels[semantic_action_id] = label
        return register(sid, declaration)

    expanded: list[dict[str, Any]] = []
    last_action: dict | None = None
    for atom in atoms:
        if not isinstance(atom, dict):
            continue
        if atom.get("unsupported"):
            expanded.append(atom)
            continue
        action = atom.get("action") if isinstance(atom.get("action"), dict) else None
        if action:
            last_action = action
        conds = [c for c in fold_conditions(atom) if not _true_condition(c)] or fold_conditions(
            atom
        )
        relation = atom.get("relation")
        if relation == "exception" or atom.get("overrides") is not None:
            target = action or last_action
            for cond in conds or [{"expression": {"op": "bool", "bool_value": True}}]:
                expanded.append(
                    {
                        "condition": cond,
                        "action": target,
                        "relation": "exception",
                    }
                )
            continue
        if len(conds) > 1 and relation in (
            "enables",
            "necessary",
            "prohibits",
            "obligation",
            "alternative",
        ):
            for cond in conds:
                clone = dict(atom)
                clone["condition"] = cond
                clone["conditions"] = []
                clone["exceptions"] = []
                clone["condition_logic"] = "all"
                expanded.append(clone)
            continue
        expanded.append(atom)

    for index, atom in enumerate(expanded):
        if atom.get("unsupported"):
            fragment = atom["unsupported"]
            unsupported.append(
                {
                    "text": str(fragment.get("text") or "unsupported"),
                    "reason": str(fragment.get("reason") or "unsupported"),
                }
            )
            continue
        try:
            conds = fold_conditions(atom)
            action, relation = atom.get("action"), atom.get("relation")
            if not conds or action is None or relation is None:
                raise ValueError("B0 collapse requires condition, action and relation")
            ant = compile_car_condition(conds[0], ensure_condition)
            aid = ensure_action(action, relation)
            modality = deontic_split(aid)[0]
            polarity = conds[0].get("polarity", "positive")
            assertion = relation_expr(ant, ref(aid), "", relation, polarity, modality)
            name = str(conds[0].get("label") or "Boolean condition") + " / " + action["label"]
            rules.append(
                {
                    "rule_id": f"b0-r-{len(rules) + 1:03d}",
                    "name": name,
                    "source_relation": "necessary" if relation == "necessary" else "enables",
                    "source_condition": ant,
                    "source_outcome": ref(aid),
                    "guard": {"op": "bool", "bool_value": True},
                    "exceptions": [],
                    "assertion": assertion,
                    "provenance": [{"span_id": span_id, "start": 0, "end": 0}],
                    "source_atom_index": index,
                    "source_quote": None,
                    "source_transform": f"b0-collapse:{relation}",
                }
            )
        except (ValueError, TypeError, KeyError) as error:
            import json

            unsupported.append(
                {
                    "text": json.dumps(atom, ensure_ascii=False, default=str)[:2000],
                    "reason": f"B0 collapse record {index + 1}: {error}"[:500],
                }
            )

    return {
        "schema_version": "0.2",
        "proposal_id": proposal_id,
        "proposer_id": proposer_id,
        "document_id": document_id,
        "span_ids": [span_id],
        "declarations": close_action_modalities(
            list(declarations.values()),
            span_id=span_id,
            labels=action_labels,
        ),
        "rules": rules,
        "ambiguities": [],
        "unsupported_fragments": unsupported,
    }
