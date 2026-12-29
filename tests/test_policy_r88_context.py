"""Synthetic controls for the offline R8.8 context evaluator."""

import unittest

from bench.policy_disagreement import r88_context as ctx

FIELDS = ctx.FIELDS


def profile(**values):
    unknown = set(values) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown fields: {unknown}")
    return tuple(values.get(field, False) for field in FIELDS)


def candidate_for(policy):
    return {row: bool(policy(dict(zip(FIELDS, row, strict=True)))) for row in ctx.PROFILES}


def condition(quote, **terms):
    return ctx.Condition(quote, tuple(terms.items()))


def reading(name, grants=(), barriers=(), *, gc=True, bc=True):
    return ctx.Reading(name, tuple(grants), tuple(barriers), gc, bc)


class ContextAuditTests(unittest.TestCase):
    def test_independent_owner_read_survives_member_restriction(self):
        source = (
            "Members read. Restricted files block the member grant. "
            "Owners have an independent read grant."
        )
        member = ctx.Grant("member", condition("Members read.", member=True, edit=False))
        owner = ctx.Grant(
            "owner", condition("Owners have an independent read grant.", owner=True, edit=False)
        )
        barrier = ctx.Barrier(
            "local",
            condition("Restricted files block the member grant.", restricted=True),
            scope=("member",),
        )
        r = reading("owner-and-member", [member, owner], [barrier])
        candidate = candidate_for(
            lambda x: not x["edit"] and (x["owner"] or (x["member"] and not x["restricted"]))
        )
        flags = (profile(owner=True, member=True, restricted=True),)
        result = ctx.audit(source, (r,), candidate, flags)
        self.assertEqual(result.status, "explained")
        self.assertEqual(result.flagged_profiles[0].surviving, ("owner",))
        self.assertEqual(result.flagged_profiles[0].active_barriers, ("local",))
        self.assertEqual(result.undecided_counts, ((r.name, 0),))
        no_owner = reading("without-owner", [member], [barrier])
        self.assertEqual(
            ctx.audit(source.split(" Owners")[0], (no_owner,), candidate, flags).status, "conflict"
        )

    def test_approval_only_clears_one_barrier(self):
        source = (
            "Members edit. Restricted edits require approval. "
            "Temporary approval clears this requirement. Suspension blocks all access."
        )
        r = reading(
            "approval-clearance",
            [
                ctx.Grant("member-edit", condition("Members edit.", member=True, edit=True)),
            ],
            [
                ctx.Barrier(
                    "restricted-edit",
                    condition("Restricted edits require approval.", restricted=True, edit=True),
                    clearances=(
                        condition("Temporary approval clears this requirement.", approved=True),
                    ),
                ),
                ctx.Barrier(
                    "suspension", condition("Suspension blocks all access.", suspended=True)
                ),
            ],
        )
        candidate = candidate_for(
            lambda x: (
                x["member"]
                and x["edit"]
                and not x["suspended"]
                and (not x["restricted"] or x["approved"])
            )
        )
        flag = profile(member=True, edit=True, restricted=True, approved=True)
        result = ctx.audit(source, (r,), candidate, (flag,))
        self.assertEqual(result.status, "explained")
        self.assertEqual(result.flagged_profiles[0].cleared_barriers, ("restricted-edit",))
        for key in (
            profile(approved=True, restricted=True, edit=True),
            profile(member=True, approved=True, restricted=True, edit=True, suspended=True),
        ):
            bad = candidate.copy()
            bad[key] = True
            check = ctx.audit(source, (r,), bad, (key,))
            self.assertEqual(check.status, "conflict")
            self.assertFalse(check.flagged_profiles[0].required)

    def test_unrelated_suspension_does_not_block_read(self):
        source = "Members read. Members edit. Suspended edits are blocked."
        r = reading(
            "edit-suspension",
            [
                ctx.Grant("read", condition("Members read", member=True, edit=False)),
                ctx.Grant("edit", condition("Members edit", member=True, edit=True)),
            ],
            [
                ctx.Barrier(
                    "suspended-edit",
                    condition("Suspended edits are blocked", suspended=True, edit=True),
                    scope=("edit",),
                )
            ],
        )
        candidate = candidate_for(lambda x: x["member"] and not (x["edit"] and x["suspended"]))
        self.assertEqual(ctx.audit(source, (r,), candidate).status, "consistent")
        self.assertTrue(candidate[profile(member=True, suspended=True)])
        self.assertFalse(candidate[profile(member=True, suspended=True, edit=True)])

    def test_local_and_global_barriers_have_distinct_scope(self):
        source = "Members may act. Owners may act. A restriction applies."
        grants = [
            ctx.Grant("member", condition("Members may act.", member=True)),
            ctx.Grant("owner", condition("Owners may act.", owner=True)),
        ]
        when = condition("A restriction applies.", restricted=True)
        local = reading("local", grants, [ctx.Barrier("r", when, scope=("member",))])
        global_ = reading("global", grants, [ctx.Barrier("r", when)])
        candidate = candidate_for(lambda x: x["owner"] or (x["member"] and not x["restricted"]))
        flagged = (profile(owner=True, restricted=True),)
        self.assertEqual(ctx.audit(source, (local,), candidate, flagged).status, "explained")
        self.assertEqual(ctx.audit(source, (global_,), candidate, flagged).status, "conflict")
        result = ctx.audit(source, (local, global_), candidate, flagged)
        self.assertEqual(result.status, "review")
        self.assertEqual(result.compatible_readings, ("local",))

    def test_complete_deny_evidence_and_incomplete_grant_evidence(self):
        source = "A restrictive condition applies."
        deny = reading(
            "complete-deny",
            barriers=[
                ctx.Barrier("closed", condition("A restrictive condition applies", member=False))
            ],
        )
        deny_audit = ctx.audit(source, (deny,), candidate_for(lambda x: False))
        self.assertEqual(deny_audit.status, "consistent")
        self.assertEqual(deny_audit.undecided_counts, (("complete-deny", 0),))

        incomplete = reading(
            "unknown-grants",
            barriers=[
                ctx.Barrier(
                    "some-barrier", condition("A restrictive condition applies", member=True)
                )
            ],
            gc=False,
            bc=True,
        )
        unknown = ctx.audit(source, (incomplete,), candidate_for(lambda x: False))
        self.assertEqual(unknown.status, "consistent")
        self.assertEqual(unknown.undecided_counts, (("unknown-grants", 32),))

    def test_missing_barriers_do_not_prove_a_flagged_allow(self):
        source = "Members receive a grant."
        r = reading(
            "unknown-barriers",
            [ctx.Grant("member", condition("receive a grant", member=True))],
            gc=True,
            bc=False,
        )
        flagged = profile(member=True)
        audit = ctx.audit(source, (r,), candidate_for(lambda x: x["member"]), (flagged,))
        self.assertEqual(audit.status, "review")
        self.assertIsNone(audit.flagged_profiles[0].required)
        self.assertEqual(audit.undecided_counts, (("unknown-barriers", 32),))

    def test_no_pointwise_mixing_across_conflicting_readings(self):
        source = "Members may act. Owners may act."
        member = reading(
            "member-reading", [ctx.Grant("member", condition("Members may act", member=True))]
        )
        owner = reading(
            "owner-reading", [ctx.Grant("owner", condition("Owners may act", owner=True))]
        )
        candidate = candidate_for(lambda x: x["member"] or x["owner"])
        audit = ctx.audit(source, (member, owner), candidate)
        self.assertEqual(audit.status, "conflict")
        self.assertEqual(audit.compatible_readings, ())
        self.assertEqual(
            {w.reading for w in audit.contradictions}, {"member-reading", "owner-reading"}
        )

    def test_spurious_allowance_and_spurious_denial_witnesses(self):
        source = "All and only members receive access."
        r = reading(
            "member-policy", [ctx.Grant("member", condition("members receive access", member=True))]
        )
        allowed_nonmember, denied_member = profile(), profile(member=True)
        candidate = candidate_for(lambda x: x["member"])
        candidate[allowed_nonmember] = True
        candidate[denied_member] = False
        audit = ctx.audit(source, (r,), candidate, (allowed_nonmember,))
        self.assertEqual(audit.status, "conflict")
        by_profile = {w.profile: w for w in audit.contradictions}
        self.assertFalse(by_profile[allowed_nonmember].required)
        self.assertTrue(by_profile[denied_member].required)
        self.assertEqual(audit.flagged_profiles[0].profile, allowed_nonmember)

    def test_citations_must_be_unique_nonempty_literal_source_text(self):
        with self.assertRaisesRegex(ValueError, "exactly once"):
            ctx.audit(
                "Same clause. Same clause.",
                (reading("dup", [ctx.Grant("g", condition("Same clause."))]),),
                candidate_for(lambda x: False),
            )
        with self.assertRaisesRegex(ValueError, "exactly once"):
            ctx.audit(
                "A clause.",
                (reading("missing", [ctx.Grant("g", condition("not here"))]),),
                candidate_for(lambda x: False),
            )
        with self.assertRaisesRegex(ValueError, "missing literal source quote"):
            ctx.audit(
                "A clause.",
                (reading("blank", [ctx.Grant("g", condition("  "))]),),
                candidate_for(lambda x: False),
            )

    def test_wrong_inputs_are_rejected(self):
        source = "A source clause."
        r = reading("valid", [ctx.Grant("g", condition("A source clause."))])
        candidate = candidate_for(lambda x: False)
        with self.assertRaisesRegex(ValueError, "missing source"):
            ctx.audit("  ", (r,), candidate)
        with self.assertRaisesRegex(ValueError, "distinct source readings"):
            ctx.audit(source, (r, r), candidate)
        with self.assertRaisesRegex(ValueError, "all 64"):
            ctx.audit(source, (r,), {profile(): False})
        with self.assertRaisesRegex(ValueError, "all 64"):
            bad = candidate.copy()
            bad[profile(member=True)] = 1
            ctx.audit(source, (r,), bad)
        with self.assertRaisesRegex(ValueError, "complete allowed profile"):
            ctx.audit(source, (r,), candidate, (profile(),))
        with self.assertRaisesRegex(ValueError, "unknown field"):
            condition("A source clause.", stranger=True).validate(source)
        with self.assertRaisesRegex(ValueError, "invalid local scope"):
            invalid = reading(
                "bad-scope",
                [ctx.Grant("g", condition("A source clause."))],
                [ctx.Barrier("b", condition("A source clause."), scope=("absent",))],
            )
            ctx.audit(source, (invalid,), candidate)


if __name__ == "__main__":
    unittest.main()
