"""CRUD API endpoints for reusable chunking and pipeline configuration presets."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.database import get_db_session
from chunk_me.core.rate_limit import require_ip_rate_limit, require_session_rate_limit
from chunk_me.core.security import get_current_session
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.presets import (
    ConfigPresetCreate,
    ConfigPresetRead,
    ConfigPresetUpdate,
    PresetKind,
)
from chunk_me.services.presets import (
    PresetLimitExceededError,
    PresetNotFoundError,
    PresetPermissionError,
    PresetValidationError,
    create_preset,
    delete_preset,
    list_presets,
    update_preset,
)

router = APIRouter(prefix="/presets", tags=["presets"])


@router.get("", response_model=list[ConfigPresetRead])
async def list_config_presets(
    kind: PresetKind | None = Query(default=None),
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> list[ConfigPresetRead]:
    """List public presets plus private presets owned by the active session."""
    return await list_presets(db, session=session, kind=kind)


@router.post(
    "",
    response_model=ConfigPresetRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            require_session_rate_limit(
                "presets_write", limit=30, window_seconds=60, fail_closed=True
            )
        ),
        Depends(
            require_ip_rate_limit("presets_write", limit=30, window_seconds=60, fail_closed=True)
        ),
    ],
)
async def create_config_preset(
    payload: ConfigPresetCreate,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> ConfigPresetRead:
    """Create a new document-agnostic chunking or pipeline preset."""
    try:
        return await create_preset(db, session=session, payload=payload)
    except PresetPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except PresetLimitExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except PresetValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.patch(
    "/{preset_id}",
    response_model=ConfigPresetRead,
    dependencies=[
        Depends(
            require_session_rate_limit(
                "presets_write", limit=30, window_seconds=60, fail_closed=True
            )
        ),
        Depends(
            require_ip_rate_limit("presets_write", limit=30, window_seconds=60, fail_closed=True)
        ),
    ],
)
async def update_config_preset(
    preset_id: UUID,
    payload: ConfigPresetUpdate,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> ConfigPresetRead:
    """Update a preset's name, description, visibility, or config payload."""
    try:
        return await update_preset(db, session=session, preset_id=preset_id, payload=payload)
    except PresetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PresetPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except PresetValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.delete(
    "/{preset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        Depends(
            require_session_rate_limit(
                "presets_write", limit=30, window_seconds=60, fail_closed=True
            )
        ),
        Depends(
            require_ip_rate_limit("presets_write", limit=30, window_seconds=60, fail_closed=True)
        ),
    ],
)
async def delete_config_preset(
    preset_id: UUID,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Delete a preset owned by the active session (or any preset for admin)."""
    try:
        await delete_preset(db, session=session, preset_id=preset_id)
    except PresetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PresetPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
