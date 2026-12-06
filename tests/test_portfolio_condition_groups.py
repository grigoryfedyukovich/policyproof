from bench.portfolio_condition_groups import groups


def test_all_and_alternative_lists_preserve_distinct_lead_ins_and_source_ids():
    policy = {
        "u001": "<h2>Property</h2>",
        "u002": "<p>You must own the property both:</p>",
        "u003": "<li>before the road opened</li>",
        "u004": "<li>when you apply</li>",
        "u005": "<p>Show 1 of the following:</p>",
        "u006": "<li>a freehold</li>",
        "u007": "<li>a leasehold unless expired</li>",
        "u008": "<p>If you do not own the property, see the other route.</p>",
    }
    assert groups(policy) == [
        {"heading_ids": ["u001"], "lead_in_id": "u002", "member_ids": ["u003", "u004"], "list_cue": "all"},
        {"heading_ids": ["u001"], "lead_in_id": "u005", "member_ids": ["u006", "u007"], "list_cue": "any",
         "exception_wording_ids": ["u007"], "adjacent_conditional_id": "u008"},
    ]


def test_heading_boundaries_and_examples_do_not_inherit_an_unrelated_lead_in():
    policy = {
        "u994": "<h2>Ordinary entry</h2>",
        "u995": "<p>You need both:</p>",
        "u996": "<h2>Other routes</h2>",
        "u997": "<li>a ticket</li>",
        "u998": "<p>For example:</p>",
        "u999": "<li>a badge</li>",
        "u1000": "<li>an invite</li>",
        "u1001": "<h3>Exceptions</h3>",
        "u1002": "<p>Entry is barred unless requested in advance.</p>",
    }
    assert groups(policy) == [
        {"heading_ids": ["u996"], "member_ids": ["u997"], "list_cue": "unspecified"},
        {"heading_ids": ["u996"], "lead_in_id": "u998", "member_ids": ["u999", "u1000"], "list_cue": "examples"},
        {"heading_ids": ["u996", "u1001"], "member_ids": ["u1002"], "exception_wording_ids": ["u1002"]},
    ]
