"""Unit tests for local-dev-only ``Publish to Prod`` benchmark report helpers and routes."""

import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import get_app_settings
from chunk_me.schemas.arena import RetrievalSnapshot, SideMetrics
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.results import (
    BenchmarkReportDetail,
    BenchmarkReportPayload,
    BenchmarkReportRunEntry,
    FailureTaxonomyCounts,
    FailureTaxonomySummary,
    PublishToProdRequest,
)
from chunk_me.schemas.retrieval import RetrievalTelemetry
from chunk_me.services.results import prod_publish as prod_publish_module
from chunk_me.services.results.prod_publish import (
    ProdPublishError,
    get_prod_publish_config,
    publish_report_to_prod,
)


def _make_admin_session() -> SessionClaims:
    return SessionClaims(
        sub="admin",
        role="admin",
        session_id="admin-local",
        iat=1,
        exp=9999999999,
    )


def _make_report_detail(*, slug: str | None = "include-figures-pico-sdk") -> BenchmarkReportDetail:
    now = datetime.now(tz=UTC)
    run_entry = BenchmarkReportRunEntry(
        id="run-1",
        mode="strategy_comparison",
        query="What is shown in Fig. 1?",
        model_a="qwen/qwen3.7-flash",
        model_b="qwen/qwen3.7-flash",
        retrieval_a=RetrievalSnapshot(
            chunks=[],
            near_miss_chunks=[],
            telemetry=RetrievalTelemetry(
                embed_ms=4.0,
                db_search_ms=6.0,
                rerank_ms=8.0,
                total_ms=18.0,
                dense_candidates=5,
                sparse_candidates=5,
                fused_candidates=5,
                hydrated_candidates=5,
                reranker_enabled=True,
                strategy="recursive",
            ),
        ),
        retrieval_b=None,
        response_a="Answer A",
        response_b="Answer B",
        metrics_a=SideMetrics(
            side="a",
            model="qwen/qwen3.7-flash",
            ttft_ms=100.0,
            total_ms=500.0,
            input_tokens=400,
            output_tokens=50,
            cost_usd=0.0001,
        ),
        metrics_b=SideMetrics(
            side="b",
            model="qwen/qwen3.7-flash",
            ttft_ms=90.0,
            total_ms=420.0,
            input_tokens=300,
            output_tokens=45,
            cost_usd=0.00008,
        ),
    )
    counts = FailureTaxonomyCounts()
    return BenchmarkReportDetail(
        id=uuid4(),
        slug=slug,
        is_public=True,
        is_owner=True,
        title="Include Figures Benchmark",
        document_filename="pico-sdk.pdf",
        experiment_meta={"source": "rag_bench"},
        run_count=1,
        total_cost_usd=0.00018,
        failure_taxonomy=FailureTaxonomySummary(side_a=counts, side_b=counts, combined=counts),
        created_at=now,
        updated_at=now,
        conclusions_md="## Summary\nWorked well.",
        payload=BenchmarkReportPayload(
            side_a_label="Baseline",
            side_b_label="Figures On",
            runs=[run_entry],
        ),
    )


def _dev_settings(
    *,
    public_base_url: str | None = "https://prod.chunkme.test",
    admin_passcode: str | None = "super-secret-admin",
) -> Settings:
    return Settings(
        app_env="development",
        public_base_url=public_base_url,
        admin_passcode=SecretStr(admin_passcode) if admin_passcode is not None else None,
        demo_passcode=SecretStr("demo-pass"),
        jwt_secret_key=SecretStr("x" * 48),
    )


def _prod_settings() -> Settings:
    return Settings(
        app_env="production",
        debug=False,
        database_url=SecretStr("postgresql+asyncpg://u:p@db.example/db?sslmode=verify-full"),
        redis_url=SecretStr("rediss://default:p@redis.example:6379"),
        public_base_url="https://prod.chunkme.test",
        admin_passcode=SecretStr("super-secret-admin"),
        demo_passcode=SecretStr("demo-pass-strong"),
        gemini_api_key=SecretStr("test-gemini-key"),
        jwt_secret_key=SecretStr("y" * 48),
    )


def test_get_prod_publish_config_gates_on_development_and_public_base_url() -> None:
    enabled_cfg = get_prod_publish_config(_dev_settings())
    assert enabled_cfg.enabled is True
    assert enabled_cfg.target_base_url == "https://prod.chunkme.test"
    assert enabled_cfg.has_default_passcode is True

    no_pass_cfg = get_prod_publish_config(_dev_settings(admin_passcode=None))
    assert no_pass_cfg.enabled is True
    assert no_pass_cfg.has_default_passcode is False

    no_url_cfg = get_prod_publish_config(_dev_settings(public_base_url=None))
    assert no_url_cfg.enabled is False
    assert no_url_cfg.target_base_url is None
    assert no_url_cfg.has_default_passcode is False

    prod_cfg = get_prod_publish_config(_prod_settings())
    assert prod_cfg.enabled is False
    assert prod_cfg.target_base_url is None
    assert prod_cfg.has_default_passcode is False


async def test_prod_publish_config_route_permissions(
    test_app: FastAPI,
    async_client: AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    base_settings: Settings = test_app.state.settings
    dev_cfg = base_settings.model_copy(
        update={
            "app_env": "development",
            "public_base_url": "https://prod.chunkme.test",
            "admin_passcode": SecretStr("super-secret-admin"),
        }
    )
    prev_override = test_app.dependency_overrides.get(get_app_settings)
    test_app.dependency_overrides[get_app_settings] = lambda: dev_cfg
    try:
        unauth = await async_client.get("/api/v1/admin/prod-publish-config")
        assert unauth.status_code == 401

        demo_resp = await async_client.get(
            "/api/v1/admin/prod-publish-config",
            headers=auth_headers(role="demo", session_id="demo-1"),
        )
        assert demo_resp.status_code == 403

        admin_resp = await async_client.get(
            "/api/v1/admin/prod-publish-config",
            headers=auth_headers(role="admin", session_id="admin-1"),
        )
        assert admin_resp.status_code == 200
        assert admin_resp.json() == {
            "enabled": True,
            "target_base_url": "https://prod.chunkme.test",
            "has_default_passcode": True,
        }
    finally:
        if prev_override is not None:
            test_app.dependency_overrides[get_app_settings] = prev_override
        else:
            test_app.dependency_overrides.pop(get_app_settings, None)


async def test_publish_to_prod_route_guards(
    test_app: FastAPI,
    async_client: AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    async def fake_db_dep() -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, object())

    prev_settings = test_app.dependency_overrides.get(get_app_settings)
    prev_db = test_app.dependency_overrides.get(get_db_session)
    test_app.dependency_overrides[get_db_session] = fake_db_dep
    admin_headers = auth_headers(role="admin", session_id="admin-1")
    demo_headers = auth_headers(role="demo", session_id="demo-1")

    base_settings: Settings = test_app.state.settings
    dev_cfg = base_settings.model_copy(
        update={
            "app_env": "development",
            "public_base_url": "https://prod.chunkme.test",
            "admin_passcode": SecretStr("super-secret-admin"),
        }
    )
    prod_cfg = base_settings.model_copy(
        update={
            "app_env": "production",
            "debug": False,
            "public_base_url": "https://prod.chunkme.test",
            "admin_passcode": SecretStr("super-secret-admin"),
        }
    )
    no_url_cfg = base_settings.model_copy(
        update={
            "app_env": "development",
            "public_base_url": None,
            "admin_passcode": SecretStr("super-secret-admin"),
        }
    )

    try:
        test_app.dependency_overrides[get_app_settings] = lambda: dev_cfg
        demo_resp = await async_client.post(
            "/api/v1/results/include-figures-pico-sdk/publish-to-prod",
            headers=demo_headers,
            json={},
        )
        assert demo_resp.status_code == 403

        test_app.dependency_overrides[get_app_settings] = lambda: prod_cfg
        prod_resp = await async_client.post(
            "/api/v1/results/include-figures-pico-sdk/publish-to-prod",
            headers=admin_headers,
            json={"passcode": "super-secret-admin"},
        )
        assert prod_resp.status_code == 403

        test_app.dependency_overrides[get_app_settings] = lambda: no_url_cfg
        no_url_resp = await async_client.post(
            "/api/v1/results/include-figures-pico-sdk/publish-to-prod",
            headers=admin_headers,
            json={"passcode": "super-secret-admin"},
        )
        assert no_url_resp.status_code == 400
    finally:
        if prev_settings is not None:
            test_app.dependency_overrides[get_app_settings] = prev_settings
        else:
            test_app.dependency_overrides.pop(get_app_settings, None)
        if prev_db is not None:
            test_app.dependency_overrides[get_db_session] = prev_db
        else:
            test_app.dependency_overrides.pop(get_db_session, None)


async def test_publish_report_to_prod_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    report = _make_report_detail()
    remote_id = uuid4()
    seen_requests: list[tuple[str, str, str | None, dict[str, object]]] = []

    async def fake_get_report(
        _db: AsyncSession,
        *,
        id_or_slug: str,
        session: SessionClaims | None,
    ) -> BenchmarkReportDetail:
        assert id_or_slug == "include-figures-pico-sdk"
        assert session is not None and session.role == "admin"
        return report

    monkeypatch.setattr(prod_publish_module, "get_report_for_session", fake_get_report)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append(
            (request.method, str(request.url), request.headers.get("Authorization"), body)
        )
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"access_token": "tok-123", "role": "admin"})
        if request.url.path == "/api/v1/results":
            return httpx.Response(
                201,
                json={"id": str(remote_id), "slug": "custom-slug", "is_public": True},
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await publish_report_to_prod(
            cast(AsyncSession, object()),
            id_or_slug="include-figures-pico-sdk",
            body=PublishToProdRequest(slug="custom-slug", is_public=True),
            session=_make_admin_session(),
            settings=_dev_settings(),
            http_client=client,
        )

    assert result.id == remote_id
    assert result.slug == "custom-slug"
    assert result.is_public is True
    assert result.action == "created"
    assert result.target_base_url == "https://prod.chunkme.test"
    assert result.remote_url == "https://prod.chunkme.test/results/custom-slug"

    assert len(seen_requests) == 2
    assert seen_requests[0][0] == "POST"
    assert seen_requests[0][1] == "https://prod.chunkme.test/api/v1/auth/login"
    assert seen_requests[1][0] == "POST"
    assert seen_requests[1][1] == "https://prod.chunkme.test/api/v1/results"
    assert seen_requests[1][2] == "Bearer tok-123"
    create_body = seen_requests[1][3]
    assert create_body["slug"] == "custom-slug"
    assert create_body["title"] == report.title
    assert create_body["side_a_label"] == "Baseline"
    assert create_body["side_b_label"] == "Figures On"
    assert create_body["conclusions_md"] == report.conclusions_md
    assert "payload" in create_body


async def test_publish_report_to_prod_conflict_and_overwrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = _make_report_detail(slug="existing-slug")
    remote_id = uuid4()

    async def fake_get_report(
        _db: AsyncSession,
        *,
        id_or_slug: str,
        session: SessionClaims | None,
    ) -> BenchmarkReportDetail:
        return report

    monkeypatch.setattr(prod_publish_module, "get_report_for_session", fake_get_report)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"access_token": "tok-abc", "role": "admin"})
        if request.method == "POST" and request.url.path == "/api/v1/results":
            return httpx.Response(409, json={"detail": "Slug already exists"})
        if request.method == "PATCH" and request.url.path == "/api/v1/results/existing-slug":
            return httpx.Response(
                200,
                json={"id": str(remote_id), "slug": "existing-slug", "is_public": True},
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ProdPublishError) as exc_info:
            await publish_report_to_prod(
                cast(AsyncSession, object()),
                id_or_slug="existing-slug",
                body=PublishToProdRequest(overwrite_existing=False),
                session=_make_admin_session(),
                settings=_dev_settings(),
                http_client=client,
            )
        assert exc_info.value.status_code == 409

        updated = await publish_report_to_prod(
            cast(AsyncSession, object()),
            id_or_slug="existing-slug",
            body=PublishToProdRequest(overwrite_existing=True),
            session=_make_admin_session(),
            settings=_dev_settings(),
            http_client=client,
        )

    assert updated.id == remote_id
    assert updated.slug == "existing-slug"
    assert updated.action == "updated"
    assert updated.remote_url == "https://prod.chunkme.test/results/existing-slug"


async def test_publish_report_to_prod_auth_errors_never_leak_passcode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = _make_report_detail()
    secret_pass = "ultra-secret-passcode-98765"

    async def fake_get_report(
        _db: AsyncSession,
        *,
        id_or_slug: str,
        session: SessionClaims | None,
    ) -> BenchmarkReportDetail:
        return report

    monkeypatch.setattr(prod_publish_module, "get_report_for_session", fake_get_report)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(401, json={"detail": "Invalid access passcode"})
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ProdPublishError) as exc_info:
            await publish_report_to_prod(
                cast(AsyncSession, object()),
                id_or_slug="include-figures-pico-sdk",
                body=PublishToProdRequest(passcode=SecretStr(secret_pass)),
                session=_make_admin_session(),
                settings=_dev_settings(admin_passcode=None),
                http_client=client,
            )
        assert exc_info.value.status_code == 401
        assert secret_pass not in exc_info.value.detail

        with pytest.raises(ProdPublishError) as missing_exc:
            await publish_report_to_prod(
                cast(AsyncSession, object()),
                id_or_slug="include-figures-pico-sdk",
                body=PublishToProdRequest(),
                session=_make_admin_session(),
                settings=_dev_settings(admin_passcode=None),
                http_client=client,
            )
        assert missing_exc.value.status_code == 400


def test_publish_to_prod_request_normalizes_blank_slug() -> None:
    req = PublishToProdRequest(slug="   ")
    assert req.slug is None
