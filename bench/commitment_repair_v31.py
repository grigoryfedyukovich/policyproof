#!/usr/bin/env python3
"""V3.1: expose citation ownership in the authoring schema.

Load a private v3 module instance so historical imports are never mutated.
Only schema source domains and authoring guidance change; v3's locator,
transition classifier, semantic uncertainty and validator remain in force.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field

PATH = Path(__file__).with_name("commitment_repair_v3.py")
NAME = "_policyproof_quote_repair_v31_base"
spec = importlib.util.spec_from_file_location(NAME, PATH)
base = importlib.util.module_from_spec(spec)
sys.modules[NAME] = base
spec.loader.exec_module(base)


class PolicyQuote(base.Quote):
    source: Literal["policy_text"]


class ObservationQuote(base.Quote):
    source: Literal["question", "scenario"]


class QuestionQuote(base.Quote):
    source: Literal["question"]


class Rule(base.Rule):
    evidence: tuple[PolicyQuote, ...] = Field(min_length=1)


class Formula(base.Formula):
    rules: tuple[Rule, ...] = ()
    premise_evidence: tuple[ObservationQuote, ...] = ()
    question_evidence: tuple[QuestionQuote, ...] = ()


class Observation(base.Observation):
    evidence: tuple[ObservationQuote, ...] = Field(min_length=1)


class Target(base.Target):
    question_evidence: tuple[QuestionQuote, ...] = Field(min_length=1)


class FactualReading(base.FactualReading):
    observations: tuple[Observation, ...]


class RepairReply(base.RepairReply):
    formula: Formula
    observations: tuple[Observation, ...]
    target: Target
    factual_readings: tuple[FactualReading, ...] = ()


original_identity = base.source_identity


def source_identity():
    identity = original_identity()
    identity["files"]["bench/commitment_repair_v31.py"] = hashlib.sha256(
        Path(__file__).read_bytes()
    ).hexdigest()
    return identity


base.PROTOCOL = "quote-authored-commitment-repair-v3.1"
base.Formula = Formula
base.RepairReply = RepairReply
base.source_identity = source_identity
base.REPAIR_PROMPT += """
Source ownership is also constrained by the schema: rules quote policy_text;
observations and formula premise evidence quote question/scenario; formula and
target question_evidence quote QUESTION ONLY. Scenario context explaining the
question belongs in general evidence, not a question-only citation slot. Legacy
formula premise_evidence/question_evidence may be omitted; the complete cited
observation ledger and target question evidence are still required. Never move
a quote into a different source merely to satisfy a field's type.
"""

PROTOCOL = base.PROTOCOL
assess = base.assess
prepare = base.prepare
collect = base.collect
check_schema = base.check_schema

if __name__ == "__main__":
    base.main()
