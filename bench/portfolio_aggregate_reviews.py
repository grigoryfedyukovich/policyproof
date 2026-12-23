"""Recompute local checks from saved candidate-side contracts, without score references."""

from __future__ import annotations

import calendar
import re
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from bench.portfolio_admission import validate_admission
from bench.portfolio_aggregate import Candidate, Finding, result_pin
from bench.portfolio_conditional_claim import (
    ClaimCertificate,
    ClaimContract,
    ReviewedAnswer,
    ReviewedClaim,
    render_source_bound_claim,
)
from bench.portfolio_contract_formation import (
    ContractProposal,
    CriteriaProposal,
    ExclusionProposal,
    Fact,
    binding_errors,
)
from bench.portfolio_exclusion_scope import (
    Applicability,
    ExclusionScope,
    Measurement,
    ReviewedTarget,
    ScopedThreshold,
    check_criteria_scope,
    check_exclusion_scope,
)
from bench.portfolio_numeric_exclusion import ReviewedThreshold
from bench.roadmap_full_inputs import digest, policy_id

Rows = Mapping[str, Mapping[str, Any]]


def _threshold(value: dict[str, Any]) -> ScopedThreshold:
    applies = value["applies"]
    return ScopedThreshold(
        ReviewedThreshold(**value["threshold"]),
        Measurement(**value["rule_measurement"]),
        Measurement(**value["case_measurement"]),
        Applicability(
            applies["policy_quote"],
            Fact.model_validate(applies["fact"]) if applies["fact"] else None,
            applies["reason"],
        )
        if applies
        else None,
        value["necessity"],
        value["fact_field"],
        value["route"],
    )


class ArchiveReviews:
    def __init__(
        self,
        files: Any,
        cases: Rows,
        policies: Mapping[str, str],
        lanes: Mapping[str, Mapping[str, Candidate]],
    ) -> None:
        self.files = files
        self.cases = cases
        self.policies = policies
        self.lanes = lanes
        self.findings: dict[str, list[Finding]] = defaultdict(list)
        self.root = Path("claim-diagnostic")

    def read(self, path: str | Path) -> Any:
        return self.files.read(self.root / path)

    def packet(self, case: str) -> dict[str, str]:
        row = self.cases[case]
        return {**row, "policy": self.policies[row["url"]]}

    def add(
        self,
        case: str,
        lane: str,
        target: str,
        status: Any,
        reason: str,
        source: str | Path,
        detail: dict[str, Any],
    ) -> None:
        current = self.lanes[lane].get(case)
        if current is not None and current.result is not None:
            self.findings[case].append(
                Finding(
                    lane,
                    result_pin(current.result),
                    target,
                    status,
                    reason,
                    str(self.root / source),
                    detail,
                )
            )

    def admission(self) -> None:
        path = "results.json"
        for row in self.read(path)["diagnostic_rows"].values():
            if row["authored_control"]:
                continue
            case, lane = row["dataset_case"], row["candidate_lane"]
            packet = self.packet(case)
            policy = packet.pop("policy")
            capture = self.lanes[lane][case]
            if (
                packet != row["public_input"]
                or digest(policy.encode()) != row["policy_sha256"]
                or capture.result != row["candidate"]
            ):
                raise ValueError(f"diagnostic review binding changed for {case}/{lane}")
            saved = row["verifier_result"]
            contract = {
                key: saved[key] for key in ("target", "proposition", "rationale", "rule", "facts")
            }
            checked = validate_admission({**packet, "candidate": capture.result}, contract, policy)
            if checked is None or (checked["decision"], checked["reason"]) != (
                saved["decision"],
                saved["reason"],
            ):
                raise ValueError(f"diagnostic review failed to reproduce for {case}/{lane}")
            reason = checked["reason"]
            status = (
                "confirm"
                if checked["decision"] == "admit"
                else "block"
                if checked["decision"] == "reject" or reason == "material_unknown"
                else "unresolved"
            )
            date_check = _date_comparison(contract)
            self.add(
                case,
                lane,
                checked["proposition"],
                status,
                reason,
                path,
                {
                    "semantic_basis": "archived authored method contract",
                    "rule": checked["rule"],
                    "possible": checked["possible"],
                    "materiality": checked.get("materiality"),
                    "date_comparison": date_check,
                },
            )

    def guarded_routes(self) -> None:
        for cohort in ("original-abstentions", "alternative-route"):
            folder = Path("conditional-claim") / cohort
            plan = self.read(folder / "registration.json")["slots"]
            review_file = self.read(folder / "review.json")
            if review_file["registration_sha256"] != self.files.sha256(
                self.root / folder / "registration.json"
            ):
                raise ValueError(f"review registration differs for {cohort}")
            for slot, reg in plan.items():
                case = reg["case_alias"]
                reviewed = review_file["slots"][slot]
                if reviewed.get("review", reviewed.get("status")) != "bound":
                    continue
                public_path = folder / "source-only" / f"{slot}.json"
                public = self.read(public_path)
                packet = self.packet(case)
                capture = self.lanes["R2"][case]
                if (
                    self.files.sha256(self.root / public_path) != reg["source_only_sha256"]
                    or digest(packet["policy"].encode()) != reg["policy_sha256"]
                    or any(packet[k] != public[k] for k in ("question", "scenario", "policy"))
                    or capture.capture != reg["job"]
                    or capture.answer != "abstain"
                ):
                    raise ValueError(f"guarded route case or capture differs for {case}")
                required = frozenset(reviewed["condition_spans"])
                contract = ClaimContract(
                    reviewed["target"],
                    reviewed["claim"],
                    reviewed.get("accepts_qualified", True),
                    required,
                    {"conditions met": required}
                    | {
                        f"{name} unresolved or fails": required - {name}
                        for name in sorted(required)
                    },
                )
                self._guard(case, packet, contract, reviewed, folder / "review.json")

        folder = Path("conditional-claim")
        reviewed = self.read(folder / "source-binding/reviewed-spans.json")
        tied = [
            key
            for key, row in self.cases.items()
            if all(row[k] == reviewed["case"][k] for k in ("question", "scenario"))
        ]
        if len(tied) != 1:
            raise ValueError("reviewed helpline case no longer has a unique original case")
        case = tied[0]
        approved = self.read(folder / "reviewed-policy-recovery/registration.json")
        original_case = approved["approved_case"]
        if (
            not isinstance(original_case, str)
            or not re.fullmatch(r"dev-[0-9]+", original_case)
            or original_case not in approved["original_case_ids"]
        ):
            raise ValueError("reviewed helpline registration names an invalid original case")
        original = self.read(folder / f"{original_case}-contract.json")
        packet = self.packet(case)
        policy_sha = digest(packet["policy"].encode())
        if (
            any(original[key] != packet[key] for key in ("question", "scenario"))
            or policy_sha != original["policy_sha256"]
            or policy_sha != approved["policy_sha256"]
            or policy_sha != reviewed["reviewed_policy_sha256"]
            or {key: list(value) for key, value in reviewed["condition_spans"].items()}
            != {key: value["span"] for key, value in approved["approved_conditions"].items()}
        ):
            raise ValueError("reviewed helpline policy, case or conditions changed")
        required = frozenset(original["supporting_claim"]["material_guard"])
        contract = ClaimContract(
            reviewed["reviewed_target"],
            reviewed["supporting_claim"],
            True,
            required,
            {
                key: frozenset(value)
                for key, value in original["reviewed_geographic_alternatives"].items()
            },
        )
        self._guard(
            case,
            packet,
            contract,
            {
                **reviewed,
                "route_wording": "the archived guide lists the Bereavement Service helpline for ordinary Funeral Expenses Payment phone claims",
                "condition_wording": {
                    "outside_northern_ireland": "he lives outside Northern Ireland",
                    "outside_scotland": "he lives outside Scotland",
                },
            },
            folder / "reviewed-policy-recovery/registration.json",
        )

    def _guard(
        self,
        case: str,
        packet: dict[str, str],
        contract: ClaimContract,
        reviewed: dict[str, Any],
        source: Path,
    ) -> None:
        policy = packet["policy"]
        spans = {key: tuple(span) for key, span in reviewed["condition_spans"].items()}
        claim = ReviewedClaim(
            contract,
            packet["question"],
            packet["scenario"],
            policy_id(policy),
            digest(policy.encode()),
            tuple(reviewed["route_span"]),
            spans,
            frozenset(spans),
            tuple(tuple(span) for span in reviewed.get("alternative_route_spans", ())),
        )
        answer = ReviewedAnswer(claim, reviewed["route_wording"], reviewed["condition_wording"])
        certificate = ClaimCertificate(
            contract.target, contract.supporting_claim, contract.required
        )
        capture = self.lanes["R2"][case]
        rendered = render_source_bound_claim(
            answer,
            certificate,
            packet=packet,
            policy=policy,
            collected=capture.result,
        )
        if rendered.check.disposition in {"yes", "qualified_yes"}:
            self.add(
                case,
                "R2",
                contract.target,
                "qualified",
                rendered.check.reason,
                source,
                {
                    **asdict(rendered),
                    "semantic_basis": "archived source-only reviewed claim and approved policy spans",
                },
            )
            self._check_route_negatives(case, packet, answer, certificate, source)

    def _check_route_negatives(
        self,
        case: str,
        packet: dict[str, str],
        answer: ReviewedAnswer,
        certificate: ClaimCertificate,
        source: Path,
    ) -> None:
        contract = answer.claim.contract
        if not contract.target.startswith(("availability_", "available_", "possibility_")):
            return
        # A source-only review identifies the original target as availability.
        # A negative that cites this same live route cannot use failure to
        # establish personal compliance as a global exclusion.
        for lane, captures in self.lanes.items():
            capture = captures.get(case)
            if capture is None or capture.answer != "no" or capture.result is None:
                continue
            reviewed = render_source_bound_claim(
                answer,
                certificate,
                packet=packet,
                policy=packet["policy"],
                collected=capture.result,
            )
            if reviewed.check.disposition in {"yes", "qualified_yes"}:
                self.add(
                    case,
                    lane,
                    contract.target,
                    "block",
                    "qualified_route_defeats_global_no",
                    source,
                    {
                        **asdict(reviewed),
                        "semantic_basis": "archived source-only availability target; same bound cited route",
                    },
                )

    def scoped_thresholds(self) -> None:
        path = "exclusion-scope/results.json"
        reviewed = self.read(path)["cases"]
        screens = self.read("numeric-exclusion/saved-no-screen.json")
        slots = self.read("contract-formation-v2/collection.json")["slots"]
        # These are the original-input controls. The modified-scenario controls
        # remain regression evidence and never enter this candidate pool.
        proposals = {
            "coastguard": (
                "q-5683e8380e76ab0ea539eb32",
                slots["c"]["proposal"],
                "individual_eligibility",
            ),
            "guardian": (
                "q-de52ce2698c5c3e915cf184e",
                self.read("contract-formation/exclusion-control.json")["typed_offline_conversion"],
                "individual_eligibility",
            ),
        }
        for name, case, kind in (
            ("sick_pay", "q-0b7af32f19ff699bcb3cfb27", "individual_eligibility"),
            ("solo_visit", "q-c7c4fdf20eef43361454926b", "route_availability"),
        ):
            proposals[name] = (case, screens["rows"][case]["proof"]["adapted_proposal"], kind)
        for name, (case, raw, kind) in proposals.items():
            packet = self.packet(case)
            proposal = ExclusionProposal.model_validate(raw)
            saved = reviewed[name]
            target = ReviewedTarget(
                packet["question"],
                packet["scenario"],
                proposal.target,
                kind,
                digest(packet["policy"].encode()),
            )
            check = check_exclusion_scope(
                [proposal],
                packet,
                ExclusionScope(
                    target,
                    tuple(_threshold(row["condition"]) for row in saved["blockers"]),
                ),
            )
            if check.reason != saved["reason"] or not check.overall_exclusion:
                raise ValueError(f"numeric exclusion did not reproduce for {case}")
            if self.lanes["R2"][case].answer != "no":
                raise ValueError(f"verified saved numeric NO changed for {case}")
            self.add(
                case,
                "R2",
                proposal.target.yes_means,
                "confirm",
                check.reason,
                path,
                {
                    "scope": kind,
                    "overall_exclusion": check.overall_exclusion,
                    "comparisons": [
                        {
                            "observed": str(item.comparison.observed),
                            "threshold": str(item.comparison.threshold),
                            "rule": item.comparison.rule,
                            "meets_requirement": item.comparison.meets_requirement,
                        }
                        for item in check.blockers
                        if item.comparison is not None
                    ],
                    "semantic_basis": "archived target, measurement and necessity review",
                },
            )

        self._route_controls(reviewed, slots, path)

    def _route_controls(self, reviewed: Rows, slots: Rows, path: str) -> None:
        for slot, name in (("a", "trailer_criteria"), ("b", "refusal_criteria")):
            source = self.read(f"contract-formation-v2/inputs/{slot}.json")
            case = self._case_for(source)
            packet = self.packet(case)
            proposal = CriteriaProposal.model_validate(slots[slot]["proposal"])
            target = ReviewedTarget(
                packet["question"],
                packet["scenario"],
                proposal.target,
                "criteria",
                digest(packet["policy"].encode()),
            )
            if proposal.scope_facts:
                premise = proposal.scope_facts[0]
                applies = Applicability(
                    premise.policy_quote, premise.fact, "Reviewed selecting premise"
                )
            else:
                applies = Applicability(
                    proposal.criteria[0].policy_quote, None, "Reviewed general criterion"
                )
            spans = tuple(item.policy_quote for item in proposal.criteria)
            result = check_criteria_scope(proposal, packet, target, applies, spans)
            if result.reason != reviewed[name]["reason"]:
                raise ValueError(f"criteria check did not reproduce for {case}")
            self.add(
                case,
                "R2",
                proposal.target.yes_means,
                "criteria",
                result.reason,
                path,
                {
                    "criteria": [criterion.model_dump() for criterion in proposal.criteria],
                    "limits": [limit.model_dump() for limit in proposal.limits],
                    "semantic_basis": "archived criteria and branch assessment",
                },
            )

        case = self._case_for(self.read("contract-formation-v2/inputs/d.json"))
        packet = self.packet(case)
        open_routes = ContractProposal.model_validate(slots["d"]["proposal"])
        saved = reviewed["youth_route_only"]
        policy_quote = open_routes.limits[0].policy_quote
        blocker = ExclusionProposal.model_validate(
            {
                "target": open_routes.target.model_dump(),
                "disposition": "excluded",
                "reason": "exclusion",
                "explanation": "These facts defeat the reviewed panel route.",
                "blocker": {
                    "requirement": policy_quote,
                    "policy_quote": policy_quote,
                    "fact": {"field": "scenario", "quote": "My 14 year old son"},
                    "materiality": "The age limit applies to the panel route.",
                },
                "limits": [],
            }
        )
        target = ReviewedTarget(
            packet["question"],
            packet["scenario"],
            blocker.target,
            "overall_outcome",
            digest(packet["policy"].encode()),
        )
        check = check_exclusion_scope(
            [blocker],
            packet,
            ExclusionScope(
                target,
                tuple(_threshold(row["condition"]) for row in saved["blockers"]),
                ("support_panel", "youth_inclusion", "mentoring"),
            ),
        )
        if (
            check.reason != saved["reason"]
            or check.overall_exclusion
            or binding_errors(open_routes, packet)
        ):
            raise ValueError("original youth case did not preserve the scoped route result")
        self.add(
            case,
            "R2",
            open_routes.target.yes_means,
            "qualified",
            check.reason,
            path,
            {
                "overall_answer": "unresolved",
                "blocked_routes": check.blocked_routes,
                "open_routes": check.open_routes,
                "conditions": [route.model_dump() for route in open_routes.routes],
                "answer_text": open_routes.explanation,
                "semantic_basis": "archived route and numeric age assessment",
            },
        )

    def _case_for(self, public: dict[str, Any]) -> str:
        matches = [
            case
            for case, packet in self.cases.items()
            if all(packet[key] == public[key] for key in ("question", "scenario"))
            and self.policies[packet["url"]] == public["policy"]
        ]
        if len(matches) != 1:
            raise ValueError("scope control did not match a unique unmodified case")
        return matches[0]


def _date_comparison(contract: dict[str, Any]) -> dict[str, Any] | None:
    """Recompute the explicit before-date in a reviewed month-only fact."""
    months = {name: number for number, name in enumerate(calendar.month_name) if name}
    names = "|".join(months)
    if not contract["rule"]:
        return None
    clauses = " ".join(item["quote"] for item in contract["rule"]["evidence"])
    thresholds = re.findall(rf"\bbefore (\d{{1,2}}) ({names}) (\d{{4}})\b", clauses)
    facts = [
        fact
        for predicate, _, fact in contract["facts"].values()
        if predicate == "the car test preceded the cutoff" and fact and fact["source"] == "S"
    ]
    if len(thresholds) != 1 or len(facts) != 1:
        return None
    observations = re.findall(rf"\bdriving test in ({names}) (\d{{4}})\b", facts[0]["quote"])
    if len(observations) != 1:
        return None
    day, cutoff_month, cutoff_year = thresholds[0]
    fact_month, fact_year = observations[0]
    month, year = months[fact_month], int(fact_year)
    last = date(year, month, calendar.monthrange(year, month)[1])
    cutoff = date(int(cutoff_year), months[cutoff_month], int(day))
    return {
        "fact_span": facts[0]["quote"],
        "latest_reported_date": last.isoformat(),
        "operator": "<",
        "policy_cutoff": cutoff.isoformat(),
        "whole_reported_month_precedes_cutoff": last < cutoff,
        "scope": "reviewed driving-test date premise",
    }
