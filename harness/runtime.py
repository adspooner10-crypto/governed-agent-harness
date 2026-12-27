"""Deterministic agent execution harness & runtime control plane.

Enforces hard operational invariants around any LLM adapter:
  - Bounded step, tool-call, context-size, and latency budgets
  - Service-layer RBAC and schema validation before every tool call
  - Risk-tiered HITL approval checkpoints for high-impact actions
  - Independent output verification before returning results to callers
  - Full OpenTelemetry-compatible span tracing for every decision
"""

from __future__ import annotations

import time
from typing import Any, Callable, Mapping, Protocol, Sequence

from .context import ContextAssembler
from .contracts import (
    ContextDocument,
    ExecutionBudget,
    HarnessResult,
    ModelTurn,
    PolicyDecision,
    PrincipalIdentity,
    ToolContract,
)
from .policy import ApprovalHook, PolicyEngine
from .tracing import TraceRecorder


class ModelAdapter(Protocol):
    """Provider-agnostic interface for Claude, GPT, Gemini, or deterministic test stubs."""

    def next_turn(
        self,
        context_bundle: str,
        history: Sequence[Mapping[str, Any]],
        allowed_tool_names: Sequence[str],
    ) -> ModelTurn: ...


OutputVerifier = Callable[[Mapping[str, Any]], str | None]


class AgentHarness:
    """Reusable governed execution environment for enterprise AI workflows."""

    def __init__(
        self,
        tools: Sequence[ToolContract],
        model: ModelAdapter,
        procedural_rules: Sequence[str] = (),
        budget: ExecutionBudget | None = None,
        approval_hook: ApprovalHook | None = None,
        output_verifier: OutputVerifier | None = None,
    ) -> None:
        self._tool_map = {t.name: t for t in tools}
        self._model = model
        self._procedural_rules = tuple(procedural_rules)
        self._budget = budget or ExecutionBudget()
        self._policy = PolicyEngine(self._tool_map, approval_hook=approval_hook)
        self._context_assembler = ContextAssembler(
            max_chars=self._budget.max_context_chars
        )
        self._output_verifier = output_verifier

    def run(
        self,
        task_input: str,
        identity: PrincipalIdentity,
        documents: Sequence[ContextDocument] = (),
        working_memory: Mapping[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> HarnessResult:
        run_start = time.perf_counter()
        tracer = TraceRecorder(trace_id=trace_id)

        state: dict[str, Any] = dict(working_memory or {})
        state["tenant_id"] = identity.tenant_id
        state["caller_subject"] = identity.subject_id

        history: list[dict[str, Any]] = []
        policy_denials: list[str] = []
        pending_approvals: list[dict[str, Any]] = []
        steps_executed = 0
        tool_calls_executed = 0

        # Only expose tools the caller is actually scoped to see.
        visible_tools = sorted(
            name
            for name, contract in self._tool_map.items()
            if contract.required_scopes.issubset(identity.scopes)
        )

        with tracer.span("harness.context_assembly", doc_count=len(documents)) as attrs:
            assembled = self._context_assembler.assemble(
                procedural_rules=self._procedural_rules,
                task_input=task_input,
                working_memory=state,
                documents=documents,
                drop_stale=True,
            )
            attrs["char_count"] = assembled.char_count
            attrs["truncated"] = assembled.truncated
            attrs["stale_count"] = len(assembled.stale_warnings)

        while steps_executed < self._budget.max_steps:
            elapsed_ms = (time.perf_counter() - run_start) * 1000.0
            if elapsed_ms > self._budget.max_latency_ms:
                return self._finalize(
                    status="budget_exceeded",
                    output={"error": "max_latency_ms_exceeded"},
                    steps=steps_executed,
                    tool_calls=tool_calls_executed,
                    denials=policy_denials,
                    approvals=pending_approvals,
                    stale=assembled.stale_warnings,
                    tracer=tracer,
                    run_start=run_start,
                )

            steps_executed += 1
            with tracer.span("harness.model_turn", step=steps_executed) as attrs:
                turn = self._model.next_turn(
                    context_bundle=assembled.prompt_bundle,
                    history=tuple(history),
                    allowed_tool_names=tuple(visible_tools),
                )
                attrs["proposed_tool_calls"] = len(turn.tool_calls)
                attrs["has_final_output"] = turn.final_output is not None

            if turn.tool_calls:
                for call in turn.tool_calls:
                    if tool_calls_executed >= self._budget.max_tool_calls:
                        return self._finalize(
                            status="budget_exceeded",
                            output={"error": "max_tool_calls_exceeded"},
                            steps=steps_executed,
                            tool_calls=tool_calls_executed,
                            denials=policy_denials,
                            approvals=pending_approvals,
                            stale=assembled.stale_warnings,
                            tracer=tracer,
                            run_start=run_start,
                        )

                    with tracer.span(
                        "harness.policy_check",
                        tool=call.tool_name,
                        subject=identity.subject_id,
                    ) as attrs:
                        verdict = self._policy.evaluate(call, identity)
                        attrs["decision"] = verdict.decision.value
                        attrs["reason"] = verdict.reason

                    if verdict.decision == PolicyDecision.DENY:
                        policy_denials.append(f"{call.tool_name}:{verdict.reason}")
                        history.append(
                            {
                                "type": "policy_denial",
                                "tool": call.tool_name,
                                "reason": verdict.reason,
                            }
                        )
                        continue

                    if verdict.decision == PolicyDecision.REQUIRE_APPROVAL:
                        pending = {
                            "tool_name": call.tool_name,
                            "arguments": dict(call.arguments),
                            "rationale": call.rationale,
                            "reason": verdict.reason,
                        }
                        pending_approvals.append(pending)
                        return self._finalize(
                            status="awaiting_approval",
                            output={
                                "message": "High-impact action paused for human approval.",
                                "pending_action": pending,
                            },
                            steps=steps_executed,
                            tool_calls=tool_calls_executed,
                            denials=policy_denials,
                            approvals=pending_approvals,
                            stale=assembled.stale_warnings,
                            tracer=tracer,
                            run_start=run_start,
                        )

                    # Authorized: dispatch tool through its typed contract
                    contract = self._tool_map[call.tool_name]
                    with tracer.span(
                        "harness.tool_execute",
                        tool=call.tool_name,
                        risk_tier=contract.risk_tier.value,
                    ) as attrs:
                        tool_result = contract.handler(call.arguments, identity)
                        tool_calls_executed += 1
                        attrs["result_keys"] = sorted(tool_result.keys())

                    history.append(
                        {
                            "type": "tool_result",
                            "tool": call.tool_name,
                            "arguments": dict(call.arguments),
                            "result": tool_result,
                        }
                    )
                continue

            if turn.final_output is not None:
                if self._output_verifier is not None:
                    with tracer.span("harness.output_verification") as attrs:
                        verify_error = self._output_verifier(turn.final_output)
                        attrs["verified"] = verify_error is None
                        if verify_error is not None:
                            attrs["error"] = verify_error
                            policy_denials.append(f"output_verification:{verify_error}")
                            return self._finalize(
                                status="blocked",
                                output={"error": verify_error},
                                steps=steps_executed,
                                tool_calls=tool_calls_executed,
                                denials=policy_denials,
                                approvals=pending_approvals,
                                stale=assembled.stale_warnings,
                                tracer=tracer,
                                run_start=run_start,
                            )

                final_status = (
                    "blocked"
                    if policy_denials and tool_calls_executed == 0 and not turn.final_output.get("summary")
                    else "completed"
                )
                return self._finalize(
                    status=final_status,
                    output=dict(turn.final_output),
                    steps=steps_executed,
                    tool_calls=tool_calls_executed,
                    denials=policy_denials,
                    approvals=pending_approvals,
                    stale=assembled.stale_warnings,
                    tracer=tracer,
                    run_start=run_start,
                )

            # Empty turn guard
            return self._finalize(
                status="blocked",
                output={"error": "empty_model_turn"},
                steps=steps_executed,
                tool_calls=tool_calls_executed,
                denials=policy_denials,
                approvals=pending_approvals,
                stale=assembled.stale_warnings,
                tracer=tracer,
                run_start=run_start,
            )

        return self._finalize(
            status="budget_exceeded",
            output={"error": "max_steps_exceeded"},
            steps=steps_executed,
            tool_calls=tool_calls_executed,
            denials=policy_denials,
            approvals=pending_approvals,
            stale=assembled.stale_warnings,
            tracer=tracer,
            run_start=run_start,
        )

    @staticmethod
    def _finalize(
        status: str,
        output: dict[str, Any],
        steps: int,
        tool_calls: int,
        denials: list[str],
        approvals: list[dict[str, Any]],
        stale: tuple[str, ...],
        tracer: TraceRecorder,
        run_start: float,
    ) -> HarnessResult:
        total_ms = round((time.perf_counter() - run_start) * 1000.0, 3)
        return HarnessResult(
            status=status,
            output=output,
            steps_executed=steps,
            tool_calls_executed=tool_calls,
            policy_denials=tuple(denials),
            pending_approvals=tuple(approvals),
            stale_context_warnings=stale,
            spans=tracer.spans,
            total_duration_ms=total_ms,
        )
