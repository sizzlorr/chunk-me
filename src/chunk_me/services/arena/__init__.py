"""Dual-mode parallel Arena service with multiplexed asyncio.TaskGroup SSE streaming."""

from chunk_me.services.arena.instructions import (
    resolve_side_instructions,
    snapshot_side_configs,
)
from chunk_me.services.arena.prompts import (
    build_grounded_rag_prompt,
    format_sse_event,
    order_chunks_for_context,
)
from chunk_me.services.arena.repository import ArenaRunNotFoundError
from chunk_me.services.arena.service import ArenaService

__all__ = [
    "ArenaRunNotFoundError",
    "ArenaService",
    "build_grounded_rag_prompt",
    "format_sse_event",
    "order_chunks_for_context",
    "resolve_side_instructions",
    "snapshot_side_configs",
]
