from __future__ import annotations

from app.dsl.ast import BOOL, Expr, Rule, SourceRef, SymbolDecl
from app.llm.schemas import PolicyUnitEnvelope
from app.main import create_app
from fastapi.testclient import TestClient


def test_document_and_policy_unit_review_api() -> None:
    with TestClient(create_app(db_path=":memory:")) as client:
        response = client.post(
            "/api/documents",
            json={
                "source_name": "policy.txt",
                "text": "Entry is allowed.",
                "actor": "alice",
            },
        )
        assert response.status_code == 201, response.text
        document = response.json()
        span = document["spans"][0]
        provenance = [SourceRef(span_id=span["span_id"], start=0, end=len(span["text"]))]
        proposal = PolicyUnitEnvelope(
            proposal_id="proposal_api",
            proposer_id="manual",
            document_id=document["document_id"],
            span_ids=[span["span_id"]],
            declarations=[
                SymbolDecl(
                    symbol_id="is_entry_allowed",
                    name="is_entry_allowed",
                    sort=BOOL,
                    description="Whether entry is allowed",
                    provenance=provenance,
                )
            ],
            rules=[
                Rule(
                    rule_id="rule_entry",
                    name="Entry",
                    assertion=Expr.ref("is_entry_allowed"),
                    provenance=provenance,
                )
            ],
        )
        diagnosed = client.post(
            "/api/policy-units/diagnose",
            json={
                "document_id": document["document_id"],
                "raw_output": proposal.model_dump_json(),
                "base_policy_model": None,
            },
        )
        assert diagnosed.status_code == 200, diagnosed.text
        assert diagnosed.json()["accepted"] is True
        assert client.get("/review").status_code == 200
