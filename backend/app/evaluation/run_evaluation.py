"""Score saved Procurement Copilot outputs against evaluation/dataset.json.

Usage:
  python -m evaluation.run_evaluation --input evaluation/results.json

The input JSON must be a list of objects with `case_id` and `result` fields.
Run each dataset prompt through the application first, then save the returned
chat JSON under its case_id. This runner makes no LLM/API calls.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from evaluation.evaluators import evaluate_case, summarize


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="evaluation/dataset.json")
    parser.add_argument("--input", required=True, help="JSON file containing actual agent outputs")
    parser.add_argument("--output", default="evaluation/report.json")
    args = parser.parse_args()

    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8"))
    actual_rows = json.loads(Path(args.input).read_text(encoding="utf-8"))
    actual_by_id = {row["case_id"]: row["result"] for row in actual_rows}

    results = []
    for case in dataset:
        actual = actual_by_id.get(case["id"], {})
        results.append(evaluate_case(case, actual))

    report = summarize(results)
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
