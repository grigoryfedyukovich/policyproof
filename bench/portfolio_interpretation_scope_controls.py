"""Separate authored controls for scope and explicit exclusion under the v2 contract."""

from bench.portfolio_interpretation_cases import author_controls, rule, truth


def observed(values, wording, distractor=""):
    facts, anchors, lines = {}, {}, []
    for name, value in values.items():
        facts[name] = truth(value)
        if value is not None:
            claim = wording[name][value]
            anchors[name] = [claim]
            lines.append(claim + ".")
    return " ".join(lines) + distractor, facts, anchors


def cases():
    add, pair, freeze = author_controls()

    facts = {"staff": "The visitor has current staff credentials.",
             "invitation": "The visitor has a curator's invitation."}
    targets = {"staff_door": "The visitor can use the staff entrance.",
               "admission": "The visitor can enter the archive through some approved route."}
    wording = {"staff": {True: "The visitor has current staff credentials",
                         False: "The visitor does not have staff credentials"},
               "invitation": {True: "The visitor has a curator's invitation",
                              False: "The visitor does not have a curator's invitation"}}
    policy = {
        "A": "Current staff credentials allow a visitor to enter the archive through the staff entrance.",
        "B": "The staff entrance refuses visitors without current staff credentials.",
        "C": "A curator's invitation allows a visitor to enter the archive through the guest desk.",
        "D": "The staff entrance and guest desk are the only approved routes. Visitors with neither staff credentials nor a curator's invitation cannot enter the archive.",
    }
    for key, staff, invitation, target, closed, extra, answer in (
        ("staff-no", False, True, "staff_door", True, "", "no"),
        ("guest-yes", False, True, "admission", True, "", "yes"),
        ("invitation-unknown", False, None, "admission", True, "", "abstain"),
        ("closed-no", False, False, "admission", True, "", "no"),
        ("open-unknown", False, False, "admission", False, "", "abstain"),
        ("guest-distractor", False, True, "admission", True, " The visitor arrived by bicycle.", "yes"),
    ):
        scenario, values, anchors = observed({"staff": staff, "invitation": invitation}, wording, extra)
        clauses = policy if closed else policy | {"D": "The routes described in this excerpt do not exhaust the archive's entry options."}
        rules = {"staff_door": [rule("A", "yes", ["staff"]), rule("B", "no", ["!staff"])],
                 "admission": [rule("A", "yes", ["staff"]), rule("C", "yes", ["invitation"])]}
        if closed:
            rules["admission"].append(rule("D", "no", ["!staff", "!invitation"]))
        question = ("Can the visitor enter through the staff entrance?" if target == "staff_door"
                    else "Can the visitor enter the archive through any approved route?")
        add("archive-" + key, "archive_admission", scenario, question, target, False,
            facts, targets, values, anchors, (clauses, rules), answer)
    for a, b, field in (("staff-no", "guest-yes", "question"), ("guest-yes", "invitation-unknown", "scenario"),
                        ("invitation-unknown", "closed-no", "scenario"), ("closed-no", "open-unknown", "policy"),
                        ("guest-yes", "guest-distractor", "scenario")):
        pair("archive-" + a, "archive-" + b, field)

    facts = {"labeled": "The parcel has a standard-route label.",
             "sealed": "The parcel has a specialist seal.",
             "leaking": "The parcel is leaking."}
    targets = {"ordinary": "The carrier may accept the parcel on the standard route.",
               "acceptance": "The carrier may accept the parcel on some route."}
    wording = {"labeled": {True: "The parcel has a standard-route label",
                           False: "The parcel has no standard-route label"},
               "sealed": {True: "The parcel has a specialist seal", False: "The parcel has no specialist seal"},
               "leaking": {True: "The parcel is leaking", False: "The parcel is not leaking"}}
    policy = {
        "A": "A labeled parcel that is not leaking may be accepted on the standard route.",
        "B": "Parcels without the standard-route label cannot use the standard route.",
        "C": "A parcel with a specialist seal that is not leaking may be accepted on the specialist route.",
        "D": "A leaking parcel cannot be accepted by the carrier on any route.",
    }
    rules = {"ordinary": [rule("A", "yes", ["labeled", "!leaking"]), rule("B", "no", ["!labeled"]),
                          rule("D", "no", ["leaking"])],
             "acceptance": [rule("A", "yes", ["labeled", "!leaking"]), rule("C", "yes", ["sealed", "!leaking"]),
                            rule("D", "no", ["leaking"])]}
    for key, labeled, sealed, leaking, target, answer in (
        ("global-veto", True, True, True, "acceptance", "no"),
        ("global-clear", True, True, False, "acceptance", "yes"),
        ("veto-unknown", True, True, None, "acceptance", "abstain"),
        ("specialist-yes", False, True, False, "acceptance", "yes"),
        ("standard-no", False, True, False, "ordinary", "no"),
        ("specialist-unknown", False, None, False, "acceptance", "abstain"),
    ):
        scenario, values, anchors = observed({"labeled": labeled, "sealed": sealed, "leaking": leaking}, wording)
        question = ("Can the carrier accept the parcel on the standard route?" if target == "ordinary"
                    else "Can the carrier accept the parcel on any route?")
        add("carrier-" + key, "carrier_routing", scenario, question, target, False,
            facts, targets, values, anchors, (policy, rules), answer)
    for a, b, field in (("global-veto", "global-clear", "scenario"), ("global-clear", "veto-unknown", "scenario"),
                        ("global-clear", "specialist-yes", "scenario"), ("specialist-yes", "standard-no", "question"),
                        ("specialist-yes", "specialist-unknown", "scenario")):
        pair("carrier-" + a, "carrier-" + b, field)

    facts = {"enrolled": "The applicant is enrolled.",
             "committee": "The applicant serves on the committee.",
             "nomination": "The applicant has an external nomination."}
    targets = {"standard_award": "The applicant qualifies for the regular fellowship.",
               "any_award": "The applicant qualifies for at least one fellowship in this program."}
    wording = {"enrolled": {True: "The applicant is enrolled", False: "The applicant is not enrolled"},
               "committee": {True: "The applicant serves on the committee",
                             False: "The applicant does not serve on the committee"},
               "nomination": {True: "The applicant has an external nomination",
                              False: "The applicant does not have an external nomination"}}
    policy = {
        "A": "An enrolled applicant may receive the regular fellowship if they do not serve on the committee.",
        "B": "Applicants who are not enrolled or who serve on the committee cannot receive the regular fellowship.",
        "C": "External nomination qualifies an applicant for the partner fellowship. Enrollment and committee membership do not restrict this fellowship.",
        "D": "The regular and partner fellowships are the only options. An applicant without an external nomination who is either not enrolled or on the committee cannot receive either fellowship.",
    }
    rules = {"standard_award": [rule("A", "yes", ["enrolled", "!committee"]),
                                rule("B", "no", ["!enrolled"], ["committee"])],
             "any_award": [rule("A", "yes", ["enrolled", "!committee"]), rule("C", "yes", ["nomination"]),
                           rule("D", "no", ["!nomination", "!enrolled"], ["!nomination", "committee"])]}
    for key, enrolled, committee, nomination, target, negated, answer in (
        ("regular-no", True, True, True, "standard_award", False, "no"),
        ("partner-yes", True, True, True, "any_award", False, "yes"),
        ("negated-no", True, True, True, "any_award", True, "no"),
        ("committee-unknown", True, None, True, "any_award", False, "yes"),
        ("all-excluded", True, True, False, "any_award", False, "no"),
        ("regular-yes", True, False, False, "any_award", False, "yes"),
    ):
        scenario, values, anchors = observed({"enrolled": enrolled, "committee": committee, "nomination": nomination},
                                             wording)
        if target == "standard_award":
            question = "Does the applicant qualify for the regular fellowship?"
        elif negated:
            question = "Does the applicant qualify for no fellowship at all?"
        else:
            question = "Does the applicant qualify for any fellowship?"
        add("fellowship-" + key, "fellowship_program", scenario, question, target, negated,
            facts, targets, values, anchors, (policy, rules), answer)
    for a, b, field in (("regular-no", "partner-yes", "question"), ("partner-yes", "negated-no", "question"),
                        ("partner-yes", "committee-unknown", "scenario"), ("partner-yes", "all-excluded", "scenario"),
                        ("all-excluded", "regular-yes", "scenario")):
        pair("fellowship-" + a, "fellowship-" + b, field)

    facts = {"evening": "The visitor arrives during the evening.",
             "appointment": "The visitor has a confirmed appointment for the visit."}
    targets = {"visit": "The visitor can enter the center now through the applicable route.",
               "evening_route": "The policy provides an evening entry route."}
    wording = {"evening": {True: "The visitor arrives in the evening", False: "The visitor arrives in the daytime"},
               "appointment": {True: "The visitor has a confirmed appointment for this visit",
                               False: "The visitor has no appointment for this visit"}}
    policy = {
        "A": "Daytime walk-up admission is open to everyone.",
        "B": "The center offers an appointment route for evening entry.",
        "C": "A visitor with a confirmed appointment may enter the center during the evening.",
        "D": "During the evening the center does not admit visitors without a confirmed appointment through any route.",
    }
    rules = {"visit": [rule("A", "yes", ["!evening"]), rule("C", "yes", ["evening", "appointment"]),
                       rule("D", "no", ["evening", "!appointment"])],
             "evening_route": [rule("B", "yes", [])]}
    for key, evening, appointment, target, answer in (
        ("evening-yes", True, True, "visit", "yes"),
        ("evening-no", True, False, "visit", "no"),
        ("evening-unknown", True, None, "visit", "abstain"),
        ("route-exists", True, None, "evening_route", "yes"),
        ("daytime-unknown", False, None, "visit", "yes"),
        ("daytime-no-appointment", False, False, "visit", "yes"),
    ):
        scenario, values, anchors = observed({"evening": evening, "appointment": appointment}, wording)
        question = "Does the center offer any evening entry route?" if target == "evening_route" else "Can the visitor enter the center now?"
        add("center-" + key, "center_appointment", scenario, question, target, False,
            facts, targets, values, anchors, (policy, rules), answer)
    for a, b, field in (("evening-yes", "evening-no", "scenario"), ("evening-no", "evening-unknown", "scenario"),
                        ("evening-unknown", "route-exists", "question"), ("evening-unknown", "daytime-unknown", "scenario"),
                        ("daytime-unknown", "daytime-no-appointment", "scenario")):
        pair("center-" + a, "center-" + b, field)

    return freeze()
