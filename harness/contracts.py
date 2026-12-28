"""Core typed contracts for the Governed Agent Harness.

All execution boundaries, identities, tool schemas, budgets, and audit spans
are represented as immutable data contracts so security and verification rest
on deterministic software invariants rather than prompt instructions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Mapping, Sequence


class RiskTier(str, Enum):
    """Action risk tiers governing whether autonomous execution is permitted."""

    READ_ONLY = "read_only"
    STANDARD_WRITE = "standard_write"
    HIGH_IMPACT = "high_impact"  # Requires explicit HITL approval checkpoint


class PolicyDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


@dataclass(frozen=True)
class PrincipalIdentity:
    """Verified caller identity propagated from the service auth layer (e.g., OAuth/JWT)."""

    subject_id: str
    roles: frozenset[str]
    scopes: frozenset[str]
    tenant_id: str


@dataclass(frozen=True)
class ToolParameterSpec:
    """Deterministic parameter schema rule enforced before tool dispatch."""

    name: str
    expected_type: type
    required: bool = True
    allowed_values: frozenset[Any] | None = None
    max_length: int | None = None
    min_value: float | None = None
    max_value: float | None = None


@dataclass(frozen=True)
class ToolContract:
    """Explicit contract declaring a tool's permissions, risk tier, and typed schema."""

    name: str
    description: str
    required_scopes: frozenset[str]
    risk_tier: RiskTier
    parameters: tuple[ToolParameterSpec, ...]
    handler: Callable[[Mapping[str, Any], PrincipalIdentity], dict[str, Any]]


@dataclass(frozen=True)
class ExecutionBudget:
    """Hard runtime bounds preventing runaway agent loops and cost spikes."""

    max_steps: int = 6
    max_tool_calls: int = 8
    max_context_chars: int = 6000
    max_latency_ms: float = 5000.0


@dataclass(frozen=True)
class ToolCallRequest:
    """A single model-proposed tool invocation."""

    tool_name: str
    arguments: Mapping[str, Any]
    rationale: str = ""


@dataclass(frozen=True)
class ModelTurn:
    """Structured turn emitted by a model adapter."""

    tool_calls: tuple[ToolCallRequest, ...] = ()
    final_output: dict[str, Any] | None = None


@dataclass(frozen=True)
class ContextDocument:
    """A piece of semantic or historical context with freshness metadata."""

    doc_id: str
    source: str
    content: str
    age_hours: float
    max_freshness_hours: float = 72.0


@dataclass(frozen=True)
class TraceSpan:
    """OpenTelemetry-compatible structured trace span for auditability."""

    trace_id: str
    span_id: str
    name: str
    status: str
    duration_ms: float
    attributes: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HarnessResult:
    """Final verified execution outcome returned to the calling application."""

    status: str  # "completed" | "blocked" | "awaiting_approval" | "budget_exceeded"
    output: dict[str, Any]
    steps_executed: int
    tool_calls_executed: int
    policy_denials: tuple[str, ...]
    pending_approvals: tuple[dict[str, Any], ...]
    stale_context_warnings: tuple[str, ...]
    spans: tuple[TraceSpan, ...]
    total_duration_ms: float
