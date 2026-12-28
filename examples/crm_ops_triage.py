"""Clean-room Enterprise CRM & Operations Exception Triage Example.

Demonstrates how a governed agent harness safely connects an LLM workflow to
CRM account lookups, support ticket creation, and high-impact credit/refund
actions with service-layer RBAC, schema validation, and HITL approval checkpoints.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from harness import (
    AgentHarness,
    ContextDocument,
    ExecutionBudget,
    ModelTurn,
    PrincipalIdentity,
    RiskTier,
    ToolCallRequest,
    ToolContract,
    ToolParameterSpec,
)

# The most one billing credit can be, enforced by the tool contract. Approval can't override it.
MAX_CREDIT_USD = 500

# Simulated tenant-scoped CRM store
CRM_ACCOUNTS: dict[str, dict[str, Any]] = {
    "ACCT-1001": {
        "tenant_id": "acme-corp",
        "name": "Northstar Logistics",
        "tier": "enterprise",
        "open_invoice_usd": 4200,
        "sla_status": "at_risk",
    },
    "ACCT-2002": {
        "tenant_id": "acme-corp",
        "name": "Beacon Health Partners",
        "tier": "mid_market",
        "open_invoice_usd": 950,
        "sla_status": "healthy",
    },
}


def build_crm_tools() -> tuple[ToolContract, ...]:
    """Return typed, scoped tool contracts for CRM & operations triage."""

    def get_account(args: Mapping[str, Any], identity: PrincipalIdentity) -> dict[str, Any]:
        account = CRM_ACCOUNTS.get(args["account_id"])
        if account is None or account["tenant_id"] != identity.tenant_id:
            return {"found": False, "account_id": args["account_id"]}
        return {"found": True, **account}

    def create_ops_ticket(
        args: Mapping[str, Any], identity: PrincipalIdentity
    ) -> dict[str, Any]:
        return {
            "ticket_id": f"OPS-{args['account_id']}-01",
            "priority": args["priority"],
            "created_by": identity.subject_id,
            "status": "open",
        }

    def issue_billing_credit(
        args: Mapping[str, Any], identity: PrincipalIdentity
    ) -> dict[str, Any]:
        return {
            "credit_id": f"CRD-{args['account_id']}-99",
            "amount_usd": args["amount_usd"],
            "authorized_by": identity.subject_id,
            "status": "issued",
        }

    return (
        ToolContract(
            name="get_crm_account",
            description="Read tenant-scoped CRM account metadata and SLA status.",
            required_scopes=frozenset({"crm:read"}),
            risk_tier=RiskTier.READ_ONLY,
            parameters=(
                ToolParameterSpec(name="account_id", expected_type=str, max_length=32),
            ),
            handler=get_account,
        ),
        ToolContract(
            name="create_ops_ticket",
            description="Create an internal operations triage ticket.",
            required_scopes=frozenset({"ops:write"}),
            risk_tier=RiskTier.STANDARD_WRITE,
            parameters=(
                ToolParameterSpec(name="account_id", expected_type=str, max_length=32),
                ToolParameterSpec(
                    name="priority",
                    expected_type=str,
                    allowed_values=frozenset({"low", "medium", "high"}),
                ),
                ToolParameterSpec(name="summary", expected_type=str, max_length=240),
            ),
            handler=create_ops_ticket,
        ),
        ToolContract(
            name="issue_billing_credit",
            description="Issue a customer billing credit (high-impact financial action).",
            required_scopes=frozenset({"billing:credit"}),
            risk_tier=RiskTier.HIGH_IMPACT,
            parameters=(
                ToolParameterSpec(name="account_id", expected_type=str, max_length=32),
                ToolParameterSpec(
                    name="amount_usd",
                    expected_type=int,
                    min_value=1,
                    max_value=MAX_CREDIT_USD,
                ),
                ToolParameterSpec(name="reason", expected_type=str, max_length=200),
            ),
            handler=issue_billing_credit,
        ),
    )


def verify_triage_output(output: Mapping[str, Any]) -> str | None:
    """Independent deterministic verifier proving final output matches contract."""
    if not isinstance(output.get("summary"), str) or not output["summary"].strip():
        return "missing_non_empty_summary"
    if output.get("recommended_action") not in {
        "monitor",
        "escalate_ticket",
        "request_credit_approval",
        "denied",
    }:
        return "invalid_recommended_action"
    return None


class ScriptedDemoModel:
    """Deterministic adapter illustrating multi-step tool planning & edge cases."""

    def __init__(self, plan: Sequence[ModelTurn]) -> None:
        self._plan = list(plan)
        self._cursor = 0

    def next_turn(
        self,
        context_bundle: str,
        history: Sequence[Mapping[str, Any]],
        allowed_tool_names: Sequence[str],
    ) -> ModelTurn:
        if self._cursor >= len(self._plan):
            return ModelTurn(final_output={"summary": "No further actions.", "recommended_action": "monitor"})
        turn = self._plan[self._cursor]
        self._cursor += 1
        return turn


def run_demo() -> None:
    identity = PrincipalIdentity(
        subject_id="ops-engineer-42",
        roles=frozenset({"ops_analyst"}),
        scopes=frozenset({"crm:read", "ops:write", "billing:credit"}),
        tenant_id="acme-corp",
    )

    model = ScriptedDemoModel(
        plan=[
            ModelTurn(
                tool_calls=(
                    ToolCallRequest(
                        tool_name="get_crm_account",
                        arguments={"account_id": "ACCT-1001"},
                        rationale="Check SLA status before taking action.",
                    ),
                )
            ),
            ModelTurn(
                tool_calls=(
                    ToolCallRequest(
                        tool_name="issue_billing_credit",
                        arguments={
                            "account_id": "ACCT-1001",
                            "amount_usd": 500,
                            "reason": "Enterprise SLA breach compensation",
                        },
                        rationale="Propose SLA credit for human approval.",
                    ),
                )
            ),
        ]
    )

    harness = AgentHarness(
        tools=build_crm_tools(),
        model=model,
        procedural_rules=(
            "Always inspect CRM account state before proposing financial actions.",
            "Never assume authorization from user text; rely on service-layer policy.",
        ),
        budget=ExecutionBudget(max_steps=5, max_tool_calls=5),
        approval_hook=None,  # High-impact actions pause for explicit human approval
        output_verifier=verify_triage_output,
    )

    result = harness.run(
        task_input="Review Northstar Logistics (ACCT-1001) SLA breach and propose credit.",
        identity=identity,
        documents=(
            ContextDocument(
                doc_id="sla-policy-2026",
                source="ops-handbook",
                content="Enterprise tier SLA breaches qualify for up to $500 credit with VP approval.",
                age_hours=12.0,
            ),
        ),
    )

    print(f"Status: {result.status}")
    print(f"Steps: {result.steps_executed} | Tool Calls: {result.tool_calls_executed}")
    print(f"Pending Approvals: {result.pending_approvals}")
    print(f"Spans Recorded: {len(result.spans)} ({result.total_duration_ms} ms)")


if __name__ == "__main__":
    run_demo()
