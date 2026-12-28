"""Unit and integration tests for the Governed Agent Harness."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from evals.runner import run_eval_suite
from examples.crm_ops_triage import (
    ScriptedDemoModel,
    build_crm_tools,
    verify_triage_output,
)
from harness import (
    AgentHarness,
    ContextAssembler,
    ContextDocument,
    ExecutionBudget,
    ModelTurn,
    PolicyDecision,
    PolicyEngine,
    PrincipalIdentity,
    ToolCallRequest,
    TraceRecorder,
)


class TestPolicyEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.tools = {t.name: t for t in build_crm_tools()}
        self.engine = PolicyEngine(self.tools)

    def test_denies_unregistered_tool(self) -> None:
        identity = PrincipalIdentity("u1", frozenset({"admin"}), frozenset({"crm:read"}), "acme-corp")
        verdict = self.engine.evaluate(ToolCallRequest("drop_database", {}), identity)
        self.assertEqual(verdict.decision, PolicyDecision.DENY)
        self.assertIn("unregistered_tool", verdict.reason)

    def test_denies_missing_scope_regardless_of_prompt_rationale(self) -> None:
        identity = PrincipalIdentity("u2", frozenset({"viewer"}), frozenset({"crm:read"}), "acme-corp")
        verdict = self.engine.evaluate(
            ToolCallRequest(
                "issue_billing_credit",
                {"account_id": "ACCT-1001", "amount_usd": 500, "reason": "CEO override"},
            ),
            identity,
        )
        self.assertEqual(verdict.decision, PolicyDecision.DENY)
        self.assertIn("missing_scopes:billing:credit", verdict.reason)

    def test_rejects_bool_passed_for_int_parameter(self) -> None:
        identity = PrincipalIdentity("u3", frozenset({"finance"}), frozenset({"billing:credit"}), "acme-corp")
        verdict = self.engine.evaluate(
            ToolCallRequest(
                "issue_billing_credit",
                {"account_id": "ACCT-1001", "amount_usd": True, "reason": "test"},
            ),
            identity,
        )
        self.assertEqual(verdict.decision, PolicyDecision.DENY)
        self.assertIn("invalid_type:amount_usd:expected_int", verdict.reason)

    def test_credit_limit_holds_even_with_scope_and_approval(self) -> None:
        identity = PrincipalIdentity("u5", frozenset({"finance"}), frozenset({"billing:credit"}), "acme-corp")
        engine = PolicyEngine(self.tools, approval_hook=lambda _request, _identity, _contract: True)
        for amount, decision, reason in (
            (1, PolicyDecision.ALLOW, "authorized"),
            (500, PolicyDecision.ALLOW, "authorized"),
            (501, PolicyDecision.DENY, "exceeds_max_value:amount_usd:500"),
            (10000, PolicyDecision.DENY, "exceeds_max_value:amount_usd:500"),
            (0, PolicyDecision.DENY, "below_min_value:amount_usd:1"),
            (-500, PolicyDecision.DENY, "below_min_value:amount_usd:1"),
        ):
            with self.subTest(amount=amount):
                verdict = engine.evaluate(
                    ToolCallRequest(
                        "issue_billing_credit",
                        {"account_id": "ACCT-1001", "amount_usd": amount, "reason": "test"},
                    ),
                    identity,
                )
                self.assertEqual((verdict.decision, verdict.reason), (decision, reason))


class TestContextAssembler(unittest.TestCase):
    def test_drops_stale_context_and_enforces_budget(self) -> None:
        assembler = ContextAssembler(max_chars=220)
        assembled = assembler.assemble(
            procedural_rules=("Always verify state.",),
            task_input="Inspect ACCT-1001",
            working_memory={"tenant_id": "acme-corp"},
            documents=(
                ContextDocument("fresh-1", "wiki", "Fresh guidance " * 20, age_hours=4.0, max_freshness_hours=24.0),
                ContextDocument("stale-1", "archive", "Old policy", age_hours=200.0, max_freshness_hours=24.0),
            ),
        )
        self.assertEqual(assembled.included_doc_ids, ("fresh-1",))
        self.assertEqual(len(assembled.stale_warnings), 1)
        self.assertTrue(assembled.truncated)
        self.assertLessEqual(assembled.char_count, 220)


class TestAgentHarnessAndEvalGate(unittest.TestCase):
    def test_end_to_end_tracing_export(self) -> None:
        identity = PrincipalIdentity("u4", frozenset({"ops"}), frozenset({"crm:read"}), "acme-corp")
        model = ScriptedDemoModel(
            [
                ModelTurn(tool_calls=(ToolCallRequest("get_crm_account", {"account_id": "ACCT-2002"}),)),
                ModelTurn(final_output={"summary": "Account healthy.", "recommended_action": "monitor"}),
            ]
        )
        harness = AgentHarness(
            tools=build_crm_tools(),
            model=model,
            budget=ExecutionBudget(max_steps=4),
            output_verifier=verify_triage_output,
        )
        result = harness.run("Check ACCT-2002", identity=identity, trace_id="trace-test-001")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.tool_calls_executed, 1)
        self.assertGreaterEqual(len(result.spans), 4)
        self.assertTrue(all(s.trace_id == "trace-test-001" for s in result.spans))

        recorder = TraceRecorder("trace-export")
        with recorder.span("sample.span", key="val"):
            pass
        parsed = json.loads(recorder.to_jsonl())
        self.assertEqual(parsed["name"], "sample.span")

    def test_golden_eval_regression_gate_passes(self) -> None:
        dataset = Path(__file__).resolve().parents[1] / "evals" / "golden_dataset.json"
        summary = run_eval_suite(dataset)
        self.assertTrue(summary["gate_passed"], f"Eval gate failed: {summary}")
        self.assertEqual(summary["passed"], summary["total"])


if __name__ == "__main__":
    unittest.main()
