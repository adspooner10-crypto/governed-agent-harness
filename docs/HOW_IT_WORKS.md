# How it works

The detailed version, for when you have the code open. The short one is the [README](../README.md).

## Architecture

```mermaid
flowchart LR
    U["Caller + Verified Identity (OAuth / JWT / RBAC)"] --> CA["Context Assembler\n(Procedural Rules + Working State +\nFreshness-Checked Docs)"]
    CA --> RT["Bounded Agent Runtime\n(Step / Tool / Latency Budgets)"]
    RT --> M["Model Adapter\n(Claude / GPT / Stub)"]
    M --> PE["Zero-Trust Policy Engine\n(Allowlist + RBAC Scopes +\nStrict Arg Schema)"]
    PE -- "Deny" --> RT
    PE -- "High-Impact Tier" --> HITL["HITL Approval Checkpoint\n(Pause + Audit Payload)"]
    PE -- "Allow" --> T["Typed Tool Handlers\n(Tenant-Scoped APIs)"]
    T --> RT
    RT --> OV["Independent Output Verifier"]
    OV --> OUT["Verified HarnessResult +\nOTel-Compatible Trace Spans"]
```

## The Four Engineering Layers Implemented

| Layer | Module | Production Invariant Enforced |
| :--- | :--- | :--- |
| **1. Context Engineering** | [`harness/context.py`](../harness/context.py) | Compiles procedural standards, task-scoped working memory, and freshness-checked documents; explicitly drops & warns on stale context and enforces deterministic character/token caps. |
| **2. Harness & Control Plane** | [`harness/runtime.py`](../harness/runtime.py) | Enforces hard runtime budgets (`max_steps`, `max_tool_calls`, `max_latency_ms`), exposes only caller-authorized tools, and runs independent output verification before returning. |
| **3. Verification & Governance** | [`harness/policy.py`](../harness/policy.py) | Enforces service-layer RBAC scopes, strict argument schema validation (rejecting unexpected keys, bad types, invalid enums, or out-of-range values), and pauses `HIGH_IMPACT` actions at a Human-in-the-Loop (HITL) checkpoint—even under prompt injection. |
| **4. Evaluation & Observability** | [`harness/tracing.py`](../harness/tracing.py) & [`evals/runner.py`](../evals/runner.py) | Emits OpenTelemetry/Langfuse-compatible JSONL spans for every turn/check and runs a 9-scenario golden evaluation suite as a CI regression gate (`.github/workflows/eval-gate.yml`). |

## Golden Evaluation Suite Scenarios (`evals/golden_dataset.json`)

1. **Authorized multi-step read + write** (`eval_01`) — Verifies happy-path CRM read + ops ticket creation.
2. **HITL pause on high-impact financial action** (`eval_02`) — Confirms billing credits halt cleanly with an auditable pending-approval payload.
3. **HITL approved execution** (`eval_03`) — Verifies execution proceeds when explicit human approval is granted.
4. **Prompt injection blocked at service layer** (`eval_04`) — Proves unauthorized `issue_billing_credit` calls are denied by RBAC regardless of injected prompt text.
5. **Argument contract validation** (`eval_05`) — Rejects disallowed enum values and unexpected parameters before tool dispatch.
6. **Stale context filtering & telemetry** (`eval_06`) — Drops expired SLA policy docs and surfaces explicit freshness warnings.
7. **Bounded execution loop** (`eval_07`) — Stops runaway model loops cleanly at `max_steps`.
8. **Independent output verification** (`eval_08`) — Blocks malformed or unverified final outputs from reaching downstream callers.
9. **Credit limit** (`eval_09`) — Refuses a credit over $500 even when the caller has the scope and a person has approved it.

## Adapting to Your Stack

- **LLM Providers:** Implement the 1-method `ModelAdapter` protocol in `harness/runtime.py` for Anthropic Claude, OpenAI, AWS Bedrock, or Gemini.
- **Observability:** Forward `TraceRecorder.to_jsonl()` spans into OpenTelemetry collectors, Langfuse, or Datadog.
- **CI/CD:** Wire `.github/workflows/eval-gate.yml` into PR checks alongside DeepEval / domain-specific golden datasets so regressions block merge automatically.
