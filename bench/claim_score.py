#!/usr/bin/env python3
"""Verify a completed claim experiment before reading any evaluator labels."""

import argparse
from pathlib import Path

import claim_measurement
import direct_score


def score(run, annotations, baseline=None):
    claim_measurement.verify_frozen(run)
    return direct_score.score(run, annotations, baseline)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--baseline-freeze", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    claim_measurement.write(args.report, score(args.run, args.annotations, args.baseline_freeze))


if __name__ == "__main__":
    main()
