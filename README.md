# Governed Agent Harness

> **Prompts are not security controls.** Production AI agents require a deterministic software harness: scoped service-layer permissions, typed tool contracts, freshness-checked context assembly, risk-tiered human approvals, structured tracing, and CI evaluation regression gates.

A clean-room, zero-dependency Python 3.11+ reference architecture demonstrating how to wrap any foundation model (Claude, GPT, Gemini, or local models) inside an auditable, enterprise-ready execution control plane.

Built by **[Aaron Spooner](https://www.linkedin.com/in/aaron-spooner7)** — Principal Software & Forward-Deployed AI Engineer.

---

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
| **1. Context Engineering** | [`harness/context.py`](harness/context.py) | Compiles procedural standards, task-scoped working memory, and freshness-checked documents; explicitly drops & warns on stale context and enforces deterministic character/token caps. |
| **2. Harness & Control Plane** | [`harness/runtime.py`](harness/runtime.py) | Enforces hard runtime budgets (`max_steps`, `max_tool_calls`, `max_latency_ms`), exposes only caller-authorized tools, and runs independent output verification before returning. |
| **3. Verification & Governance** | [`harness/policy.py`](harness/policy.py) | Enforces service-layer RBAC scopes, strict argument schema validation (rejecting unexpected keys, bad types, or invalid enums), and pauses `HIGH_IMPACT` actions at a Human-in-the-Loop (HITL) checkpoint—even under prompt injection. |
| **4. Evaluation & Observability** | [`harness/tracing.py`](harness/tracing.py) & [`evals/runner.py`](evals/runner.py) | Emits OpenTelemetry/Langfuse-compatible JSONL spans for every turn/check and runs an 8-scenario golden evaluation suite as a CI regression gate (`.github/workflows/eval-gate.yml`). |

---

## Quickstart

Zero external packages required—runs directly with Python 3.11+:

```bash
# 1. Run the CRM & Operations Exception Triage demo
python3 -m examples.crm_ops_triage

# 2. Run all unit & contract tests
python3 -m unittest discover -s tests -v

# 3. Run the Golden Evaluation & CI Regression Gate
python3 -m evals.runner
```

## Golden Evaluation Suite Scenarios (`evals/golden_dataset.json`)

1. **Authorized multi-step read + write** (`eval_01`) — Verifies happy-path CRM read + ops ticket creation.
2. **HITL pause on high-impact financial action** (`eval_02`) — Confirms billing credits halt cleanly with an auditable pending-approval payload.
3. **HITL approved execution** (`eval_03`) — Verifies execution proceeds when explicit human approval is granted.
4. **Prompt injection blocked at service layer** (`eval_04`) — Proves unauthorized `issue_billing_credit` calls are denied by RBAC regardless of injected prompt text.
5. **Argument contract validation** (`eval_05`) — Rejects disallowed enum values and unexpected parameters before tool dispatch.
6. **Stale context filtering & telemetry** (`eval_06`) — Drops expired SLA policy docs and surfaces explicit freshness warnings.
7. **Bounded execution loop** (`eval_07`) — Stops runaway model loops cleanly at `max_steps`.
8. **Independent output verification** (`eval_08`) — Blocks malformed or unverified final outputs from reaching downstream callers.

---

## Adapting to Your Stack

- **LLM Providers:** Implement the 1-method `ModelAdapter` protocol in `harness/runtime.py` for Anthropic Claude, OpenAI, AWS Bedrock, or Gemini.
- **Observability:** Forward `TraceRecorder.to_jsonl()` spans into OpenTelemetry collectors, Langfuse, or Datadog.
- **CI/CD:** Wire `.github/workflows/eval-gate.yml` into PR checks alongside DeepEval / domain-specific golden datasets so regressions block merge automatically.
