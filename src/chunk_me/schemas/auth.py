"""Authentication request, token response, and JWT claim schemas."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SessionRole = Literal["demo", "admin"]


class LoginRequest(BaseModel):
    """Passcode payload submitted to ``POST /api/v1/auth/login``."""

    model_config = ConfigDict(extra="forbid")

    passcode: str = Field(min_length=1, max_length=256)


class SessionClaims(BaseModel):
    """Verified claims extracted from a signed Bearer JWT."""

    model_config = ConfigDict(frozen=True)

    sub: str
    session_id: str
    role: SessionRole
    iat: int
    exp: int


class TokenResponse(BaseModel):
    """Bearer JWT response returned after successful passcode login."""

    model_config = ConfigDict(frozen=True)

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    session_id: str
    role: SessionRole
