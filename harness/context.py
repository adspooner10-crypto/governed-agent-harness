"""Context engineering and bounded working-memory assembly.

Assembles high-signal inference context from three distinct layers:
  1. Procedural instructions (repository / policy standards)
  2. Task-scoped working context (current request & verified state)
  3. Freshness-checked semantic / historical documents

Stale documents are flagged explicitly rather than silently injected, and total
context is deterministically capped to prevent context bloat and token drift.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from .contracts import ContextDocument


@dataclass(frozen=True)
class AssembledContext:
    prompt_bundle: str
    included_doc_ids: tuple[str, ...]
    stale_warnings: tuple[str, ...]
    truncated: bool
    char_count: int


class ContextAssembler:
    """Deterministic context compiler with freshness validation and token budgeting."""

    def __init__(self, max_chars: int = 6000) -> None:
        self._max_chars = max_chars

    def assemble(
        self,
        procedural_rules: Sequence[str],
        task_input: str,
        working_memory: Mapping[str, object],
        documents: Sequence[ContextDocument] = (),
        drop_stale: bool = True,
    ) -> AssembledContext:
        sections: list[str] = []
        included_ids: list[str] = []
        stale_warnings: list[str] = []

        if procedural_rules:
            rules_block = "\n".join(f"- {rule}" for rule in procedural_rules)
            sections.append(f"[PROCEDURAL_STANDARDS]\n{rules_block}")

        sections.append(f"[TASK_INPUT]\n{task_input}")

        if working_memory:
            mem_lines = [f"{k}: {v}" for k, v in sorted(working_memory.items())]
            sections.append("[WORKING_MEMORY]\n" + "\n".join(mem_lines))

        fresh_docs: list[str] = []
        for doc in documents:
            if doc.age_hours > doc.max_freshness_hours:
                stale_warnings.append(
                    f"stale_context:{doc.doc_id}:age={doc.age_hours:.1f}h>max={doc.max_freshness_hours:.1f}h"
                )
                if drop_stale:
                    continue
            included_ids.append(doc.doc_id)
            fresh_docs.append(f"[{doc.doc_id} | {doc.source}]\n{doc.content}")

        if fresh_docs:
            sections.append("[RETRIEVED_CONTEXT]\n" + "\n\n".join(fresh_docs))

        bundle = "\n\n".join(sections)
        truncated = False
        if len(bundle) > self._max_chars:
            bundle = bundle[: self._max_chars - 24] + "\n...[CONTEXT_TRUNCATED]"
            truncated = True

        return AssembledContext(
            prompt_bundle=bundle,
            included_doc_ids=tuple(included_ids),
            stale_warnings=tuple(stale_warnings),
            truncated=truncated,
            char_count=len(bundle),
        )
