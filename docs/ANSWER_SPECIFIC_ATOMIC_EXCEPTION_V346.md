# Atomic source conditions and exception activation evidence (V3.4.6)

V3.4.6 is an additive successor to the V3.4.5 experimental exception arm. It does not rescore the V3.4.5 paired check and does not change the strict V3.4.4 or defeasible V3.4.5 validators.

The candidate-blind source-applicability authoring stage keeps the same place in the call graph but uses a new structured response. Ordinary prerequisites, exception activation predicates, exception overrides and other substantive conditions are separate fields. Each atomic condition receives a code-owned `condition_id`, `predicate_id` and `uncertainty_id`; each exception receives a code-owned `exception_id`. A source-defined exception with multiple conjuncts therefore produces multiple independently assessable activation predicates instead of one composite condition. Override predicates are represented separately from activation.

The final review is not allowed to retype those source facts. It independently checks the default and exception rules, then records scenario evidence for every code-owned activation predicate. The activation evidence vocabulary is:

- `predicate_specific_true`: the cited context bears on the exact activation predicate and establishes it;
- `predicate_specific_false`: the cited context bears on the exact predicate and contradicts it;
- `no_reported_activation`: no reported context bears on the activation predicate;
- `positive_partial_nonmatching`: related context exists but does not establish the exact source-defined predicate;
- `conflicting`: materially conflicting predicate-specific context remains.

Generic similarity is not activation. For example, ordinary learning or supervision does not establish membership in a separately named formal programme merely because both concern training. Related-but-nonmatching context remains visible, but it does not become positive activation evidence.

Activation predicates in each exception are conjunctive. Alternative qualifying programmes must not accidentally become an AND requirement: membership in the source-defined union can be one assessable category predicate, separate from the hours or activity predicate. Predicate descriptions and citations remain model-authored; semantic atomicity and the correct treatment of alternatives are not certified by structural validation.

For a conjunctive exception, one predicate-specific false condition makes the exception inactive; all predicate-specific true conditions establish activation; a mixture containing positive activation with unresolved predicates, or conflicting evidence, remains genuinely ambiguous. If every predicate has either no reported activation or only related-but-nonmatching context, the exception remains merely unreported for the narrow defeasible-materiality rule. Candidate uncertainty can share that treatment only through an independently supported one-to-one correspondence to one atomic source predicate with matching status and materiality.

Unknown override predicates are material only when the exception itself is activated or genuinely ambiguous. When the exception is unreported or affirmatively inactive, an unreported override cannot by itself defeat the ordinary/default rule. Once the exception is activated, an unknown answer-changing override remains blocking.

Unknown activation predicates are also nonblocking when a predicate-specific false conjunct has already made that same exception inactive. A candidate uncertainty linked to an exact atomic override shares the override's context-dependent materiality; an active exception does not lose its override uncertainty through that link. Interpretation-only gaps retain their original role and cannot borrow a source exception's relaxation.

Source requests reconstruct the fixed prompt and schema as well as validating hashes. Source and review schemas publish the citation domains, code-owned fact roles, exact exception IDs and predicate-key sets required by native validation. These constraints improve request clarity; they do not certify that an authored natural-language predicate is semantically atomic.

This protocol is still a fallible semantic review, not proof. Source citations, atomic identities and predicate-specific evidence constrain the review contract but do not establish policy truth. V3.4.6 should remain in development controls until the intended mechanism is exercised successfully on a small balanced set; no broader fan-out is justified by the preceding V3.4.5 result.
