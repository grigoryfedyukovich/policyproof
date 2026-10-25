"""Real paired orchestration with deterministic model doubles, not accuracy data."""

import json
import os
import subprocess
import sys
import zipfile

import pytest
from app.dsl.ast import Expr
from app.llm.provider import ProviderResult

from bench import paired_decision as paired

POLICY = (
    "If certified, you may enter the archive. If not certified, you must not enter the archive."
)
QUESTION = "May I enter the archive?"


def citation(text, quote=None):
    quote = quote or text
    start = text.index(quote)
    return {"start": start, "end": start + len(quote), "quote": quote}


def symbol(sid, kind="fact"):
    return {
        "symbol_id": sid,
        "kind": kind,
        "description": sid,
        "actor": "applicant",
        "object": "archive",
    }


class RoutingProvider:
    provider_name = "test-double"
    model_name = "deterministic-control"

    def __init__(self):
        self.calls = []

    def generate(self, *, schema, system_prompt, payload, max_output_tokens):
        self.calls.append((schema.__name__, payload, max_output_tokens))
        name = schema.__name__
        if name == "AtomListEnvelope":
            raw = {
                "atoms": [
                    {
                        "kind": "action",
                        "condition": {"label": "certified", "polarity": polarity},
                        "action": {"label": "enter archive", "modality": modality},
                        "relation": relation,
                        "source_quote": quote,
                    }
                    for polarity, modality, relation, quote in [
                        ("positive", "may", "enables", POLICY.split(". ")[0] + "."),
                        (
                            "negative",
                            "must_not",
                            "prohibits",
                            "If not certified, you must not enter the archive.",
                        ),
                    ]
                ]
            }
        elif name == paired.SCHEMAS["goal"].__name__:
            raw = {
                "symbols": [symbol("may_enter", "permission")],
                "query": Expr.ref("may_enter").model_dump(),
                "question_evidence": [citation(payload["question"])],
                "interpretation": "Permission to enter the archive.",
            }
        elif name == paired.SCHEMAS["policy"].__name__:
            raw = {
                "symbols": [symbol("certified")],
                "rules": [
                    {
                        "rule_id": "grant",
                        "relation": "sufficient",
                        "condition": Expr.ref("certified").model_dump(),
                        "head": Expr.ref("may_enter").model_dump(),
                        "evidence": [citation(POLICY, POLICY.split(". ")[0] + ".")],
                        "interpretation": "Certified grant.",
                    },
                    {
                        "rule_id": "ban",
                        "relation": "sufficient",
                        "condition": Expr(op="not", arg=Expr.ref("certified")).model_dump(),
                        "head": Expr(op="not", arg=Expr.ref("may_enter")).model_dump(),
                        "evidence": [
                            citation(POLICY, "If not certified, you must not enter the archive.")
                        ],
                        "interpretation": "Uncertified prohibition.",
                    },
                ],
            }
        elif name == paired.SCHEMAS["scenario"].__name__:
            assertion = Expr.ref("certified")
            if "not" in payload["scenario"]:
                assertion = Expr(op="not", arg=assertion)
            raw = {
                "observations": [
                    {
                        "assertion": assertion.model_dump(),
                        "evidence": [citation(payload["scenario"])],
                        "interpretation": "Explicit certification status.",
                    }
                ]
            }
        else:
            raw = {
                k: payload[k] for k in ("translator_id", "policy_model_id", "policy_semantic_hash")
            }
            raw["schema_version"] = "0.2"
            if name == "_BenchPremiseEnvelope":
                sid = next(
                    s["symbol_id"]
                    for s in payload["policy_vocabulary"]["symbols"]
                    if s["symbol_id"].startswith("has_")
                )
                assertion = Expr.ref(sid)
                if "not" in payload["scenario"]:
                    assertion = Expr(op="not", arg=assertion)
                raw["premise"] = assertion.model_dump()
            else:
                assert name == "_BenchQuestionEnvelope"
                sid = next(s for s in payload["outcome_candidates"] if s.startswith("may_"))
                raw.update(
                    conclusion=Expr.ref(sid).model_dump(),
                    question_kind="YES_NO_PERMISSION",
                    matched=True,
                )
        return ProviderResult(
            parsed=schema.model_validate(raw),
            provider=self.provider_name,
            model_name=self.model_name,
            usage={"input_tokens": 11, "output_tokens": 7},
            metadata={"cache_hit": False},
        )


@pytest.fixture
def run(tmp_path):
    base = tmp_path / "corpus"
    base.mkdir()
    paired.write(
        base / "dev.json",
        [
            {
                "id": "example-a",
                "url": "policy",
                "scenario": "I am certified.",
                "question": QUESTION,
                "answers": [["yes", []]],
                "not_answerable": False,
            },
            {
                "id": "example-b",
                "url": "policy",
                "scenario": "I am not certified.",
                "question": QUESTION,
                "answers": [["no", []]],
                "not_answerable": False,
            },
        ],
    )
    paired.write(
        base / "documents.json", [{"url": "policy", "title": "Archive", "contents": [POLICY]}]
    )
    out = tmp_path / "run"
    paired.prepare(base, ["example-a", "example-b"], out, source_protocol=paired.PROTOCOL)
    return out


def test_new_paired_experiments_default_to_routes_and_score_first_pass(run):
    from app.translation import route_service

    class RouteProvider(RoutingProvider):
        def generate(self, *, schema, system_prompt, payload, max_output_tokens):
            if schema not in route_service.SCHEMAS.values():
                return super().generate(schema=schema, system_prompt=system_prompt,
                                        payload=payload, max_output_tokens=max_output_tokens)
            self.calls.append((schema.__name__, payload, max_output_tokens))
            if schema is route_service.SCHEMAS["goal"]:
                target = {"symbol_id": "may_enter", "actor": "applicant", "action": "enter",
                          "object": "archive", "level": "permission"}
                raw = {"symbols": [symbol("may_enter", "permission")], "query": Expr.ref("may_enter").model_dump(),
                       "question_evidence": [citation(payload["question"])], "interpretation": "Permission to enter.",
                       "contract": {"answer_mode": payload["answer_mode"], "targets": [{**target,
                           "evidence": [citation(payload["question"])]}], "interpretation": "Archive entry permission."}}
            elif schema is route_service.SCHEMAS["policy"]:
                target = {k: v for k, v in payload["goal"]["contract"]["targets"][0].items() if k != "evidence"}
                raw = {"symbols": [symbol("certified")], "routes": [
                    {"route_id": "grant" if positive else "prohibit", "target": target,
                     "polarity": "positive" if positive else "negative", "force": "sufficient",
                     "prerequisites": [{"condition_id": "qualified" if positive else "unqualified",
                         "assertion": (Expr.ref("certified") if positive else Expr(op="not", arg=Expr.ref("certified"))).model_dump(),
                         "evidence": [citation(payload["policy_text"], quote)], "interpretation": "Explicit source prerequisite."}],
                     "evidence": [citation(payload["policy_text"], quote)], "interpretation": "Explicit signed source rule."}
                    for positive, quote in [(True, POLICY.split(". ")[0] + "."),
                                             (False, "If not certified, you must not enter the archive.")]]}
            else:
                assertion = Expr.ref("certified")
                if "not certified" in payload["scenario"]:
                    assertion = Expr(op="not", arg=assertion)
                raw = {"observations": [{"assertion": assertion.model_dump(),
                                          "evidence": [citation(payload["scenario"])], "interpretation": "Stated certification."}]}
            return ProviderResult(parsed=schema.model_validate(raw), provider=self.provider_name,
                                  model_name=self.model_name, usage={"input_tokens": 1, "output_tokens": 1},
                                  metadata={"cache_hit": False})

    out = run.parent / "routed"
    manifest = paired.prepare(run.parent / "corpus", ["example-a", "example-b"], out)
    assert manifest["source_protocol"] == "source-routes-v1"
    assert manifest["source_answer_mode"] == "determinate"
    assert manifest["source_support_reviews"] == 0
    provider = RouteProvider()
    paired.advance(out, provider, {"model": provider.model_name, "sampling": "fixed"})
    scored = paired.score(out)
    for mode in ("classical", "normal-case"):
        source = scored["comparisons"][mode]["source"]
        assert (source["TP"], source["TN"], source["ERROR"], source["ABSTAIN"]) == (1, 1, 0, 0)


def test_fresh_pair_both_modes_with_payload_isolation_and_usage(run):
    provider = RoutingProvider()
    states = paired.advance(run, provider, {"model": provider.model_name, "sampling": "fixed"})
    assert [s["status"] for s in states] == ["completed"] * 4
    result = paired.score(run)
    for mode in ("classical", "normal-case"):
        for arm in paired.ARMS:
            counts = result["comparisons"][mode][arm]
            assert (counts["TP"], counts["TN"], counts["ERROR"], counts["ABSTAIN"]) == (1, 1, 0, 0)
    assert result["qualification"]["same_reported_model"]
    assert result["qualification"]["same_recorded_settings"]
    assert len(provider.calls) == 12
    assert all(limit == 12000 for _, _, limit in provider.calls)
    assert all(
        "answers" not in payload and "gold" not in payload for _, payload, _ in provider.calls
    )
    for schema, payload, _ in provider.calls:
        if schema == paired.SCHEMAS["goal"].__name__:
            assert "scenario" in payload  # v2 reference binding, explicitly changed protocol
        if schema in (paired.SCHEMAS["policy"].__name__, "AtomListEnvelope", "_BenchQuestionEnvelope"):
            assert "scenario" not in payload
        if schema in (paired.SCHEMAS["scenario"].__name__, "_BenchPremiseEnvelope"):
            assert "question" not in payload
    assert result["usage"]["source"]["input_tokens"] == 66
    assert result["usage"]["source"]["cost_usd"] is None


def test_pending_cannot_be_scored_or_counted_as_abstention(run):
    states = paired.advance(run)
    assert all(s["status"] == "pending" for s in states)
    with pytest.raises(ValueError, match="pending work is not an abstention"):
        paired.score(run)


def test_source_inputs_and_generation_files_are_bound(run):
    paired.advance(run)
    public = paired.read(run / "public.json")
    public[0]["question"] = "Changed question"
    paired.write(run / "public.json", public)
    with pytest.raises(ValueError, match="sealed experiment inputs changed"):
        paired.advance(run)


def test_offline_frontier_contains_only_independent_public_tasks(run, tmp_path):
    paired.advance(run)
    archive = tmp_path / "frontier.zip"
    result = paired.export_frontier(run, archive)
    assert result["tasks"] == 4
    with zipfile.ZipFile(archive) as z:
        assert not any("labels" in n or "public.json" in n for n in z.namelist())
        m = json.loads(z.read("frontier.json"))
        assert all(set(v) == {"phase", "request_sha256"} for v in m["tasks"].values())
        assert all(
            n.endswith(("prompt.txt", "response.json")) or n in ("frontier.json", "README.md")
            for n in z.namelist()
        )
    assert paired.import_replies(run, archive)["imported_responses"] == 0


def test_process_errors_have_separate_category(run):
    paired.advance(run)
    for row in paired.read(run / "progress.json")["rows"]:
        path = run / row["arm"] / row["id"] / "result.json"
        paired.write(path, {"status": "error", "reason": "controlled transport failure"})
        row["result_sha256"] = paired.sha(path)
        # Persist the synthetic progress intentionally; these are evaluator controls.
        rows = paired.read(run / "progress.json")["rows"]
        for r in rows:
            if (r["arm"], r["id"]) == (row["arm"], row["id"]):
                r.update(row)
        paired.write(run / "progress.json", {"rows": rows})
    result = paired.score(run)
    for arm in paired.ARMS:
        counts = result["comparisons"]["classical"][arm]
        assert counts["ERROR"] == 2 and counts["ABSTAIN"] == 0 and counts["coverage"] == 0


def test_live_cannot_adopt_an_external_response_as_fresh(run):
    paired.advance(run)
    path = run / "source/example-a/goal.response.json"
    req = paired.read(path.with_name("goal.request.json"))
    provider = RoutingProvider()
    parsed = provider.generate(
        schema=paired.SCHEMAS["goal"],
        system_prompt=req["prompt"],
        payload=req["payload"],
        max_output_tokens=12000,
    )
    paired.write(
        path,
        {
            "request_sha256": req["request_sha256"],
            "model": provider.model_name,
            "provider": provider.provider_name,
            "response": parsed.parsed.model_dump(mode="json"),
        },
    )
    states = paired.advance(run, provider, {"model": provider.model_name})
    source = next(r for r in states if r["arm"] == "source" and r["id"] == "example-a")
    assert source["status"] == "error" and "externally supplied" in source["reason"]


def test_offline_roundtrip_emits_only_ready_dependencies(run, tmp_path):
    paired.advance(run)
    provider = RoutingProvider()
    counts = []
    for round_number in range(3):
        request_zip = tmp_path / f"round-{round_number}.zip"
        counts.append(paired.export_frontier(run, request_zip)["tasks"])
        mapping = paired.read(run / "frontiers" / (paired.sha(request_zip) + ".json"))
        replacements = {}
        for task, b in mapping["tasks"].items():
            request = paired.read(run / b["arm"] / b["item"] / (b["phase"] + ".request.json"))
            schema = (
                paired.LEGACY_SCHEMAS[b["phase"]]
                if b["arm"] == "legacy"
                else paired.SCHEMAS[b["phase"]]
            )
            response = provider.generate(
                schema=schema,
                system_prompt=request["prompt"],
                payload=request["payload"],
                max_output_tokens=12000,
            )
            replacements[task + "/response.json"] = json.dumps(
                {
                    "request_sha256": request["request_sha256"],
                    "provider": provider.provider_name,
                    "model": provider.model_name,
                    "settings": {"sampling": "fixed"},
                    "response": response.parsed.model_dump(mode="json"),
                }
            )
        returned = tmp_path / f"returned-{round_number}.zip"
        with zipfile.ZipFile(request_zip) as original, zipfile.ZipFile(returned, "w") as filled:
            for name in original.namelist():
                filled.writestr(name, replacements.get(name, original.read(name)))
        assert paired.import_replies(run, returned)["imported_responses"] == counts[-1]
        paired.advance(run)
    assert counts == [4, 6, 2]
    result = paired.score(run)
    assert result["measurement"] == "offline fills; inspect provenance"
    assert result["usage"]["source"]["elapsed_seconds"] is None
    assert result["usage"]["source"]["input_tokens"] is None


def test_scoring_rejects_a_changed_response(run):
    paired.advance(run, RoutingProvider(), {"sampling": "fixed"})
    path = run / "source/example-a/goal.response.json"
    raw = paired.read(path)
    raw["response"]["interpretation"] = "Changed scope after verification."
    paired.write(path, raw)
    with pytest.raises(ValueError, match="response changed after intake"):
        paired.score(run)


def test_no_provider_leaves_pending_work_without_a_score(run):
    paired.advance(run)
    process = subprocess.run(
        [
            sys.executable,
            str(paired.ROOT / "bench/paired_decision.py"),
            "--action",
            "run",
            "--out",
            str(run),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "POLICYPROOF_LLM_PROVIDER": "disabled"},
        timeout=30,
    )
    assert process.returncode == 2
    assert paired.read(run / "blocked.json")["model_calls"] == 0
    assert not (run / "comparison.json").exists()
    assert not list((run / "source").glob("*/*.response.json"))


def test_paired_chat_transport_never_retries_without_token_cap():
    from types import SimpleNamespace

    from app.llm.openai_provider import OpenAIAPIKeyStructuredProvider
    from app.llm.provider import ProviderCallError

    from bench.paired_provider import matched_transport

    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("unsupported parameter")

    base = OpenAIAPIKeyStructuredProvider(
        client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))),
        model_name="control",
        api_mode="chat_completions",
        max_attempts=1,
    )
    with pytest.raises(ProviderCallError):
        matched_transport(base).generate(
            schema=paired._BenchQuestionEnvelope,
            system_prompt="JSON",
            payload={},
            max_output_tokens=123,
        )
    assert len(calls) == 1
    assert calls[0]["max_completion_tokens"] == 123
    assert calls[0]["response_format"] == {"type": "json_object"}


def test_paired_responses_transport_supports_legacy_diagnostic_dictionaries():
    from types import SimpleNamespace

    from app.llm.openai_provider import OpenAIAPIKeyStructuredProvider

    from bench.paired_provider import matched_transport

    raw = {
        "schema_version": "0.2",
        "translator_id": "t",
        "policy_model_id": "p",
        "policy_semantic_hash": "h",
        "conclusion": Expr.ref("x").model_dump(mode="json"),
        "ambiguities": [{"message": "scope unclear"}],
    }
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(output_text=json.dumps(raw), model="reported-control", id="response")

    base = OpenAIAPIKeyStructuredProvider(
        client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model_name="control",
        max_attempts=1,
    )
    result = matched_transport(base).generate(
        schema=paired._BenchQuestionEnvelope,
        system_prompt="JSON",
        payload={},
        max_output_tokens=123,
    )
    assert result.parsed.ambiguities == [{"message": "scope unclear"}]
    assert calls[0]["text"] == {"format": {"type": "json_object"}}
    assert calls[0]["max_output_tokens"] == 123
    assert "output_schema" in json.loads(calls[0]["input"][1]["content"])


def test_paired_gemini_transport_supplies_schema_in_uniform_json_mode():
    from types import SimpleNamespace

    from app.llm.gemini_provider import GeminiStructuredProvider

    from bench.paired_provider import matched_transport

    raw = {"atoms": [{"unsupported": {"text": "Note", "reason": "unsupported"}}]}
    calls = []

    def generate_content(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            text=json.dumps(raw), candidates=[SimpleNamespace(finish_reason="STOP")]
        )

    base = GeminiStructuredProvider(
        client=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)),
        model_name="control",
        max_attempts=1,
    )
    result = matched_transport(base).generate(
        schema=paired.AtomListEnvelope, system_prompt="JSON", payload={}, max_output_tokens=123
    )
    assert type(result.parsed) is paired.AtomListEnvelope
    assert len(calls) == 1 and "output_schema" in calls[0]["contents"]
    assert not getattr(calls[0]["config"], "response_schema", None)
    assert calls[0]["config"].max_output_tokens == 123
