"""Unit tests for PATCH /api/v1/documents/{id}/instructions."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.db.models import Document


async def test_patch_document_instructions_validation_isolation_and_demo_guard(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """PATCH instructions validates <=2000 chars, trims, enforces isolation & Demo 403."""
    owned_id = uuid4()
    demo_id = uuid4()
    now = datetime.now(tz=UTC)

    docs = {
        owned_id: Document(
            id=owned_id,
            session_id="sess-owner",
            is_demo=False,
            filename="manual.pdf",
            content_type="application/pdf",
            byte_size=128,
            sha256="a" * 64,
            raw_text="Manual body.",
            page_map=[],
            created_at=now,
            indexes=[],
        ),
        demo_id: Document(
            id=demo_id,
            session_id=None,
            is_demo=True,
            filename="demo.md",
            content_type="text/markdown",
            byte_size=64,
            sha256="b" * 64,
            raw_text="Demo body.",
            page_map=[],
            created_at=now,
            indexes=[],
        ),
    }

    class _FakeDb:
        async def scalar(self, stmt: Any) -> Document | None:
            params = stmt.compile().params
            doc_id = next((v for v in params.values() if v in docs), None)
            if doc_id is None:
                return None
            doc = docs[doc_id]
            sess = next((v for v in params.values() if isinstance(v, str)), None)
            if doc.is_demo or doc.session_id == sess:
                return doc
            return None

        async def commit(self) -> None:
            return None

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield _FakeDb()  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    owner_token, _ = create_access_token(test_settings, role="demo", session_id="sess-owner")
    other_token, _ = create_access_token(test_settings, role="demo", session_id="sess-other")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}

    try:
        # Unauthenticated -> 401
        r401 = await async_client.patch(
            f"/api/v1/documents/{owned_id}/instructions",
            json={"custom_instructions": "Use bullets."},
        )
        assert r401.status_code == 401

        # >2000 chars -> 422
        r422 = await async_client.patch(
            f"/api/v1/documents/{owned_id}/instructions",
            headers=owner_headers,
            json={"custom_instructions": "x" * 2001},
        )
        assert r422.status_code == 422

        # Cross-session -> 404
        r404 = await async_client.patch(
            f"/api/v1/documents/{owned_id}/instructions",
            headers=other_headers,
            json={"custom_instructions": "Use bullets."},
        )
        assert r404.status_code == 404

        # Demo document -> 403
        r403 = await async_client.patch(
            f"/api/v1/documents/{demo_id}/instructions",
            headers=owner_headers,
            json={"custom_instructions": "Use bullets."},
        )
        assert r403.status_code == 403

        # Valid save -> trims whitespace
        r200 = await async_client.patch(
            f"/api/v1/documents/{owned_id}/instructions",
            headers=owner_headers,
            json={"custom_instructions": "  Lead with exact CLI flags.  "},
        )
        assert r200.status_code == 200
        assert r200.json()["custom_instructions"] == "Lead with exact CLI flags."
        assert docs[owned_id].custom_instructions == "Lead with exact CLI flags."

        # GET /api/v1/documents/{id} returns persisted custom_instructions
        r_get = await async_client.get(
            f"/api/v1/documents/{owned_id}",
            headers=owner_headers,
        )
        assert r_get.status_code == 200
        assert r_get.json()["custom_instructions"] == "Lead with exact CLI flags."

        # Blank string clears to None
        r_clear = await async_client.patch(
            f"/api/v1/documents/{owned_id}/instructions",
            headers=owner_headers,
            json={"custom_instructions": "   \n  "},
        )
        assert r_clear.status_code == 200
        assert r_clear.json()["custom_instructions"] is None
        assert docs[owned_id].custom_instructions is None
    finally:
        test_app.dependency_overrides.clear()
