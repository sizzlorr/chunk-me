"""Top-level v1 API router."""

from fastapi import APIRouter

from chunk_me.api.v1 import (
    admin,
    arena,
    auth,
    documents,
    health,
    indexes,
    presets,
    results,
    retrieval,
)


def build_api_v1_router() -> APIRouter:
    """Build the versioned ``/api/v1`` router."""
    router = APIRouter(prefix="/api/v1")
    router.include_router(health.router)
    router.include_router(auth.router)
    router.include_router(admin.router)
    router.include_router(documents.router)
    router.include_router(indexes.router)
    router.include_router(indexes.documents_router)
    router.include_router(presets.router)
    router.include_router(retrieval.router)
    router.include_router(arena.router)
    router.include_router(results.router)
    return router


api_v1_router = build_api_v1_router()
