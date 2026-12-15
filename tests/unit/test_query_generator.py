"""Unit tests for stratified synthetic query generation, Redis caching, fallback, and API."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel, SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.documents import get_query_generator
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.db.models import Document
from chunk_me.services.llm.base import LLMProviderError, LLMResult, MissingLLMApiKeyError
from chunk_me.services.query_generator import (
    QueryGenerationError,
    QueryGeneratorService,
    build_stratified_document_sample,
)
from tests.conftest import FakeRedis


class _StubQueryLLM:
    def __init__(
        self,
        *,
        error: Exception | None = None,
        model_used: str = "gemini-3.5-flash-lite",
    ) -> None:
        self._error = error
        self._model_used = model_used
        self.calls: int = 0
        self.prompts: list[str] = []
        self.models: list[str | None] = []

    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        _ = (system_prompt, temperature)
        self.calls += 1
        self.prompts.append(prompt)
        self.models.append(model)
        if self._error is not None:
            raise self._error

        payload = {
            "questions": [
                {
                    "question": "What default k constant is used in RRF fusion?",
                    "category": "fact_lookup",
                    "rationale": "Checks exact numeric lookup.",
                },
                {
                    "question": "How do dense RRF candidates combine with FlashRank reranking?",
                    "category": "multi_chunk_synthesis",
                    "rationale": "Combines two retrieval stages.",
                },
                {
                    "question": "What TTL and key structure does the appendix cache use?",
                    "category": "tail_retrieval",
                    "rationale": "Probes late-document retention.",
                },
                {
                    "question": "Compare dense cosine search against sparse tsvector ranking.",
                    "category": "comparison",
                    "rationale": "Contrasts retrieval signals.",
                },
                {
                    "question": "Which gRPC streaming ports does the server expose by default?",
                    "category": "abstention_probe",
                    "rationale": "Out-of-scope protocol probe for abstention.",
                },
            ]
        }
        parsed = response_model.model_validate(payload)
        return LLMResult(
            parsed=parsed,
            raw_text="{}",
            model=model or self._model_used,
            input_tokens=400,
            output_tokens=160,
        )


def test_build_stratified_document_sample_covers_head_mid_tail_and_budget() -> None:
    """Stratified sampler enforces max_chars and captures headings + head/middle/tail."""
    head = "# Intro\nHEAD_MARKER_ALPHA " + ("A " * 5000)
    middle = "\n\n## Core Architecture\n" + ("B " * 2500) + "MID_MARKER_BETA " + ("B " * 2500)
    tail = "\n\n## Appendix\n" + ("C " * 4900) + "TAIL_MARKER_GAMMA"
    huge_doc = head + middle + tail

    features = {
        "detected_format": "pdf",
        "page_count": 48,
        "token_count": 21000,
        "header_count": 14,
        "code_ratio": 0.12,
        "table_line_count": 18,
        "sample_zones": ["10%", "50%", "90%", "code_hotspot"],
        "sample_excerpts": ["Intro", "Mid", "Tail", "HOTSPOT_DEF_INIT"],
    }

    sample = build_stratified_document_sample(
        huge_doc,
        features,
        filename="manual.pdf",
        max_chars=5000,
    )
    assert len(sample) <= 5000
    assert "HEAD_MARKER_ALPHA" in sample
    assert "MID_MARKER_BETA" in sample
    assert "TAIL_MARKER_GAMMA" in sample
    assert "HOTSPOT_DEF_INIT" in sample
    assert "## Core Architecture" in sample


async def test_query_generator_caches_and_falls_back_to_openrouter(
    test_settings: Settings,
    fake_redis: FakeRedis,
) -> None:
    """QueryGeneratorService caches in Redis, honors force_refresh, and falls back to OpenRouter."""
    doc_id = uuid4()
    gemini_stub = _StubQueryLLM(model_used="gemini-3.5-flash-lite")
    openrouter_stub = _StubQueryLLM(model_used="openai/gpt-4.1-mini")

    svc = QueryGeneratorService(
        settings=test_settings,
        gemini_provider=gemini_stub,
        openrouter_provider=openrouter_stub,
        redis_client=cast(Redis, fake_redis),
    )

    first = await svc.suggest_questions(
        document_id=doc_id,
        filename="rfc.md",
        sha256="abc123",
        raw_text="# RFC\nDetails here.",
        features={"detected_format": "markdown", "page_count": 1, "token_count": 50},
    )
    assert first.cached is False
    assert len(first.questions) == 5
    assert first.questions[-1].category == "abstention_probe"
    assert gemini_stub.calls == 1
    assert openrouter_stub.calls == 0

    # Cache hit skips LLM call
    second = await svc.suggest_questions(
        document_id=doc_id,
        filename="rfc.md",
        sha256="abc123",
        raw_text="# RFC\nDetails here.",
    )
    assert second.cached is True
    assert second.questions == first.questions
    assert gemini_stub.calls == 1

    # force_refresh bypasses Redis cache
    refreshed = await svc.suggest_questions(
        document_id=doc_id,
        filename="rfc.md",
        sha256="abc123",
        raw_text="# RFC\nDetails here.",
        force_refresh=True,
    )
    assert refreshed.cached is False
    assert gemini_stub.calls == 2

    # When Gemini lacks key / fails, falls back cleanly to OpenRouter
    or_settings = test_settings.model_copy(update={"openrouter_api_key": SecretStr("or-key")})
    fallback_svc = QueryGeneratorService(
        settings=or_settings,
        gemini_provider=_StubQueryLLM(error=MissingLLMApiKeyError("No Gemini key")),
        openrouter_provider=openrouter_stub,
        redis_client=cast(Redis, FakeRedis()),
    )
    fb_res = await fallback_svc.suggest_questions(
        document_id=uuid4(),
        filename="spec.pdf",
        sha256="def456",
        raw_text="Spec content.",
    )
    assert fb_res.model == "openai/gpt-4.1-mini"
    assert openrouter_stub.calls == 1

    # All providers failing raises QueryGenerationError
    failing_svc = QueryGeneratorService(
        settings=or_settings,
        gemini_provider=_StubQueryLLM(error=MissingLLMApiKeyError("No Gemini key")),
        openrouter_provider=_StubQueryLLM(error=LLMProviderError("OpenRouter 503")),
    )
    with pytest.raises(QueryGenerationError, match="OpenRouter 503"):
        await failing_svc.suggest_questions(
            document_id=uuid4(),
            filename="fail.md",
            sha256="000",
            raw_text="Body",
        )


async def test_suggest_questions_http_endpoint_auth_demo_and_error_mapping(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """POST /documents/{id}/suggest-questions enforces auth, allows demo docs, and maps 404/503."""
    demo_doc = Document(
        id=uuid4(),
        session_id=None,
        is_demo=True,
        filename="rfc-demo.md",
        content_type="text/markdown",
        byte_size=120,
        sha256="a" * 64,
        raw_text="# Demo\nHybrid RAG details.",
        page_map=[],
        features={"detected_format": "markdown", "page_count": 1, "token_count": 40},
        created_at=datetime.now(tz=UTC),
        indexes=[],
    )

    unauth = await async_client.post(f"/api/v1/documents/{demo_doc.id}/suggest-questions")
    assert unauth.status_code == 401

    class _FakeDb:
        def __init__(self, doc: Document | None) -> None:
            self._doc = doc

        async def scalar(self, _stmt: Any) -> Document | None:
            return self._doc

    token, _ = create_access_token(test_settings, role="demo", session_id="sess-qgen")
    headers = {"Authorization": f"Bearer {token}"}

    svc = QueryGeneratorService(
        settings=test_settings,
        gemini_provider=_StubQueryLLM(),
        redis_client=cast(Redis, FakeRedis()),
    )

    async def _db_found() -> AsyncIterator[AsyncSession]:
        yield _FakeDb(demo_doc)  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _db_found
    test_app.dependency_overrides[get_query_generator] = lambda: svc
    try:
        r200 = await async_client.post(
            f"/api/v1/documents/{demo_doc.id}/suggest-questions",
            headers=headers,
            json={"force_refresh": False},
        )
        assert r200.status_code == 200
        body = r200.json()
        assert body["document_id"] == str(demo_doc.id)
        assert len(body["questions"]) == 5
        assert body["questions"][-1]["category"] == "abstention_probe"

        # 404 when document is missing / outside session
        async def _db_missing() -> AsyncIterator[AsyncSession]:
            yield _FakeDb(None)  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _db_missing
        r404 = await async_client.post(
            f"/api/v1/documents/{uuid4()}/suggest-questions",
            headers=headers,
        )
        assert r404.status_code == 404

        # 503 when QueryGenerator fails across all providers
        test_app.dependency_overrides[get_db_session] = _db_found
        broken_svc = QueryGeneratorService(
            settings=test_settings,
            gemini_provider=_StubQueryLLM(error=LLMProviderError("Gemini down")),
        )
        test_app.dependency_overrides[get_query_generator] = lambda: broken_svc
        r503 = await async_client.post(
            f"/api/v1/documents/{demo_doc.id}/suggest-questions",
            headers=headers,
        )
        assert r503.status_code == 503
        assert "Gemini down" in r503.json()["detail"]
    finally:
        test_app.dependency_overrides.clear()
