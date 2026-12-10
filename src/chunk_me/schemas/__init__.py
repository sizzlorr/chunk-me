"""Pydantic schemas for API requests, responses, and domain contracts."""

from chunk_me.schemas.auth import LoginRequest, SessionClaims, SessionRole, TokenResponse
from chunk_me.schemas.chunking import (
    ChunkingConfig,
    ChunkingConfigAdapter,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
    compute_config_hash,
)
from chunk_me.schemas.common import DependencyStatus, ErrorResponse, HealthResponse
from chunk_me.schemas.documents import (
    DocumentSummary,
    IndexJobStatus,
    IndexStatus,
    PageSpan,
    ParseResult,
)
from chunk_me.schemas.profiler import (
    ApproveIndexRequest,
    CreateIndexRequest,
    DocumentFeatures,
    ProfilerRecommendation,
    UploadDocumentResponse,
)
from chunk_me.schemas.retrieval import (
    RetrievalTelemetry,
    RetrievedChunk,
    RetrieveRequest,
    RetrieveResponse,
)

__all__ = [
    "ApproveIndexRequest",
    "ChunkingConfig",
    "ChunkingConfigAdapter",
    "CreateIndexRequest",
    "DependencyStatus",
    "DocumentFeatures",
    "DocumentSummary",
    "ErrorResponse",
    "HealthResponse",
    "IndexJobStatus",
    "IndexStatus",
    "LoginRequest",
    "MarkdownConfig",
    "PageSpan",
    "ParentChildConfig",
    "ParseResult",
    "ProfilerRecommendation",
    "RecursiveConfig",
    "RetrievalTelemetry",
    "RetrieveRequest",
    "RetrieveResponse",
    "RetrievedChunk",
    "SemanticConfig",
    "SessionClaims",
    "SessionRole",
    "TokenResponse",
    "UploadDocumentResponse",
    "compute_config_hash",
]
