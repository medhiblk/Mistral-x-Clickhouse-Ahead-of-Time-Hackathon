"""Langfuse observability & HITL annotation tracer (Slice 4).

Supports both live Langfuse Cloud (v3/v5+ OTel AND v2 SDKs) and an automatic local
JSONL audit trail (`logs/traces.jsonl`) so tests and offline demos never break.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.contracts import HitlDecision
from src.evals import CodeEvalResult, estimate_mistral_cost_usd

logger = logging.getLogger(__name__)
LOCAL_TRACE_LOG = Path(__file__).resolve().parent.parent / "logs" / "traces.jsonl"


@dataclass
class SpanRecord:
    """In-memory span summary displayed in the UI and mirrored to Langfuse."""

    name: str
    kind: str  # span | generation | score
    model: str | None = None
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    input_summary: Any = None
    output_summary: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


class RunTracer:
    """Single-run Langfuse tracer capturing spans, SQL queries, LLM cost, and code evals."""

    def __init__(
        self,
        name: str,
        run_id: str,
        metadata: dict[str, Any] | None = None,
        enable_remote: bool = True,
    ) -> None:
        self.name = name
        self.run_id = run_id
        self.trace_id = uuid.uuid4().hex
        self.metadata = metadata or {}
        self.started_at = time.perf_counter()
        self.spans: list[SpanRecord] = []
        self.scores: list[CodeEvalResult] = []
        self.total_cost_usd: float = 0.0
        self.total_input_tokens: int = 0
        self.total_output_tokens: int = 0
        self._langfuse: Any = None
        self._remote_trace: Any = None
        self._sdk_mode: str = "local_only"

        if enable_remote and os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
            self._init_remote_langfuse()

    def _init_remote_langfuse(self) -> None:
        try:
            from langfuse import Langfuse  # type: ignore[import-not-found]

            client = Langfuse(
                public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
                secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
                host=os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"),
            )
            self._langfuse = client
            if hasattr(client, "start_as_current_observation"):
                # Langfuse v5 OTel client
                self._root_ctx = client.start_as_current_observation(
                    name=self.name,
                    as_type="agent",
                    input={"run_id": self.run_id, **self.metadata},
                )
                self._root_span = self._root_ctx.__enter__()
                if hasattr(client, "get_current_trace_id"):
                    cur_tid = client.get_current_trace_id()
                    if cur_tid:
                        self.trace_id = str(cur_tid)
                if hasattr(client, "set_current_trace_as_public"):
                    client.set_current_trace_as_public()
                self._sdk_mode = "langfuse_v5"
                return
            if hasattr(client, "trace"):
                self._remote_trace = client.trace(
                    id=self.trace_id,
                    name=self.name,
                    metadata={"run_id": self.run_id, **self.metadata},
                )
                self._sdk_mode = "langfuse_v2"
        except (ImportError, OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            self.metadata["langfuse_init_warning"] = str(exc)
            logger.warning("Langfuse init fallback to local log: %s", exc)
            self._sdk_mode = "local_fallback"

    @property
    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self.started_at) * 1000.0, 2)

    @property
    def langfuse_url(self) -> str:
        if self._langfuse is not None and hasattr(self._langfuse, "get_trace_url"):
            try:
                url = self._langfuse.get_trace_url(trace_id=self.trace_id)
                if url:
                    return str(url)
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
                pass
        host = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com").rstrip("/")
        return f"{host}/trace/{self.trace_id}"

    def log_span(
        self,
        name: str,
        input_data: Any,
        output_data: Any,
        latency_ms: float = 0.0,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        record = SpanRecord(
            name=name,
            kind="span",
            latency_ms=round(latency_ms, 2),
            input_summary=input_data,
            output_summary=output_data,
            metadata=metadata or {},
        )
        self.spans.append(record)

        if self._sdk_mode == "langfuse_v2" and self._remote_trace is not None:
            self._remote_trace.span(
                name=name,
                input=input_data,
                output=output_data,
                metadata=metadata or {},
            )
        elif self._sdk_mode in {"langfuse_v3", "langfuse_v5"} and self._langfuse is not None:
            try:
                with self._langfuse.start_as_current_observation(
                    name=name,
                    trace_context={"trace_id": self.trace_id},
                    input=input_data,
                    metadata={"run_id": self.run_id, **(metadata or {})},
                ) as obs:
                    obs.update(output=output_data)
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.warning("Langfuse v3 span failed: %s", exc)

    def log_generation(
        self,
        name: str,
        model: str,
        input_data: Any,
        output_data: Any,
        input_tokens: int,
        output_tokens: int,
        latency_ms: float = 0.0,
        metadata: dict[str, Any] | None = None,
    ) -> float:
        cost = estimate_mistral_cost_usd(model, input_tokens, output_tokens)
        self.total_cost_usd = round(self.total_cost_usd + cost, 6)
        self.total_input_tokens += max(0, input_tokens)
        self.total_output_tokens += max(0, output_tokens)

        self.spans.append(
            SpanRecord(
                name=name,
                kind="generation",
                model=model,
                latency_ms=round(latency_ms, 2),
                cost_usd=cost,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                input_summary=input_data,
                output_summary=output_data,
                metadata=metadata or {},
            )
        )

        if self._sdk_mode == "langfuse_v2" and self._remote_trace is not None:
            self._remote_trace.generation(
                name=name,
                model=model,
                input=input_data,
                output=output_data,
                usage={
                    "input": input_tokens,
                    "output": output_tokens,
                    "total": input_tokens + output_tokens,
                    "total_cost": cost,
                },
                metadata=metadata or {},
            )
        elif self._sdk_mode in {"langfuse_v3", "langfuse_v5"} and self._langfuse is not None:
            try:
                with self._langfuse.start_as_current_observation(
                    name=name,
                    as_type="generation",
                    model=model,
                    input=input_data,
                    metadata={"run_id": self.run_id, "cost_usd": cost, **(metadata or {})},
                ) as gen:
                    gen.update(
                        output=output_data,
                        usage_details={
                            "input": input_tokens,
                            "output": output_tokens,
                            "total": input_tokens + output_tokens,
                        },
                    )
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.warning("Langfuse v3 generation failed: %s", exc)
        return cost

    def log_score(self, result: CodeEvalResult) -> None:
        self.scores.append(result)
        self.spans.append(
            SpanRecord(
                name=f"score:{result.name}",
                kind="score",
                output_summary={"value": result.value, "comment": result.comment},
            )
        )
        self._push_remote_score(
            trace_id=self.trace_id,
            name=result.name,
            value=result.value,
            data_type=result.data_type,
            comment=result.comment,
        )

    def record_hitl_annotation(
        self,
        decision: HitlDecision,
        operator_note: str = "",
    ) -> CodeEvalResult:
        """Slide 17 HITL gate: push an explicit human ANNOTATION score to Langfuse."""
        numeric_map: dict[HitlDecision, float] = {
            "APPROVED": 1.0,
            "REDUCED": 0.5,
            "REJECTED": 0.0,
            "PENDING": 0.0,
        }
        comment = f"HITL decision={decision}. {operator_note}".strip()
        score = CodeEvalResult(
            name="hitl_operator_approval",
            value=numeric_map[decision],
            data_type="NUMERIC",
            comment=comment,
        )
        self.scores.append(score)
        self._push_remote_score(
            trace_id=self.trace_id,
            name=score.name,
            value=score.value,
            data_type="NUMERIC",
            comment=comment,
            metadata={
                "score_source": "ANNOTATION",
                "hitl_decision": decision,
                "operator_note": operator_note,
            },
        )
        return score

    def _push_remote_score(
        self,
        trace_id: str,
        name: str,
        value: float,
        data_type: str,
        comment: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if self._langfuse is None:
            return
        try:
            if hasattr(self._langfuse, "create_score"):
                kwargs: dict[str, Any] = {
                    "trace_id": trace_id,
                    "name": name,
                    "value": value,
                    "data_type": data_type,
                    "comment": comment,
                }
                if metadata:
                    kwargs["metadata"] = metadata
                self._langfuse.create_score(**kwargs)
            elif hasattr(self._langfuse, "score"):
                self._langfuse.score(
                    trace_id=trace_id,
                    name=name,
                    value=value,
                    data_type=data_type,
                    comment=comment,
                )
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.warning("Langfuse remote score failed: %s", exc)

    def flush(self, persist_local: bool = True) -> dict[str, Any]:
        """Close active root observation, flush remote Langfuse buffers, and mirror local JSONL."""
        if getattr(self, "_root_ctx", None) is not None:
            try:
                if getattr(self, "_root_span", None) is not None:
                    self._root_span.update(
                        output={
                            "total_cost_usd": self.total_cost_usd,
                            "elapsed_ms": self.elapsed_ms,
                            "scores": [s.name for s in self.scores],
                        }
                    )
                self._root_ctx.__exit__(None, None, None)
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.warning("Langfuse root span close failed: %s", exc)
            finally:
                self._root_ctx = None
                self._root_span = None

        if self._langfuse is not None and hasattr(self._langfuse, "flush"):
            try:
                self._langfuse.flush()
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.warning("Langfuse flush failed: %s", exc)

        summary = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "run_id": self.run_id,
            "trace_id": self.trace_id,
            "langfuse_url": self.langfuse_url,
            "sdk_mode": self._sdk_mode,
            "elapsed_ms": self.elapsed_ms,
            "total_cost_usd": self.total_cost_usd,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "scores": [
                {"name": s.name, "value": s.value, "data_type": s.data_type, "comment": s.comment}
                for s in self.scores
            ],
            "span_count": len(self.spans),
        }

        if persist_local:
            LOCAL_TRACE_LOG.parent.mkdir(parents=True, exist_ok=True)
            with LOCAL_TRACE_LOG.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(summary, default=str) + "\n")
        return summary
