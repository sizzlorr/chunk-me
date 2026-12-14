"""Passcode authentication and Bearer JWT session inspection routes."""

from fastapi import APIRouter, Depends, HTTPException, status

from chunk_me.core.config import Settings
from chunk_me.core.rate_limit import require_ip_rate_limit
from chunk_me.core.security import (
    create_access_token,
    get_app_settings,
    get_current_session,
    verify_passcode,
)
from chunk_me.schemas.auth import LoginRequest, SessionClaims, TokenResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[
        Depends(require_ip_rate_limit("auth_login", limit=6, window_seconds=60, fail_closed=True))
    ],
)
async def login(
    payload: LoginRequest,
    settings: Settings = Depends(get_app_settings),
) -> TokenResponse:
    """Exchange a valid demo/admin passcode for a signed Bearer JWT."""
    role = verify_passcode(payload.passcode, settings)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access passcode",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token, claims = create_access_token(settings=settings, role=role)
    return TokenResponse(
        access_token=token,
        expires_in=settings.jwt_ttl_hours * 3600,
        session_id=claims.session_id,
        role=claims.role,
    )


@router.get("/me", response_model=SessionClaims)
async def read_current_session(
    session: SessionClaims = Depends(get_current_session),
) -> SessionClaims:
    """Return the verified claims for the active Bearer session."""
    return session
