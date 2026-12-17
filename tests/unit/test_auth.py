"""Unit tests for passcode login and Bearer JWT verification."""

from datetime import UTC, datetime, timedelta

import jwt
from fastapi import FastAPI
from httpx import AsyncClient

from chunk_me.core.config import Settings
from chunk_me.core.security import decode_access_token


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
    first_admin = login_resp.json()
    assert first_admin["role"] == "admin"
    assert first_admin["session_id"] == "admin"

    second_admin_resp = await async_client.post(
        "/api/v1/auth/login",
        json={"passcode": "test-admin-passcode"},
    )
    assert second_admin_resp.status_code == 200
    assert second_admin_resp.json()["session_id"] == "admin"

    demo_one = await async_client.post(
        "/api/v1/auth/login",
        json={"passcode": "test-demo-passcode"},
    )
    demo_two = await async_client.post(
        "/api/v1/auth/login",
        json={"passcode": "test-demo-passcode"},
    )
    assert demo_one.status_code == 200
    assert demo_two.status_code == 200
    assert demo_one.json()["session_id"] != demo_two.json()["session_id"]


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


async def test_admin_login_receives_shorter_jwt_ttl(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    custom_settings = test_settings.model_copy(
        update={"jwt_ttl_hours": 24, "admin_jwt_ttl_hours": 4}
    )
    previous_settings = test_app.state.settings
    test_app.state.settings = custom_settings
    try:
        demo_resp = await async_client.post(
            "/api/v1/auth/login",
            json={"passcode": "test-demo-passcode"},
        )
        admin_resp = await async_client.post(
            "/api/v1/auth/login",
            json={"passcode": "test-admin-passcode"},
        )
    finally:
        test_app.state.settings = previous_settings

    assert demo_resp.status_code == 200
    assert admin_resp.status_code == 200
    demo_body = demo_resp.json()
    admin_body = admin_resp.json()
    assert demo_body["expires_in"] == 24 * 3600
    assert admin_body["expires_in"] == 4 * 3600

    admin_claims = decode_access_token(admin_body["access_token"], custom_settings)
    assert admin_claims.exp - admin_claims.iat == 4 * 3600
