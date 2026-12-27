"""Structured OpenTelemetry-compatible tracing and audit log recorder."""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from .contracts import TraceSpan


class TraceRecorder:
    """Captures deterministic execution spans for observability and audit evidence."""

    def __init__(self, trace_id: str | None = None) -> None:
        self.trace_id = trace_id or uuid.uuid4().hex
        self._spans: list[TraceSpan] = []

    @contextmanager
    def span(self, name: str, **attributes: Any) -> Iterator[dict[str, Any]]:
        span_id = uuid.uuid4().hex[:16]
        attrs = dict(attributes)
        start = time.perf_counter()
        status = "ok"
        try:
            yield attrs
        except Exception as exc:
            status = "error"
            attrs["error.type"] = type(exc).__name__
            attrs["error.message"] = str(exc)
            raise
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            self._spans.append(
                TraceSpan(
                    trace_id=self.trace_id,
                    span_id=span_id,
                    name=name,
                    status=status,
                    duration_ms=round(elapsed_ms, 3),
                    attributes=attrs,
                )
            )

    @property
    def spans(self) -> tuple[TraceSpan, ...]:
        return tuple(self._spans)

    def to_jsonl(self) -> str:
        """Export spans in JSON Lines format compatible with OTel / Langfuse ingestion."""
        return "\n".join(
            json.dumps(
                {
                    "trace_id": s.trace_id,
                    "span_id": s.span_id,
                    "name": s.name,
                    "status": s.status,
                    "duration_ms": s.duration_ms,
                    "attributes": dict(s.attributes),
                },
                sort_keys=True,
            )
            for s in self._spans
        )
