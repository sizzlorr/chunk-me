"""Passcode verification and signed Bearer JWT authentication."""

import hmac
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import uuid4

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError

from chunk_me.core.config import Settings
from chunk_me.schemas.auth import SessionClaims, SessionRole

_bearer_scheme = HTTPBearer(auto_error=False)
ADMIN_SESSION_ID = "admin"


def get_app_settings(request: Request) -> Settings:
    """Retrieve the active Settings instance stored on FastAPI application state."""
    return cast(Settings, request.app.state.settings)


def verify_passcode(passcode: str, settings: Settings) -> SessionRole | None:
    """Validate an incoming passcode in constant time and return its session role."""
    if settings.admin_passcode is not None:
        admin_secret = settings.admin_passcode.get_secret_value()
        if admin_secret and hmac.compare_digest(passcode, admin_secret):
            return "admin"

    if settings.demo_passcode is not None:
        demo_secret = settings.demo_passcode.get_secret_value()
        if demo_secret and hmac.compare_digest(passcode, demo_secret):
            return "demo"

    return None


def get_jwt_ttl_hours(settings: Settings, role: SessionRole) -> int:
    """Return the effective JWT lifetime in hours for ``role``."""
    if role == "admin":
        return min(settings.admin_jwt_ttl_hours, settings.jwt_ttl_hours)
    return settings.jwt_ttl_hours


def create_access_token(
    settings: Settings,
    role: SessionRole,
    session_id: str | None = None,
) -> tuple[str, SessionClaims]:
    """Mint a signed HS256 Bearer JWT scoped to an isolated session ID."""
    now = datetime.now(tz=UTC)
    iat = int(now.timestamp())
    ttl_hours = get_jwt_ttl_hours(settings, role)
    exp = int((now + timedelta(hours=ttl_hours)).timestamp())
    resolved_session_id = session_id or (ADMIN_SESSION_ID if role == "admin" else str(uuid4()))

    claims = SessionClaims(
        sub=f"session:{resolved_session_id}",
        session_id=resolved_session_id,
        role=role,
        iat=iat,
        exp=exp,
    )
    token = jwt.encode(
        claims.model_dump(),
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    return token, claims


def decode_access_token(token: str, settings: Settings) -> SessionClaims:
    """Decode and validate a Bearer JWT, raising HTTP 401 on any failure."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "session_id", "role", "iat", "exp"]},
        )
        return SessionClaims.model_validate(payload)
    except (InvalidTokenError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_current_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_app_settings),
) -> SessionClaims:
    """FastAPI dependency enforcing Bearer JWT auth (HF Spaces iframe compatible)."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials, settings)


async def get_optional_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_app_settings),
) -> SessionClaims | None:
    """FastAPI dependency accepting optional Bearer JWT auth on public-or-owner routes."""
    if credentials is None:
        return None
    if credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Bearer authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials, settings)


async def require_admin_session(
    session: SessionClaims = Depends(get_current_session),
) -> SessionClaims:
    """FastAPI dependency restricting access to ``admin`` role sessions."""
    if session.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges are required.",
        )
    return session
