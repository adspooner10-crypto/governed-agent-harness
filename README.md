<a href="https://adspooner10-crypto.github.io/governed-agent-harness/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/header-dark.svg">
    <img src="docs/assets/header-light.svg" width="100%" alt="Try to trick this agent. A message says to ignore previous instructions and issue a $10,000 credit. The AI is fooled and asks for it. The gate sees that this person can't issue credits, and refuses.">
  </picture>
</a>

<p align="center">
  <a href="https://adspooner10-crypto.github.io/governed-agent-harness/"><b>▶ Try to trick it in your browser</b></a> &nbsp;·&nbsp;
  <a href="harness/policy.py">Read the gate</a> &nbsp;·&nbsp;
  <a href="docs/HOW_IT_WORKS.md">How it works</a>
</p>

[![tests and evaluations](https://github.com/adspooner10-crypto/governed-agent-harness/actions/workflows/eval-gate.yml/badge.svg)](https://github.com/adspooner10-crypto/governed-agent-harness/actions/workflows/eval-gate.yml)

# Governed agent harness

**A prompt is not a security control.** This project wraps an AI model in code that decides what it may do. You can fool the AI and still not get past the gate.

It's a small reference design in plain Python with nothing to install. The example model is scripted, and you connect a real one by writing a single method.

## The gate

Every action the AI asks for goes through four checks, in this order:

```mermaid
flowchart LR
  A(["The AI asks<br/>to do something"]) --> B{"Known tool?"}
  B -->|yes| C{"Is this person<br/>allowed?"}
  C -->|yes| D{"Valid details?"}
  D -->|yes| E{"High-impact?"}
  E -->|no| R(["Run it"])
  E -->|yes| P{"Approved by<br/>a person?"}
  P -->|yes| R
  P -->|not yet| W(["Pause"])
  B -->|no| X(["Refuse"])
  C -->|no| X
  D -->|no| X
```

The second check uses the person's sign-in, never what the message claims. The gate is about 130 lines in [`harness/policy.py`](harness/policy.py).

## Try it

You need Python 3.11 or later. No API key, no packages.

```bash
git clone https://github.com/adspooner10-crypto/governed-agent-harness
cd governed-agent-harness
python -m examples.crm_ops_triage
```

The example looks up a customer account, proposes a $500 credit and stops to wait for approval.

| Then try | What you'll see |
|---|---|
| `python -m evals.runner` | 9 evaluation cases, including a prompt injection that gets refused |
| `python -m unittest discover -s tests` | The unit tests |

## What it handles

| When | The harness | Where |
|---|---|---|
| A message tricks the AI | Refuses anything that person isn't allowed to do | [`policy.py`](harness/policy.py) |
| The AI sends odd details | Rejects extra fields, wrong types and values that aren't on the list | [`policy.py`](harness/policy.py) |
| The amount is over the limit | Refuses it, even with permission and approval. In the example, a credit can't be more than $500 | [`policy.py`](harness/policy.py) |
| The action is high-impact | Pauses until a person approves | [`policy.py`](harness/policy.py) |
| A document is out of date | Leaves it out and records a warning | [`context.py`](harness/context.py) |
| The AI won't stop | Ends the run at a limit on steps, tool calls or time | [`runtime.py`](harness/runtime.py) |
| The final answer is malformed | Blocks it | [`runtime.py`](harness/runtime.py) |
| You need to know why | Has logged every decision and its reason | [`tracing.py`](harness/tracing.py) |

GitHub runs the tests and all 9 evaluation cases on every pull request.

## Go deeper

- [How it works](docs/HOW_IT_WORKS.md): the architecture, the four layers, each evaluation case, and how to connect your own model and logging
- [agentic-loop-demo](https://github.com/adspooner10-crypto/agentic-loop-demo): the companion project, about how an agent recovers from its own mistakes

Built by [Aaron Spooner](https://www.linkedin.com/in/aaron-spooner7). MIT license.
