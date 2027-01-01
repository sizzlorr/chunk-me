"""Arena SSE line parser and run accumulator."""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

from chunk_me.bench.errors import BenchClientError
from chunk_me.schemas.arena import (
    ArenaRunRead,
    ArenaStreamRequest,
    RetrievalSnapshot,
    SideMetrics,
)
from chunk_me.schemas.evals import ArenaEvalResult


class SseRunAccumulator:
    """Builds a fallback ``ArenaRunRead`` directly from parsed Arena SSE frames."""

    def __init__(self, request: ArenaStreamRequest) -> None:
        self.request = request
        self.run_id: UUID | None = None
        self.created_at: datetime = datetime.now(tz=UTC)
        self.retrieval_a: RetrievalSnapshot | None = None
        self.retrieval_b: RetrievalSnapshot | None = None
        self.parts_a: list[str] = []
        self.parts_b: list[str] = []
        self.metrics_a: SideMetrics | None = None
        self.metrics_b: SideMetrics | None = None
        self.eval_result: ArenaEvalResult | None = None
        self.langfuse_trace_id: str | None = None
        self.langfuse_trace_url: str | None = None
        self.errors_by_side: dict[str, str] = {}
        self.done_received: bool = False

    def apply_event(self, event_name: str, data_raw: str) -> None:
        """Apply one parsed SSE event payload to the accumulated run state."""
        if event_name == "done":
            self.done_received = True
        if not data_raw:
            return
        payload = json.loads(data_raw)
        if not isinstance(payload, dict):
            return

        if event_name == "run_started":
            self.run_id = UUID(str(payload["run_id"]))
            raw_created = payload.get("created_at")
            if isinstance(raw_created, str) and raw_created:
                self.created_at = datetime.fromisoformat(raw_created)
        elif event_name == "retrieval":
            side = str(payload.get("side", ""))
            snapshot_data = {k: v for k, v in payload.items() if k != "side"}
            snapshot = RetrievalSnapshot.model_validate(snapshot_data)
            if side in {"shared", "a"}:
                self.retrieval_a = snapshot
            elif side == "b":
                self.retrieval_b = snapshot
        elif event_name == "delta":
            side = str(payload.get("side", ""))
            text = str(payload.get("text", ""))
            if side == "a":
                self.parts_a.append(text)
            elif side == "b":
                self.parts_b.append(text)
        elif event_name == "metrics":
            metrics = SideMetrics.model_validate(payload)
            if metrics.side == "a":
                self.metrics_a = metrics
            else:
                self.metrics_b = metrics
        elif event_name == "eval_result":
            self.eval_result = ArenaEvalResult.model_validate(payload)
        elif event_name == "error":
            side = str(payload.get("side", "global"))
            message = str(payload.get("message", "Unknown Arena streaming error."))
            if side == "global":
                raise BenchClientError(f"Arena stream failed: {message}")
            self.errors_by_side[side] = message
        elif event_name == "done":
            raw_tid = payload.get("langfuse_trace_id")
            raw_turl = payload.get("langfuse_trace_url")
            if isinstance(raw_tid, str) and raw_tid:
                self.langfuse_trace_id = raw_tid
            if isinstance(raw_turl, str) and raw_turl:
                self.langfuse_trace_url = raw_turl

    def to_arena_run_read(self) -> ArenaRunRead:
        """Finalize accumulated SSE frames into an ``ArenaRunRead`` fallback record."""
        if not self.done_received:
            raise BenchClientError("Arena SSE stream ended before receiving 'done' event.")
        if self.run_id is None or self.retrieval_a is None:
            raise BenchClientError("Arena SSE stream ended without run_started/retrieval frames.")
        cfg_a, cfg_b = self.request.resolved_configs()
        model_b = self.request.model_b or self.request.model_a
        metrics_a = self.metrics_a or SideMetrics(
            side="a",
            model=self.request.model_a,
            error=self.errors_by_side.get("a"),
        )
        metrics_b = self.metrics_b or SideMetrics(
            side="b",
            model=model_b,
            error=self.errors_by_side.get("b"),
        )
        return ArenaRunRead(
            id=self.run_id,
            document_id=self.request.document_id,
            mode=self.request.mode,
            query=self.request.query,
            index_a_id=self.request.index_a_id,
            index_b_id=self.request.index_b_id,
            model_a=self.request.model_a,
            model_b=model_b,
            retrieval_a=self.retrieval_a,
            retrieval_b=self.retrieval_b,
            response_a="".join(self.parts_a),
            response_b="".join(self.parts_b),
            metrics_a=metrics_a,
            metrics_b=metrics_b,
            eval_result=self.eval_result,
            config_a=cfg_a,
            config_b=cfg_b,
            batch_id=self.request.batch_id,
            batch_index=self.request.batch_index,
            batch_size=self.request.batch_size,
            langfuse_trace_id=self.langfuse_trace_id,
            langfuse_trace_url=self.langfuse_trace_url,
            created_at=self.created_at,
        )


async def consume_sse_lines(
    lines: AsyncIterator[str],
    accumulator: SseRunAccumulator,
) -> None:
    """Parse raw SSE lines into events and feed them into ``accumulator``."""
    event_name = "message"
    data_lines: list[str] = []
    async for raw_line in lines:
        line = raw_line.rstrip("\r")
        if line == "":
            if data_lines or event_name == "done":
                accumulator.apply_event(event_name, "\n".join(data_lines))
            event_name = "message"
            data_lines = []
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines or event_name == "done":
        accumulator.apply_event(event_name, "\n".join(data_lines))
