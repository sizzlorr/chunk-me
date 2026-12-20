"""Unit tests for /api/v1/presets schemas, CRUD lifecycle, and role isolation."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import ADMIN_SESSION_ID, create_access_token
from chunk_me.db.models import ConfigPreset
from chunk_me.schemas.arena import SidePipelineConfig
from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.schemas.presets import (
    ChunkingPresetCreate,
    ConfigPresetCreate,
    PipelinePresetCreate,
)
from chunk_me.services.presets import MAX_PRESETS_PER_SESSION


class _FakeScalarsResult:
    def __init__(self, items: list[ConfigPreset]) -> None:
        self._items = items

    def all(self) -> list[ConfigPreset]:
        return list(self._items)


class _FakePresetsSession:
    """In-memory AsyncSession double supporting basic ConfigPreset CRUD queries."""

    def __init__(self) -> None:
        self.presets: dict[UUID, ConfigPreset] = {}
        self.next_scalar_queue: list[Any] = []
        self.next_scalars_list: list[ConfigPreset] = []
        self.scalar_statements: list[Any] = []
        self.scalars_statements: list[Any] = []

    def add(self, obj: Any) -> None:
        now = datetime.now(tz=UTC)
        if isinstance(obj, ConfigPreset):
            if obj.__dict__.get("id") is None:
                obj.id = uuid4()
            if obj.__dict__.get("created_at") is None:
                obj.created_at = now
            if obj.__dict__.get("updated_at") is None:
                obj.updated_at = now
            self.presets[obj.id] = obj

    async def commit(self) -> None:
        now = datetime.now(tz=UTC)
        for row in self.presets.values():
            row.updated_at = now

    async def refresh(self, _obj: Any) -> None:
        return None

    async def delete(self, obj: Any) -> None:
        if isinstance(obj, ConfigPreset):
            self.presets.pop(obj.id, None)

    async def scalar(self, stmt: Any) -> Any:
        self.scalar_statements.append(stmt)
        if self.next_scalar_queue:
            return self.next_scalar_queue.pop(0)
        return None

    async def scalars(self, stmt: Any) -> _FakeScalarsResult:
        self.scalars_statements.append(stmt)
        return _FakeScalarsResult(self.next_scalars_list)


def _auth_header(
    settings: Settings,
    *,
    session_id: str | None = None,
    role: str = "demo",
) -> dict[str, str]:
    token, _ = create_access_token(
        settings,
        session_id=session_id,
        role=role,  # type: ignore[arg-type]
    )
    return {"Authorization": f"Bearer {token}"}


def test_preset_create_rejects_mismatched_kind_and_blank_name() -> None:
    chunk_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    pipeline_cfg = SidePipelineConfig(top_k=5, use_reranker=True)
    adapter: TypeAdapter[ConfigPresetCreate] = TypeAdapter(ConfigPresetCreate)

    with pytest.raises(ValidationError):
        ChunkingPresetCreate(
            name="Wrong",
            config=pipeline_cfg,  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError):
        PipelinePresetCreate(
            name="Wrong",
            config=chunk_cfg,  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError):
        adapter.validate_python(
            {
                "kind": "chunking",
                "name": "Missing strategy",
                "config": {"top_k": 5},
            }
        )

    with pytest.raises(ValidationError, match="blank"):
        ChunkingPresetCreate(name="   ", config=chunk_cfg)


async def test_presets_crud_lifecycle_and_kind_filter(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakePresetsSession()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    demo_headers = _auth_header(test_settings, session_id="sess-owner", role="demo")
    chunk_cfg = RecursiveConfig(chunk_size=800, chunk_overlap=100).model_dump(mode="json")
    pipeline_cfg = SidePipelineConfig(top_k=8, use_reranker=True).model_dump(mode="json")
    try:
        # Create chunking preset (count query returns 0)
        fake_db.next_scalar_queue.append(0)
        create_chunk = await async_client.post(
            "/api/v1/presets",
            headers=demo_headers,
            json={
                "kind": "chunking",
                "name": "  Tech PDF 800  ",
                "description": "Long technical PDFs",
                "is_public": False,
                "config": chunk_cfg,
            },
        )
        assert create_chunk.status_code == 201
        chunk_body = create_chunk.json()
        chunk_id = UUID(chunk_body["id"])
        assert chunk_body["name"] == "Tech PDF 800"
        assert chunk_body["kind"] == "chunking"
        assert chunk_body["is_public"] is False
        assert chunk_body["is_owner"] is True

        # Create pipeline preset (count query returns 1)
        fake_db.next_scalar_queue.append(1)
        create_pipe = await async_client.post(
            "/api/v1/presets",
            headers=demo_headers,
            json={
                "kind": "pipeline",
                "name": "Hybrid Rerank 8",
                "config": pipeline_cfg,
            },
        )
        assert create_pipe.status_code == 201
        assert create_pipe.json()["kind"] == "pipeline"

        # List with kind filter (also skips corrupted row gracefully)
        corrupted = ConfigPreset(
            id=uuid4(),
            session_id="sess-owner",
            is_public=False,
            kind="chunking",
            name="Corrupted",
            description="",
            config={"strategy": "unknown_strategy"},
            created_at=datetime.now(tz=UTC),
            updated_at=datetime.now(tz=UTC),
        )
        fake_db.scalars_statements.clear()
        fake_db.next_scalars_list = [fake_db.presets[chunk_id], corrupted]
        listed = await async_client.get("/api/v1/presets?kind=chunking", headers=demo_headers)
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        assert listed.json()[0]["id"] == str(chunk_id)
        list_sql = str(
            fake_db.scalars_statements[-1].compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
        )
        assert "config_presets.is_public IS true" in list_sql
        assert "config_presets.session_id =" in list_sql
        assert "config_presets.kind =" in list_sql

        # Unfiltered list omits kind predicate
        fake_db.scalars_statements.clear()
        listed_all = await async_client.get("/api/v1/presets", headers=demo_headers)
        assert listed_all.status_code == 200
        list_all_sql = str(
            fake_db.scalars_statements[-1].compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
        )
        assert "config_presets.kind =" not in list_all_sql

        # Update name & description
        fake_db.next_scalar_queue.append(fake_db.presets[chunk_id])
        patched = await async_client.patch(
            f"/api/v1/presets/{chunk_id}",
            headers=demo_headers,
            json={"name": "Tech PDF 800/100", "description": "Updated"},
        )
        assert patched.status_code == 200
        assert patched.json()["name"] == "Tech PDF 800/100"
        assert patched.json()["description"] == "Updated"

        # Reject mismatched config on PATCH
        fake_db.next_scalar_queue.append(fake_db.presets[chunk_id])
        bad_patch = await async_client.patch(
            f"/api/v1/presets/{chunk_id}",
            headers=demo_headers,
            json={"config": pipeline_cfg},
        )
        assert bad_patch.status_code == 422

        # Demo cannot promote own private preset to public on PATCH
        fake_db.next_scalar_queue.append(fake_db.presets[chunk_id])
        promote_patch = await async_client.patch(
            f"/api/v1/presets/{chunk_id}",
            headers=demo_headers,
            json={"is_public": True},
        )
        assert promote_patch.status_code == 403

        # Delete owned preset
        fake_db.next_scalar_queue.append(fake_db.presets[chunk_id])
        deleted = await async_client.delete(
            f"/api/v1/presets/{chunk_id}",
            headers=demo_headers,
        )
        assert deleted.status_code == 204
        assert chunk_id not in fake_db.presets
    finally:
        test_app.dependency_overrides.clear()


async def test_presets_validation_and_session_cap_over_http(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakePresetsSession()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    demo_headers = _auth_header(test_settings, session_id="sess-val", role="demo")
    chunk_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64).model_dump(mode="json")
    try:
        unauth = await async_client.get("/api/v1/presets")
        assert unauth.status_code == 401

        resp = await async_client.post(
            "/api/v1/presets",
            headers=demo_headers,
            json={
                "kind": "chunking",
                "name": "Bad Combo",
                "config": SidePipelineConfig(top_k=5).model_dump(mode="json"),
            },
        )
        assert resp.status_code == 422

        # Session cap returns 429
        fake_db.next_scalar_queue.append(MAX_PRESETS_PER_SESSION)
        capped = await async_client.post(
            "/api/v1/presets",
            headers=demo_headers,
            json={
                "kind": "chunking",
                "name": "Over Cap",
                "config": chunk_cfg,
            },
        )
        assert capped.status_code == 429
    finally:
        test_app.dependency_overrides.clear()


async def test_presets_permissions_demo_vs_admin_and_cross_session(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakePresetsSession()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    demo_headers = _auth_header(test_settings, session_id="sess-demo", role="demo")
    other_demo_headers = _auth_header(test_settings, session_id="sess-other", role="demo")
    admin_headers = _auth_header(test_settings, session_id=ADMIN_SESSION_ID, role="admin")
    chunk_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64).model_dump(mode="json")
    try:
        # Demo cannot create a public preset
        forbidden_create = await async_client.post(
            "/api/v1/presets",
            headers=demo_headers,
            json={
                "kind": "chunking",
                "name": "Illegal Public",
                "is_public": True,
                "config": chunk_cfg,
            },
        )
        assert forbidden_create.status_code == 403

        # Admin can create a public preset
        admin_create = await async_client.post(
            "/api/v1/presets",
            headers=admin_headers,
            json={
                "kind": "chunking",
                "name": "Global Baseline",
                "is_public": True,
                "config": chunk_cfg,
            },
        )
        assert admin_create.status_code == 201
        public_id = UUID(admin_create.json()["id"])
        public_row = fake_db.presets[public_id]

        # Demo cannot edit or delete admin's public preset
        fake_db.next_scalar_queue.append(public_row)
        demo_patch = await async_client.patch(
            f"/api/v1/presets/{public_id}",
            headers=demo_headers,
            json={"name": "Hijacked"},
        )
        assert demo_patch.status_code == 403

        fake_db.next_scalar_queue.append(public_row)
        demo_delete = await async_client.delete(
            f"/api/v1/presets/{public_id}",
            headers=demo_headers,
        )
        assert demo_delete.status_code == 403

        # Cross-session lookup for non-visible private preset returns 404 (and scopes SQL)
        fake_db.scalar_statements.clear()
        fake_db.next_scalar_queue.append(None)
        missing = await async_client.patch(
            f"/api/v1/presets/{uuid4()}",
            headers=other_demo_headers,
            json={"name": "Nope"},
        )
        assert missing.status_code == 404
        demo_sql = str(
            fake_db.scalar_statements[-1].compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
        )
        assert "config_presets.is_public IS true" in demo_sql
        assert "config_presets.session_id =" in demo_sql

        # Admin query bypasses session_id filter so admins can edit/delete any private preset
        private_row = ConfigPreset(
            id=uuid4(),
            session_id="sess-demo",
            is_public=False,
            kind="chunking",
            name="Demo Private",
            description="",
            config=chunk_cfg,
            created_at=datetime.now(tz=UTC),
            updated_at=datetime.now(tz=UTC),
        )
        fake_db.presets[private_row.id] = private_row
        fake_db.scalar_statements.clear()
        fake_db.next_scalar_queue.append(private_row)
        admin_patch_private = await async_client.patch(
            f"/api/v1/presets/{private_row.id}",
            headers=admin_headers,
            json={"name": "Admin Moderated"},
        )
        assert admin_patch_private.status_code == 200
        assert admin_patch_private.json()["name"] == "Admin Moderated"
        admin_sql = str(
            fake_db.scalar_statements[-1].compile(dialect=postgresql.dialect())  # type: ignore[no-untyped-call]
        )
        assert "config_presets.session_id =" not in admin_sql

        # Admin can update & delete public preset
        fake_db.next_scalar_queue.append(public_row)
        admin_patch = await async_client.patch(
            f"/api/v1/presets/{public_id}",
            headers=admin_headers,
            json={"name": "Global Baseline v2"},
        )
        assert admin_patch.status_code == 200
        assert admin_patch.json()["name"] == "Global Baseline v2"

        fake_db.next_scalar_queue.append(public_row)
        admin_delete = await async_client.delete(
            f"/api/v1/presets/{public_id}",
            headers=admin_headers,
        )
        assert admin_delete.status_code == 204
    finally:
        test_app.dependency_overrides.clear()
