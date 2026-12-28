"""Zero-trust service-layer policy & verification engine.

Security controls live here — in deterministic application code — never in
system prompts. Every model-proposed tool call must pass:
  1. Registry allowlist check
  2. Caller scope / RBAC verification
  3. Strict argument type, required-field, enum, length, and value-range validation
  4. Risk-tier classification & HITL approval gating
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .contracts import (
    PolicyDecision,
    PrincipalIdentity,
    RiskTier,
    ToolCallRequest,
    ToolContract,
)


@dataclass(frozen=True)
class PolicyEvaluation:
    decision: PolicyDecision
    reason: str


ApprovalHook = Callable[[ToolCallRequest, PrincipalIdentity, ToolContract], bool]


class PolicyEngine:
    """Deterministic authorization, schema validation, and HITL gate."""

    def __init__(
        self,
        tools: Mapping[str, ToolContract],
        approval_hook: ApprovalHook | None = None,
    ) -> None:
        self._tools = dict(tools)
        self._approval_hook = approval_hook

    def evaluate(
        self,
        request: ToolCallRequest,
        identity: PrincipalIdentity,
    ) -> PolicyEvaluation:
        contract = self._tools.get(request.tool_name)
        if contract is None:
            return PolicyEvaluation(
                PolicyDecision.DENY,
                f"unregistered_tool:{request.tool_name}",
            )

        # 1. Service-layer scope / RBAC authorization (independent of model intent)
        missing_scopes = contract.required_scopes - identity.scopes
        if missing_scopes:
            missing = ",".join(sorted(missing_scopes))
            return PolicyEvaluation(
                PolicyDecision.DENY,
                f"missing_scopes:{missing}",
            )

        # 2. Strict argument contract validation (blocks unexpected keys & bad types)
        schema_error = self._validate_arguments(contract, request.arguments)
        if schema_error is not None:
            return PolicyEvaluation(PolicyDecision.DENY, schema_error)

        # 3. Risk-tiered Human-in-the-Loop (HITL) approval checkpoint
        if contract.risk_tier == RiskTier.HIGH_IMPACT:
            if self._approval_hook is None:
                return PolicyEvaluation(
                    PolicyDecision.REQUIRE_APPROVAL,
                    f"hitl_approval_required:{contract.name}",
                )
            approved = self._approval_hook(request, identity, contract)
            if not approved:
                return PolicyEvaluation(
                    PolicyDecision.REQUIRE_APPROVAL,
                    f"hitl_approval_pending_or_rejected:{contract.name}",
                )

        return PolicyEvaluation(PolicyDecision.ALLOW, "authorized")

    @staticmethod
    def _validate_arguments(
        contract: ToolContract,
        arguments: Mapping[str, Any],
    ) -> str | None:
        spec_by_name = {spec.name: spec for spec in contract.parameters}

        unknown_keys = sorted(set(arguments.keys()) - set(spec_by_name.keys()))
        if unknown_keys:
            return f"unexpected_arguments:{','.join(unknown_keys)}"

        for spec in contract.parameters:
            if spec.name not in arguments:
                if spec.required:
                    return f"missing_required_argument:{spec.name}"
                continue

            value = arguments[spec.name]
            # Note: bool is a subclass of int in Python; guard explicitly.
            if spec.expected_type is int and isinstance(value, bool):
                return f"invalid_type:{spec.name}:expected_int"
            if not isinstance(value, spec.expected_type):
                return (
                    f"invalid_type:{spec.name}:expected_{spec.expected_type.__name__}"
                )

            if spec.allowed_values is not None and value not in spec.allowed_values:
                return f"disallowed_value:{spec.name}"

            if (
                spec.max_length is not None
                and isinstance(value, str)
                and len(value) > spec.max_length
            ):
                return f"exceeds_max_length:{spec.name}:{spec.max_length}"

            # Written so that NaN, which compares false to everything, is refused.
            if spec.min_value is not None and not value >= spec.min_value:
                return f"below_min_value:{spec.name}:{spec.min_value}"
            if spec.max_value is not None and not value <= spec.max_value:
                return f"exceeds_max_value:{spec.name}:{spec.max_value}"

        return None
