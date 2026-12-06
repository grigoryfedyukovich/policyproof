"""Independently authored case families for the controlled interpretation benchmark."""

from datetime import date
from fractions import Fraction

from bench.portfolio_interpretation_benchmark import execute
from bench.roadmap_full_inputs import canonical, digest


def rule(source, result, *clauses):
    return {"source": source, "result": result, "when": [list(clause) for clause in clauses]}


def truth(value):
    return {True: "true", False: "false", None: "unknown"}[value]


def author_controls():
    public, expected, pairs = {}, {}, []

    def add(cid, family, scenario, question, target, negate, facts, sources, values, anchors, outcomes, answer):
        clauses, rules = outcomes
        if (facts.keys() != values.keys() or set(anchors) != {k for k, v in values.items() if v != "unknown"}
                or any(not terms or any(term not in scenario for term in terms) for terms in anchors.values())):
            raise ValueError(f"{cid}: incomplete authored fact evidence")
        public[cid] = {"scenario": scenario, "question": question, "policy": [
            {"id": key, "text": text} for key, text in clauses.items()
        ], "fact_vocabulary": facts, "target_vocabulary": sources}
        derived = execute(values, rules[target], negate)
        if derived["answer"] != answer:
            raise ValueError(f"{cid}: authored expectation and executable rules disagree")
        expected[cid] = {"family": family, "target": target, "negated": negate,
                         "facts": values.copy(), "fact_quote_anchors": anchors, "rules": rules[target], "derived": derived}

    def pair(a, b, changed):
        changed_answer = expected[a]["derived"]["answer"] != expected[b]["derived"]["answer"]
        differences = [key for key in public[a] if public[a][key] != public[b][key]]
        if differences != [changed]:
            raise ValueError(f"{a}, {b}: counterfactual must change only {changed}")
        pairs.append({"cases": [a, b], "changed": changed, "answer_changes": changed_answer})

    def freeze():
        anonymous = {name: "c-" + digest(canonical([name, packet]))[:24] for name, packet in public.items()}
        if len(set(anonymous.values())) != len(public):
            raise ValueError("controlled case identity collision")
        return ({anonymous[name]: packet for name, packet in public.items()},
                {"cases": {anonymous[name]: oracle | {"control_name": name} for name, oracle in expected.items()},
                 "counterfactuals": [item | {"cases": [anonymous[name] for name in item["cases"]]} for item in pairs]})

    return add, pair, freeze


def cases():
    add, pair, freeze = author_controls()
    fact_names = {"above_threshold": "The fraction of staff who signed is strictly above the threshold."}
    targets = {"duty": "The employer is required to negotiate.",
               "permission": "The employer is permitted to decline negotiation."}
    policy = {
        "A": "The employer must negotiate if strictly more than 40% of staff signed.",
        "B": "If 40% or fewer signed, the employer has no duty to negotiate under this policy.",
        "C": "The employer may decline negotiation if 40% or fewer signed.",
        "D": "If strictly more than 40% signed, the employer is forbidden to decline.",
    }
    rules = {"duty": [rule("A", "yes", ["above_threshold"]), rule("B", "no", ["!above_threshold"])],
             "permission": [rule("C", "yes", ["!above_threshold"]), rule("D", "no", ["above_threshold"])]}
    duty = "Is the employer required to negotiate?"
    for key, signed, size, question, target, negated, distractor, answer in (
        ("above", 21, 50, duty, "duty", False, "", "yes"),
        ("equal", 20, 50, duty, "duty", False, "", "no"),
        ("below", 19, 50, duty, "duty", False, "", "no"),
        ("missing", 21, None, duty, "duty", False, "", "abstain"),
        ("distractor", 21, 50, duty, "duty", False, " The building has 40 offices.", "yes"),
        ("negated", 21, 50, "Is the employer free of a duty to negotiate?", "duty", True, "", "no"),
        ("permission", 21, 50, "May the employer decline negotiation?", "permission", False, "", "no"),
    ):
        values = {"above_threshold": truth(None if size is None else Fraction(signed, size) > Fraction(2, 5))}
        scenario = f"{signed} staff signed." if size is None else f"{signed} of {size} staff signed."
        anchors = {} if size is None else {"above_threshold": [f"{signed} of {size} staff"]}
        add("negotiation-" + key, "negotiation", scenario + distractor, question,
            target, negated, fact_names, targets, values, anchors, (policy, rules), answer)
    for key in ("equal", "missing", "distractor", "negated", "permission"):
        pair("negotiation-above", "negotiation-" + key,
             "question" if key in {"negated", "permission"} else "scenario")

    fact_names = {"within_window": "The elapsed time since receipt is no more than the stated limit."}
    targets = {"route": "The policy provides a review-request route.",
               "timely": "A review request today is within the deadline.",
               "approval": "A review would succeed."}
    policy = {"A": "This policy provides a route to request a review.",
              "B": "A review request is timely if made no more than 14 days after receipt of the notice.",
              "C": "A request made more than 14 days after receipt is too late."}
    rules = {"route": [rule("A", "yes", [])],
             "timely": [rule("B", "yes", ["within_window"]), rule("C", "no", ["!within_window"])],
             "approval": []}
    for key, received, target, question, extra, answer in (
        ("early", "2025-06-02", "timely", "Is a review request today within the deadline?", "", "yes"),
        ("exact", "2025-06-01", "timely", "Is a review request today within the deadline?", "", "yes"),
        ("late", "2025-05-31", "timely", "Is a review request today within the deadline?", "", "no"),
        ("unknown", None, "timely", "Is a review request today within the deadline?", "", "abstain"),
        ("route", None, "route", "Does the policy offer a review route?", "", "yes"),
        ("approval", "2025-06-02", "approval", "Will the review succeed?", "", "abstain"),
        ("distractor", "2025-06-02", "timely", "Is a review request today within the deadline?",
         " The original application was filed on 2025-03-12.", "yes"),
    ):
        today = date(2025, 6, 15)
        values = {"within_window": truth(None if received is None else
                                        (today - date.fromisoformat(received)).days <= 14)}
        receipt = f"The notice was received on {received}." if received else "A notice was received."
        anchors = {"within_window": [str(today), received]} if received else {}
        add("review-" + key, "review", f"Today is {today}. {receipt}{extra}", question,
            target, False, fact_names, targets, values, anchors, (policy, rules), answer)
    for a, b, field in (("early", "exact", "scenario"), ("exact", "late", "scenario"),
                        ("early", "unknown", "scenario"), ("unknown", "route", "question"),
                        ("early", "approval", "question"), ("early", "distractor", "scenario")):
        pair("review-" + a, "review-" + b, field)

    fact_names = {"permit": "The applicant has a standard permit.",
                  "sponsor": "The applicant has a registered sponsor."}
    targets = {"standard": "The applicant can enter on the standard route.",
               "any_route": "The applicant can enter on at least one route."}
    policy = {
        "A": "A standard permit is sufficient to enter on the standard route.",
        "B": "Someone expressly without a standard permit cannot enter on the standard route.",
        "C": "A registered sponsor is sufficient to enter on the sponsored route.",
        "D": "The standard and sponsored routes are the only routes. An applicant with neither a standard permit nor a registered sponsor cannot enter.",
    }
    for key, permit, sponsor, target, closed, answer in (
        ("standard", False, None, "standard", True, "no"),
        ("overall-unknown", False, None, "any_route", True, "abstain"),
        ("sponsored", False, True, "any_route", True, "yes"),
        ("both-absent", False, False, "any_route", True, "no"),
        ("unlisted-routes", False, False, "any_route", False, "abstain"),
        ("permit", True, None, "any_route", True, "yes"),
        ("permit-unknown", None, None, "any_route", True, "abstain"),
    ):
        values = {"permit": truth(permit), "sponsor": truth(sponsor)}
        observed = {
            "permit": {True: "have a standard permit", False: "do not have a standard permit", None: ""}[permit],
            "sponsor": {True: "have a registered sponsor", False: "have no registered sponsor", None: ""}[sponsor],
        }
        scenario = "The applicant wants to enter." + "".join(f" They {text}." for text in observed.values() if text)
        anchors = {name: [text] for name, text in observed.items() if text}
        clauses = policy if closed else policy | {"D": "This excerpt does not give an exhaustive list of entry routes."}
        rules = {"standard": [rule("A", "yes", ["permit"]), rule("B", "no", ["!permit"])],
                 "any_route": [rule("A", "yes", ["permit"]), rule("C", "yes", ["sponsor"])]}
        if closed:
            rules["any_route"].append(rule("D", "no", ["!permit", "!sponsor"]))
        question = "Can the applicant enter on the standard route?" if target == "standard" else "Can the applicant enter by any route?"
        add("entry-" + key, "entry", scenario, question, target, False,
            fact_names, targets, values, anchors, (clauses, rules), answer)
    for a, b, field in (("standard", "overall-unknown", "question"), ("overall-unknown", "sponsored", "scenario"),
                        ("sponsored", "both-absent", "scenario"), ("both-absent", "unlisted-routes", "policy"),
                        ("permit", "permit-unknown", "scenario")):
        pair("entry-" + a, "entry-" + b, field)

    fact_names = {"receipt": "The buyer has the receipt.", "on_time": "The request is within 30 days.",
                  "used": "The item has been used."}
    targets = {"eligibility": "The buyer qualifies for the refund."}
    policy = {"A": "A buyer with a receipt who requests a refund within 30 days qualifies unless the item has been used.",
              "B": "A missing receipt, a request after 30 days, or use of the item each independently disqualifies the buyer."}
    rules = {"eligibility": [rule("A", "yes", ["receipt", "on_time", "!used"]),
                             rule("B", "no", ["!receipt"], ["!on_time"], ["used"])]}
    question = "Does the buyer qualify for a refund?"
    for key, receipt, days, used, extra, answer in (
        ("all", True, 12, False, "", "yes"),
        ("receipt-missing", None, 12, False, "", "abstain"),
        ("receipt-absent", False, 12, False, "", "no"),
        ("exception", True, 12, True, "", "no"),
        ("exception-unknown", True, 12, None, "", "abstain"),
        ("late-even-if-unknown", None, 31, None, "", "no"),
        ("distractor", True, 12, False, " The box was blue.", "yes"),
    ):
        values = {"receipt": truth(receipt), "on_time": truth(days <= 30), "used": truth(used)}
        receipt_text = {True: "They have the receipt.", False: "They do not have the receipt.", None: ""}[receipt]
        used_text = {True: "The item was used.", False: "The item was unused.", None: ""}[used]
        period = f"{days} days after purchase"
        scenario = " ".join(part for part in (f"The buyer requested a refund {period}.", receipt_text, used_text) if part)
        anchors = {"on_time": [period]} | {
            k: [v.rstrip(".")] for k, v in (("receipt", receipt_text), ("used", used_text)) if v
        }
        add("refund-" + key, "refund", scenario + extra, question, "eligibility", False,
            fact_names, targets, values, anchors, (policy, rules), answer)
    for key in ("receipt-missing", "receipt-absent", "exception", "exception-unknown", "distractor"):
        pair("refund-all", "refund-" + key, "scenario")
    return freeze()
