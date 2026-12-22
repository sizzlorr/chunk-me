"""Per-side custom instruction resolution and Arena snapshot helpers."""

from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.schemas.arena import SidePipelineConfig
from chunk_me.schemas.documents import normalize_custom_instructions
from chunk_me.services.arena import repository


def resolve_side_instructions(
    side_cfg: SidePipelineConfig,
    shared_instructions: str | None,
) -> str | None:
    """Resolve effective custom instructions for one Arena side.

    Precedence:
    1. ``use_custom_instructions=False`` -> ``None``.
    2. Non-empty ``side_cfg.custom_instructions`` override -> that override.
    3. Non-empty ``shared_instructions`` document baseline -> shared value.
    4. Otherwise ``None``.
    """
    if not side_cfg.use_custom_instructions:
        return None
    override = normalize_custom_instructions(side_cfg.custom_instructions)
    if override is not None:
        return override
    return normalize_custom_instructions(shared_instructions)


def snapshot_side_configs(
    cfg_a: SidePipelineConfig,
    cfg_b: SidePipelineConfig,
    shared_instructions: str | None,
) -> tuple[SidePipelineConfig, SidePipelineConfig]:
    """Snapshot resolved effective ``custom_instructions`` onto Side A and Side B configs."""
    eff_a = resolve_side_instructions(cfg_a, shared_instructions)
    eff_b = resolve_side_instructions(cfg_b, shared_instructions)
    return (
        cfg_a.model_copy(update={"custom_instructions": eff_a}),
        cfg_b.model_copy(update={"custom_instructions": eff_b}),
    )


async def resolve_and_snapshot_configs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    document_id: UUID,
    session_id: str,
    request_instructions: str | None,
    request_instructions_provided: bool = False,
    cfg_a: SidePipelineConfig,
    cfg_b: SidePipelineConfig,
    logger: structlog.stdlib.BoundLogger,
) -> tuple[SidePipelineConfig, SidePipelineConfig]:
    """Load fallback document instructions when omitted on request and snapshot both sides."""
    shared = (
        request_instructions
        if request_instructions_provided or request_instructions is not None
        else await repository.load_document_custom_instructions(
            session_factory,
            document_id=document_id,
            session_id=session_id,
            logger=logger,
        )
    )
    return snapshot_side_configs(cfg_a, cfg_b, shared)
