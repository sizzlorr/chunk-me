"""Pydantic schemas for API requests, responses, and domain contracts."""

from chunk_me.schemas.arena import (
    ArenaMode,
    ArenaRetrySideRequest,
    ArenaRunRead,
    ArenaSide,
    ArenaStreamRequest,
    ModelCatalogItem,
    RetrievalSnapshot,
    SideMetrics,
)
from chunk_me.schemas.auth import LoginRequest, SessionClaims, SessionRole, TokenResponse
from chunk_me.schemas.chunking import (
    ChunkingConfig,
    ChunkingConfigAdapter,
    EmbeddingProviderName,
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
    ProfilerStateResponse,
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
    "ArenaMode",
    "ArenaRetrySideRequest",
    "ArenaRunRead",
    "ArenaSide",
    "ArenaStreamRequest",
    "ChunkingConfig",
    "ChunkingConfigAdapter",
    "CreateIndexRequest",
    "DependencyStatus",
    "DocumentFeatures",
    "DocumentSummary",
    "EmbeddingProviderName",
    "ErrorResponse",
    "HealthResponse",
    "IndexJobStatus",
    "IndexStatus",
    "LoginRequest",
    "MarkdownConfig",
    "ModelCatalogItem",
    "PageSpan",
    "ParentChildConfig",
    "ParseResult",
    "ProfilerRecommendation",
    "ProfilerStateResponse",
    "RecursiveConfig",
    "RetrievalSnapshot",
    "RetrievalTelemetry",
    "RetrieveRequest",
    "RetrieveResponse",
    "RetrievedChunk",
    "SemanticConfig",
    "SessionClaims",
    "SessionRole",
    "SideMetrics",
    "TokenResponse",
    "UploadDocumentResponse",
    "compute_config_hash",
]
