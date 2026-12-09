"""Unit tests for passcode login and Bearer JWT verification."""

from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient

from chunk_me.core.config import Settings


async def test_login_with_demo_passcode_and_fetch_me(async_client: AsyncClient) -> None:
    login_resp = await async_client.post(
        "/api/v1/auth/login",
        json={"passcode": "test-demo-passcode"},
    )
    assert login_resp.status_code == 200
    token_payload = login_resp.json()
    assert token_payload["token_type"] == "bearer"
    assert token_payload["role"] == "demo"
    assert token_payload["session_id"]

    me_resp = await async_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_payload['access_token']}"},
    )
    assert me_resp.status_code == 200
    claims = me_resp.json()
    assert claims["session_id"] == token_payload["session_id"]
    assert claims["role"] == "demo"


async def test_login_with_admin_passcode_assigns_admin_role(async_client: AsyncClient) -> None:
    login_resp = await async_client.post(
        "/api/v1/auth/login",
        json={"passcode": "test-admin-passcode"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["role"] == "admin"


async def test_login_rejects_wrong_passcode(async_client: AsyncClient) -> None:
    response = await async_client.post(
        "/api/v1/auth/login",
        json={"passcode": "wrong-passcode"},
    )
    assert response.status_code == 401


async def test_me_rejects_missing_tampered_and_expired_tokens(
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    missing = await async_client.get("/api/v1/auth/me")
    assert missing.status_code == 401

    tampered = await async_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )
    assert tampered.status_code == 401

    expired_time = datetime.now(tz=UTC) - timedelta(hours=2)
    expired_token = jwt.encode(
        {
            "sub": "session:expired-id",
            "session_id": "expired-id",
            "role": "demo",
            "iat": int((expired_time - timedelta(hours=1)).timestamp()),
            "exp": int(expired_time.timestamp()),
        },
        test_settings.jwt_secret_key.get_secret_value(),
        algorithm="HS256",
    )
    expired = await async_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired.status_code == 401
