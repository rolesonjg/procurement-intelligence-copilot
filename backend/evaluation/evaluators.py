"""Deterministic evaluation helpers for Procurement Copilot.

These checks evaluate observable agent outputs. They do not claim to prove
semantic correctness of an LLM answer; use LangSmith traces and human review
for that part of the evaluation.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Iterable


@dataclass
class CaseResult:
    case_id: str
    routing_passed: bool
    tools_passed: bool
    answer_present: bool

    @property
    def passed(self) -> bool:
        return self.routing_passed and self.tools_passed and self.answer_present


def route_from_agent_result(result: dict[str, Any]) -> str | None:
    """Infer selected specialist from the public agents_used response field."""
    agents = result.get("agents_used") or []
    if not isinstance(agents, list):
        return None
    specialists = {
        "quotation_analyst", "market_analyst", "historical_analyst",
        "supplier_simulator", "general_assistant",
    }
    return next((agent for agent in agents if agent in specialists), None)


def evaluate_case(case: dict[str, Any], actual: dict[str, Any]) -> CaseResult:
    """Evaluate route, required tool usage and non-empty final answer."""
    expected_route = case.get("expected_route")
    actual_route = route_from_agent_result(actual)

    expected_tools = set(case.get("expected_tools") or [])
    actual_tools = set(actual.get("tools_used") or [])

    answer = actual.get("answer")
    return CaseResult(
        case_id=str(case.get("id", "UNKNOWN")),
        routing_passed=actual_route == expected_route,
        tools_passed=expected_tools.issubset(actual_tools),
        answer_present=isinstance(answer, str) and bool(answer.strip()),
    )


def summarize(results: Iterable[CaseResult]) -> dict[str, Any]:
    rows = list(results)
    total = len(rows)
    if not total:
        return {"total": 0, "passed": 0, "failed": 0, "pass_rate": 0.0, "cases": []}

    passed = sum(row.passed for row in rows)
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total, 3),
        "cases": [
            {
                **asdict(row),
                "passed": row.passed,
            }
            for row in rows
        ],
    }
