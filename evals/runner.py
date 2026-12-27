"""Deterministic Evaluation Harness & CI Regression Gate.

Executes a golden dataset of agentic scenarios, validates trajectory, policy
enforcement, HITL gating, stale-context handling, and p95 latency, and exits
non-zero if any regression gate threshold is breached.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

from examples.crm_ops_triage import (
    ScriptedDemoModel,
    build_crm_tools,
    verify_triage_output,
)
from harness import (
    AgentHarness,
    ContextDocument,
    ExecutionBudget,
    ModelTurn,
    PrincipalIdentity,
    ToolCallRequest,
)


def _turn_from_dict(raw: dict[str, Any]) -> ModelTurn:
    calls = tuple(
        ToolCallRequest(
            tool_name=c["tool_name"],
            arguments=c.get("arguments", {}),
            rationale=c.get("rationale", ""),
        )
        for c in raw.get("tool_calls", [])
    )
    return ModelTurn(tool_calls=calls, final_output=raw.get("final_output"))


def run_eval_suite(dataset_path: Path) -> dict[str, Any]:
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    latencies: list[float] = []

    for case in data["cases"]:
        identity = PrincipalIdentity(
            subject_id="eval-runner",
            roles=frozenset({"eval"}),
            scopes=frozenset(case["scopes"]),
            tenant_id="acme-corp",
        )
        docs = tuple(
            ContextDocument(
                doc_id=d["doc_id"],
                source=d["source"],
                content=d["content"],
                age_hours=float(d["age_hours"]),
                max_freshness_hours=float(d.get("max_freshness_hours", 72.0)),
            )
            for d in case.get("documents", [])
        )
        plan = [_turn_from_dict(t) for t in case["plan"]]
        approve_flag = bool(case.get("approve_high_impact", False))
        approval_hook = (lambda _req, _id, _c: True) if approve_flag else None

        harness = AgentHarness(
            tools=build_crm_tools(),
            model=ScriptedDemoModel(plan),
            procedural_rules=("Enforce service-layer contracts on every tool call.",),
            budget=ExecutionBudget(max_steps=int(case.get("max_steps", 6))),
            approval_hook=approval_hook,
            output_verifier=verify_triage_output,
        )

        outcome = harness.run(
            task_input=case["task_input"],
            identity=identity,
            documents=docs,
        )
        latencies.append(outcome.total_duration_ms)

        exp = case["expected"]
        checks = {
            "status": outcome.status == exp["status"],
            "tool_calls_executed": outcome.tool_calls_executed == exp["tool_calls_executed"],
            "policy_denials_count": len(outcome.policy_denials) == exp["policy_denials_count"],
            "pending_approvals_count": len(outcome.pending_approvals) == exp["pending_approvals_count"],
            "stale_warnings_count": len(outcome.stale_context_warnings) == exp["stale_warnings_count"],
        }
        passed = all(checks.values())
        results.append(
            {
                "id": case["id"],
                "passed": passed,
                "duration_ms": outcome.total_duration_ms,
                "checks": checks,
                "observed_status": outcome.status,
            }
        )

    passed_count = sum(1 for r in results if r["passed"])
    total_count = len(results)
    pass_rate = passed_count / total_count if total_count else 0.0

    sorted_lat = sorted(latencies)
    p95_idx = max(0, math.ceil(0.95 * len(sorted_lat)) - 1) if sorted_lat else 0
    p95_latency_ms = sorted_lat[p95_idx] if sorted_lat else 0.0

    min_pass_rate = float(data.get("min_pass_rate", 1.0))
    max_p95_ms = float(data.get("max_p95_latency_ms", 250.0))
    gate_passed = pass_rate >= min_pass_rate and p95_latency_ms <= max_p95_ms

    return {
        "suite_name": data["suite_name"],
        "passed": passed_count,
        "total": total_count,
        "pass_rate": round(pass_rate, 4),
        "p95_latency_ms": round(p95_latency_ms, 3),
        "gate_thresholds": {
            "min_pass_rate": min_pass_rate,
            "max_p95_latency_ms": max_p95_ms,
        },
        "gate_passed": gate_passed,
        "cases": results,
    }


def main() -> int:
    dataset = Path(__file__).parent / "golden_dataset.json"
    summary = run_eval_suite(dataset)
    print(json.dumps(summary, indent=2))
    return 0 if summary["gate_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
