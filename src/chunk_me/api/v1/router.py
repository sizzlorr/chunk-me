"""Top-level v1 API router."""

from fastapi import APIRouter

from chunk_me.api.v1 import (
    admin,
    arena,
    auth,
    documents,
    health,
    indexes,
    results,
    retrieval,
    sse_demo,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(admin.router)
api_v1_router.include_router(documents.router)
api_v1_router.include_router(indexes.router)
api_v1_router.include_router(retrieval.router)
api_v1_router.include_router(arena.router)
api_v1_router.include_router(results.router)
api_v1_router.include_router(sse_demo.router)
