"""Multiplexed SSE proof-of-concept using asyncio.TaskGroup and asyncio.Queue."""

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from chunk_me.core.rate_limit import require_session_rate_limit
from chunk_me.core.security import get_current_session
from chunk_me.schemas.auth import SessionClaims

router = APIRouter(prefix="/sse", tags=["sse-demo"])


def format_sse_event(event: str, data: dict[str, object]) -> str:
    """Serialize a named SSE frame using compact JSON payload encoding."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _produce_side(
    *,
    side: Literal["a", "b"],
    chunks: int,
    delay_ms: int,
    should_fail: bool,
    queue: asyncio.Queue[tuple[str, dict[str, object]] | None],
) -> None:
    """Emit simulated stream chunks onto the shared queue with per-side error isolation."""
    event_name = f"stream_{side}_chunk"
    try:
        for index in range(1, chunks + 1):
            if should_fail and index == max(1, chunks // 2):
                raise RuntimeError(f"Simulated provider failure on side {side.upper()}")
            if delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000)
            await queue.put(
                (
                    event_name,
                    {
                        "side": side,
                        "seq": index,
                        "text": f"Side {side.upper()} token #{index}",
                    },
                )
            )
    except Exception as exc:
        # Catch per-side failures inside the producer task so sibling streams inside
        # asyncio.TaskGroup continue running to completion.
        await queue.put(("error", {"side": side, "message": str(exc)}))


async def _run_multiplexed_demo(
    *,
    session_id: str,
    chunks: int,
    delay_ms: int,
    fail_side: Literal["a", "b"] | None,
) -> AsyncIterator[str]:
    """Stream interleaved SSE frames from two concurrent producers."""
    queue: asyncio.Queue[tuple[str, dict[str, object]] | None] = asyncio.Queue(maxsize=64)

    async def coordinate() -> None:
        try:
            async with asyncio.TaskGroup() as tg:
                tg.create_task(
                    _produce_side(
                        side="a",
                        chunks=chunks,
                        delay_ms=delay_ms,
                        should_fail=fail_side == "a",
                        queue=queue,
                    )
                )
                tg.create_task(
                    _produce_side(
                        side="b",
                        chunks=chunks,
                        delay_ms=delay_ms,
                        should_fail=fail_side == "b",
                        queue=queue,
                    )
                )
            await queue.put(("done", {"status": "complete", "session_id": session_id}))
        finally:
            await queue.put(None)

    coordinator_task = asyncio.create_task(coordinate())
    try:
        while True:
            item = await queue.get()
            if item is None:
                break
            event_name, payload = item
            yield format_sse_event(event_name, payload)
    finally:
        if not coordinator_task.done():
            coordinator_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await coordinator_task


@router.get(
    "/demo",
    dependencies=[Depends(require_session_rate_limit("sse_demo"))],
)
async def sse_demo(
    chunks: int = Query(default=4, ge=1, le=20),
    delay_ms: int = Query(default=10, ge=0, le=500),
    fail_side: Literal["a", "b"] | None = Query(default=None),
    session: SessionClaims = Depends(get_current_session),
) -> StreamingResponse:
    """Stream concurrent Side A and Side B events over a single SSE connection."""
    generator = _run_multiplexed_demo(
        session_id=session.session_id,
        chunks=chunks,
        delay_ms=delay_ms,
        fail_side=fail_side,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
