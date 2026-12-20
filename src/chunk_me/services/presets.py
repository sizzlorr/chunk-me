"""Business logic for document-agnostic chunking and pipeline configuration presets."""

from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.logging import get_logger
from chunk_me.db.models import ConfigPreset
from chunk_me.schemas.arena import SidePipelineConfig
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.chunking import ChunkingConfigAdapter
from chunk_me.schemas.presets import (
    PIPELINE_CONFIG_ADAPTER,
    ChunkingPresetCreate,
    ChunkingPresetRead,
    ConfigPresetRead,
    ConfigPresetUpdate,
    PipelinePresetCreate,
    PipelinePresetRead,
    PresetKind,
    validate_preset_config,
)

_LOGGER = get_logger(__name__)
MAX_PRESETS_PER_SESSION = 50


class PresetNotFoundError(LookupError):
    """Raised when a preset does not exist or is not visible to the active session."""


class PresetPermissionError(PermissionError):
    """Raised when a session attempts an unauthorized preset mutation."""


class PresetValidationError(ValueError):
    """Raised when a preset config payload does not match its preset kind."""


class PresetLimitExceededError(RuntimeError):
    """Raised when a non-admin session exceeds ``MAX_PRESETS_PER_SESSION``."""


def _is_owner(row: ConfigPreset, session: SessionClaims) -> bool:
    return session.role == "admin" or (
        row.session_id is not None and row.session_id == session.session_id
    )


def _to_preset_read(row: ConfigPreset, *, session: SessionClaims) -> ConfigPresetRead:
    if row.kind == "chunking":
        chunk_config = ChunkingConfigAdapter.validate_python(row.config)
        return ChunkingPresetRead(
            id=row.id,
            name=row.name,
            description=row.description,
            is_public=row.is_public,
            is_owner=_is_owner(row, session),
            config=chunk_config,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
    pipeline_config: SidePipelineConfig = PIPELINE_CONFIG_ADAPTER.validate_python(row.config)
    return PipelinePresetRead(
        id=row.id,
        name=row.name,
        description=row.description,
        is_public=row.is_public,
        is_owner=_is_owner(row, session),
        config=pipeline_config,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _load_visible_preset(
    db: AsyncSession,
    *,
    preset_id: UUID,
    session: SessionClaims,
) -> ConfigPreset:
    stmt = select(ConfigPreset).where(ConfigPreset.id == preset_id)
    if session.role != "admin":
        stmt = stmt.where(
            ConfigPreset.is_public.is_(True) | (ConfigPreset.session_id == session.session_id)
        )
    row = await db.scalar(stmt)
    if row is None:
        raise PresetNotFoundError(f"Preset {preset_id} was not found.")
    return row


async def list_presets(
    db: AsyncSession,
    *,
    session: SessionClaims,
    kind: PresetKind | None = None,
) -> list[ConfigPresetRead]:
    """List public presets plus private presets owned by the active session."""
    stmt = select(ConfigPreset).where(
        ConfigPreset.is_public.is_(True) | (ConfigPreset.session_id == session.session_id)
    )
    if kind is not None:
        stmt = stmt.where(ConfigPreset.kind == kind)
    stmt = stmt.order_by(
        ConfigPreset.is_public.desc(),
        ConfigPreset.updated_at.desc(),
        ConfigPreset.id.desc(),
    )
    rows = list((await db.scalars(stmt)).all())
    results: list[ConfigPresetRead] = []
    for row in rows:
        try:
            results.append(_to_preset_read(row, session=session))
        except ValidationError as exc:
            _LOGGER.warning(
                "skipping_invalid_config_preset",
                preset_id=str(row.id),
                kind=row.kind,
                error=str(exc),
            )
    return results


async def create_preset(
    db: AsyncSession,
    *,
    session: SessionClaims,
    payload: ChunkingPresetCreate | PipelinePresetCreate,
) -> ConfigPresetRead:
    """Create a new chunking or pipeline configuration preset."""
    if payload.is_public and session.role != "admin":
        raise PresetPermissionError("Only admin sessions can publish public presets.")

    if session.role != "admin":
        count_stmt = (
            select(func.count())
            .select_from(ConfigPreset)
            .where(ConfigPreset.session_id == session.session_id)
        )
        existing_count = int(await db.scalar(count_stmt) or 0)
        if existing_count >= MAX_PRESETS_PER_SESSION:
            raise PresetLimitExceededError(
                f"Maximum limit of {MAX_PRESETS_PER_SESSION} saved presets per session reached."
            )

    try:
        validated_config = validate_preset_config(payload.kind, payload.config)
    except ValidationError as exc:
        raise PresetValidationError(str(exc)) from exc

    row = ConfigPreset(
        session_id=session.session_id,
        is_public=payload.is_public,
        kind=payload.kind,
        name=payload.name,
        description=payload.description,
        config=validated_config.model_dump(mode="json"),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_preset_read(row, session=session)


async def update_preset(
    db: AsyncSession,
    *,
    session: SessionClaims,
    preset_id: UUID,
    payload: ConfigPresetUpdate,
) -> ConfigPresetRead:
    """Update an existing preset owned by the active session (or any preset for admin)."""
    row = await _load_visible_preset(db, preset_id=preset_id, session=session)
    if not _is_owner(row, session):
        raise PresetPermissionError("You do not have permission to edit this preset.")

    if payload.is_public is not None:
        if payload.is_public and session.role != "admin":
            raise PresetPermissionError("Only admin sessions can publish public presets.")
        row.is_public = payload.is_public

    if payload.name is not None:
        row.name = payload.name
    if payload.description is not None:
        row.description = payload.description
    if payload.config is not None:
        kind: PresetKind = "chunking" if row.kind == "chunking" else "pipeline"
        try:
            validated_config = validate_preset_config(kind, payload.config)
        except ValidationError as exc:
            raise PresetValidationError(
                f"Config payload does not match preset kind '{kind}': {exc}"
            ) from exc
        row.config = validated_config.model_dump(mode="json")

    await db.commit()
    await db.refresh(row)
    return _to_preset_read(row, session=session)


async def delete_preset(
    db: AsyncSession,
    *,
    session: SessionClaims,
    preset_id: UUID,
) -> None:
    """Delete an existing preset owned by the active session (or any preset for admin)."""
    row = await _load_visible_preset(db, preset_id=preset_id, session=session)
    if not _is_owner(row, session):
        raise PresetPermissionError("You do not have permission to delete this preset.")
    await db.delete(row)
    await db.commit()
