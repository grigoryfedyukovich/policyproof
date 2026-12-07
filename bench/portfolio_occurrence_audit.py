"""Measure source-reference bindability on saved captures without scoring answers."""

import argparse
from collections import Counter
from itertools import chain
from pathlib import Path

from pydantic import ValidationError

from bench.portfolio_interpretation_trial import Grade, collect
from bench.portfolio_occurrence_binding import BindingError, QuoteRef, SourceCatalogue, _key
from bench.portfolio_question_interpreter import Comparison, Proposal, _locations, build_packet
from bench.roadmap_full_inputs import canonical, digest, read, seal


def _proposal_refs(proposal):
    return chain.from_iterable([
        [fact.threshold for fact in proposal.facts.values() if isinstance(fact, Comparison)],
        *(rule.source for rule in proposal.rules),
        proposal.exhaustive.source if proposal.exhaustive is not None else [],
    ])


def _rebind(catalogue, references, citations):
    states = []
    for ref in references:
        try:
            old = _locations(catalogue.packet, ref)
        except ValueError:
            try:
                catalogue.bind(QuoteRef(source=ref.source, quote=ref.quote))
            except BindingError as error:
                state = error.reason
            else:
                state = "recovered_by_unique_exact_quote"
        else:
            # Existing valid references retain their declared occurrence. Only
            # legacy citations that failed binding get the quote-only diagnostic.
            _, bound = catalogue.bind(QuoteRef(source=ref.source, quote=ref.quote, occurrence=_key(ref.first)))
            if bound != old:
                raise ValueError("explicit occurrence did not preserve the frozen source location")
            state = "already_bound"
        states.append(state)
        citations[state] += 1
    if not states:
        return "no_source_citations"
    if set(states) == {"already_bound"}:
        return "all_source_citations_already_bound"
    if set(states) <= {"already_bound", "recovered_by_unique_exact_quote"}:
        return "all_source_citations_bound_after_repair"
    return "source_citations_still_unbound"


def audit(archive, out):
    paths = ("registration.json", "runtime.json", "terminal-answers.json", "evaluator/assessment-key.json",
             "evaluator/results.json")
    hashes = {name: digest((archive / name).read_bytes()) for name in paths}
    registration, public, terminal, key, original = (read(archive / name) for name in paths)
    if (registration["stage"] != "m2" or digest(canonical(public)) != registration["public_sha256"]
            or public.keys() != terminal.keys() or public.keys() != original["cases"].keys()):
        raise ValueError("expected the complete frozen M2 enrollment")
    packets = {cid: SourceCatalogue(build_packet(row["inputs"], row["baseline"])) for cid, row in public.items()}
    interpretations = collect(archive, "interpretation")
    if interpretations.keys() != public.keys():
        raise ValueError("proposal capture and case enrollment differ")

    proposal_states, proposal_citations, original_occurrence_failures = Counter(), Counter(), Counter()
    for cid, (state, raw) in interpretations.items():
        if state == "present":
            try:
                proposal = Proposal.model_validate(raw)
            except ValidationError:
                state = "legacy_schema_invalid"
            else:
                state = _rebind(packets[cid], _proposal_refs(proposal), proposal_citations)
        proposal_states[state] += 1
        if terminal[cid].get("reason") == "quote does not identify the specified source occurrence":
            original_occurrence_failures[state] += 1

    grade_states, grade_citations = Counter(), Counter()
    case_readers, grade_cases = 0, set()
    for role, aliases in key.items():
        captures = collect(archive, role)
        if aliases.keys() != captures.keys():
            raise ValueError("assessor capture and registered requests differ")
        for cid, (state, raw) in captures.items():
            grade_cases.add(cid)
            case_readers += 1
            for alias in set(aliases[cid].values()):
                if state != "present":
                    grade_states[state] += 1
                    continue
                try:
                    grade = Grade.model_validate(raw.get(alias) if isinstance(raw, dict) else None)
                except ValidationError:
                    grade_states["legacy_schema_invalid"] += 1
                    continue
                grade_states[_rebind(packets[cid], grade.evidence, grade_citations)] += 1

    result = {
        "schema": "policyproof.archived-occurrence-bindability.v1",
        "input_sha256": hashes,
        "scope": "Checks exact cited-source text and occurrence coordinates in frozen first replies. "
                 "Does not evaluate other validation, derived answers, or assessor judgments.",
        "interpretation_enrollment": len(public),
        "interpretation_cases": proposal_states,
        "interpretation_citations": proposal_citations,
        "original_occurrence_failure_cases": original_occurrence_failures,
        "assessment_enrolled_cases": len(grade_cases),
        "assessment_case_readers": case_readers,
        "assessment_unique_grades": grade_states,
        "assessment_citations": grade_citations,
    }
    if any(digest((archive / name).read_bytes()) != stored for name, stored in hashes.items()):
        raise ValueError("source study changed during the citation audit")
    seal(out, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(canonical(audit(args.archive, args.out)).decode())


if __name__ == "__main__":
    main()
