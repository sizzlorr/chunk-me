"""Pure NumPy SVD 2D PCA projection service with Redis basis caching."""

import asyncio
import inspect
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast
from uuid import UUID

import numpy as np
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.logging import get_logger
from chunk_me.core.sanitization import sanitize_fallback_reason
from chunk_me.db.models import Chunk, Document, DocumentIndex
from chunk_me.schemas.projection import (
    QueryProjectionPoint,
    VectorProjectionPoint,
    VectorProjectionResponse,
)
from chunk_me.services.embeddings import (
    EmbeddingProvider,
    EmbeddingServiceError,
    MissingEmbeddingApiKeyError,
)
from chunk_me.services.retrieval import IndexNotFoundError, IndexNotReadyError

PROJECTION_CACHE_PREFIX = "proj:v1:"
DEFAULT_MAX_PROJECTION_CHUNKS = 1000
DEFAULT_PROJECTION_CACHE_TTL_SECONDS = 60 * 60 * 24
SNIPPET_MAX_CHARS = 240

_ChunkLevel = Literal["standard", "parent", "child"]
_EPS = 1e-12
_logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PcaProjectionBasis:
    """Normalized 2D PCA coordinates and reusable basis for projecting new queries."""

    coords: list[tuple[float, float]]
    mean: list[float]
    components_2: list[list[float]]
    scale: float
    explained_variance_ratio: tuple[float, float]


@dataclass(frozen=True, slots=True)
class _CachedProjection:
    """Deserialized projection snapshot stored in Redis under ``proj:v1:{index_id}``."""

    strategy: str
    total_embedded_chunks: int
    truncated: bool
    explained_variance_ratio: tuple[float, float]
    points: list[VectorProjectionPoint]
    mean: list[float]
    components_2: list[list[float]]
    scale: float


def build_projection_cache_key(index_id: UUID) -> str:
    """Return the versioned Redis cache key for an index's 2D PCA projection."""
    return f"{PROJECTION_CACHE_PREFIX}{index_id}"


async def invalidate_projection_cache(redis_client: Redis | None, index_id: UUID) -> None:
    """Best-effort deletion of a cached 2D PCA projection for ``index_id``."""
    if redis_client is None:
        return
    key = build_projection_cache_key(index_id)
    try:
        delete_call = redis_client.delete(key)
        if inspect.isawaitable(delete_call):
            await delete_call
    except Exception as exc:
        _logger.warning(
            "projection_cache_invalidate_failed", index_id=str(index_id), error=str(exc)
        )


def _make_snippet(content: str, max_chars: int = SNIPPET_MAX_CHARS) -> str:
    """Collapse internal whitespace and truncate cleanly with an ellipsis."""
    collapsed = " ".join(content.split())
    if len(collapsed) <= max_chars:
        return collapsed
    return f"{collapsed[: max_chars - 1].rstrip()}…"


def compute_pca_2d(vectors: Sequence[Sequence[float]]) -> PcaProjectionBasis:
    """Project high-dimensional vectors onto 2 normalized principal components via NumPy SVD."""
    if not vectors:
        return PcaProjectionBasis(
            coords=[],
            mean=[],
            components_2=[],
            scale=1.0,
            explained_variance_ratio=(0.0, 0.0),
        )

    matrix = np.asarray(vectors, dtype=np.float64)
    if matrix.ndim != 2 or matrix.shape[1] == 0:
        raise ValueError("vectors must be a non-empty 2D sequence of floats.")

    n_samples, n_dims = matrix.shape
    if n_samples == 1:
        return PcaProjectionBasis(
            coords=[(0.0, 0.0)],
            mean=[float(v) for v in matrix[0].tolist()],
            components_2=[],
            scale=1.0,
            explained_variance_ratio=(0.0, 0.0),
        )

    mean = matrix.mean(axis=0)
    centered = matrix - mean
    _u, singular_values, vt = np.linalg.svd(centered, full_matrices=False)

    # Enforce deterministic sign convention so singular vectors match across platforms/BLAS.
    for i in range(min(2, vt.shape[0])):
        max_idx = int(np.argmax(np.abs(vt[i])))
        if vt[i, max_idx] < 0.0:
            vt[i] = -vt[i]

    comp_rows = np.zeros((2, n_dims), dtype=np.float64)
    comp_rows[0] = vt[0]
    if vt.shape[0] >= 2:
        comp_rows[1] = vt[1]

    coords = centered @ comp_rows.T
    max_abs = float(np.max(np.abs(coords)))
    scale = max_abs if max_abs > _EPS else 1.0
    norm_coords = coords / scale

    variances = singular_values**2
    total_var = float(np.sum(variances))
    if total_var > _EPS:
        r0 = round(min(1.0, max(0.0, float(variances[0] / total_var))), 4)
        r1 = (
            round(min(1.0, max(0.0, float(variances[1] / total_var))), 4)
            if variances.shape[0] >= 2
            else 0.0
        )
        explained = (r0, r1)
    else:
        explained = (0.0, 0.0)

    coord_pairs = [(round(float(row[0]), 6), round(float(row[1]), 6)) for row in norm_coords]
    return PcaProjectionBasis(
        coords=coord_pairs,
        mean=[float(v) for v in mean.tolist()],
        components_2=[[float(v) for v in row.tolist()] for row in comp_rows],
        scale=scale,
        explained_variance_ratio=explained,
    )


def project_query_vector(
    query_vec: Sequence[float],
    *,
    mean: Sequence[float],
    components_2: Sequence[Sequence[float]],
    scale: float,
) -> tuple[float, float]:
    """Project a single query embedding into an existing normalized 2D PCA coordinate space."""
    if scale <= 0.0:
        raise ValueError("PCA projection scale must be positive.")

    q = np.asarray(query_vec, dtype=np.float64)
    m = np.asarray(mean, dtype=np.float64)
    comps = np.asarray(components_2, dtype=np.float64)

    if q.ndim != 1 or m.ndim != 1 or q.shape[0] != m.shape[0]:
        raise ValueError("query_vec and mean must be 1D vectors of identical length.")
    if comps.shape != (2, m.shape[0]):
        raise ValueError("components_2 must have shape (2, embedding_dimensions).")

    projected = ((q - m) @ comps.T) / scale
    return (round(float(projected[0]), 6), round(float(projected[1]), 6))


def _coerce_chunk_level(raw: str) -> _ChunkLevel:
    if raw == "parent":
        return "parent"
    if raw == "child":
        return "child"
    return "standard"


class VectorProjectionService:
    """Computes, caches, and serves 2D PCA projections of indexed chunk embeddings."""

    def __init__(
        self,
        *,
        embedding_provider: EmbeddingProvider,
        embedding_providers: Mapping[str, EmbeddingProvider] | None = None,
        redis_client: Redis | None = None,
        max_chunks: int = DEFAULT_MAX_PROJECTION_CHUNKS,
        cache_ttl_seconds: int = DEFAULT_PROJECTION_CACHE_TTL_SECONDS,
    ) -> None:
        self._embedding_provider = embedding_provider
        self._embedding_providers: dict[str, EmbeddingProvider] = {
            "gemini": embedding_provider,
            **(dict(embedding_providers) if embedding_providers is not None else {}),
        }
        self._redis = redis_client
        self._max_chunks = max(2, max_chunks)
        self._cache_ttl_seconds = max(60, cache_ttl_seconds)
        self._logger = get_logger(__name__)

    async def get_projection(
        self,
        db: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None = None,
        query: str | None = None,
    ) -> VectorProjectionResponse:
        """Return a 2D PCA vector map for an accessible ready index and optional query."""
        index_row = await self._load_authorized_index(
            db,
            document_id=document_id,
            index_id=index_id,
            session_id=session_id,
        )

        cached_entry = await self._read_cache(index_id)
        was_cached = cached_entry is not None

        if cached_entry is None:
            cached_entry = await self._compute_and_cache(db, index_row=index_row)

        query_point: QueryProjectionPoint | None = None
        query_warning: str | None = None
        cleaned_query = query.strip() if query is not None else ""

        if cleaned_query:
            if len(cached_entry.points) < 2 or len(cached_entry.components_2) != 2:
                query_warning = (
                    "At least 2 embedded chunks are required to project a query onto the 2D map."
                )
            else:
                try:
                    provider = self._resolve_embedding_provider_for_index(index_row)
                    query_vec = await provider.embed_query(cleaned_query)
                    qx, qy = project_query_vector(
                        query_vec,
                        mean=cached_entry.mean,
                        components_2=cached_entry.components_2,
                        scale=cached_entry.scale,
                    )
                    query_point = QueryProjectionPoint(query=cleaned_query, x=qx, y=qy)
                except (MissingEmbeddingApiKeyError, EmbeddingServiceError, ValueError) as exc:
                    self._logger.warning(
                        "projection_query_embed_failed",
                        index_id=str(index_id),
                        error=str(exc),
                    )
                    query_warning = sanitize_fallback_reason(exc)

        return VectorProjectionResponse(
            document_id=document_id,
            index_id=index_id,
            strategy=cached_entry.strategy,
            total_embedded_chunks=cached_entry.total_embedded_chunks,
            projected_chunks=len(cached_entry.points),
            truncated=cached_entry.truncated,
            explained_variance_ratio=cached_entry.explained_variance_ratio,
            points=cached_entry.points,
            query_point=query_point,
            query_warning=query_warning,
            cached=was_cached,
        )

    async def _compute_and_cache(
        self,
        db: AsyncSession,
        *,
        index_row: DocumentIndex,
    ) -> _CachedProjection:
        count_stmt = select(func.count(Chunk.id)).where(
            Chunk.index_id == index_row.id,
            Chunk.embedding.is_not(None),
        )
        total_embedded = int((await db.scalar(count_stmt)) or 0)

        rows_stmt = (
            select(
                Chunk.id,
                Chunk.chunk_index,
                Chunk.chunk_level,
                Chunk.page_number,
                Chunk.section_path,
                Chunk.token_count,
                Chunk.content,
                Chunk.embedding,
            )
            .where(
                Chunk.index_id == index_row.id,
                Chunk.embedding.is_not(None),
            )
            .order_by(Chunk.chunk_index.asc(), Chunk.id.asc())
            .limit(self._max_chunks)
        )
        result = await db.execute(rows_stmt)
        rows = list(result.all())

        vectors: list[list[float]] = []
        valid_rows: list[Any] = []
        for row in rows:
            embedding = row.embedding
            if embedding is None:
                continue
            vectors.append([float(v) for v in embedding])
            valid_rows.append(row)

        basis = await asyncio.to_thread(compute_pca_2d, vectors)
        points = [
            VectorProjectionPoint(
                chunk_id=row.id,
                chunk_index=int(row.chunk_index),
                chunk_level=_coerce_chunk_level(str(row.chunk_level)),
                x=coord_x,
                y=coord_y,
                page_number=int(row.page_number) if row.page_number is not None else None,
                section_path=str(row.section_path) if row.section_path is not None else None,
                token_count=max(0, int(row.token_count)),
                snippet=_make_snippet(str(row.content)),
            )
            for row, (coord_x, coord_y) in zip(valid_rows, basis.coords, strict=True)
        ]

        entry = _CachedProjection(
            strategy=index_row.strategy,
            total_embedded_chunks=max(total_embedded, len(points)),
            truncated=total_embedded > len(points),
            explained_variance_ratio=basis.explained_variance_ratio,
            points=points,
            mean=basis.mean,
            components_2=basis.components_2,
            scale=basis.scale,
        )
        await self._write_cache(index_row.id, entry)
        return entry

    async def _load_authorized_index(
        self,
        db: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> DocumentIndex:
        stmt = (
            select(DocumentIndex)
            .join(Document, DocumentIndex.document_id == Document.id)
            .where(
                DocumentIndex.id == index_id,
                DocumentIndex.document_id == document_id,
            )
        )
        if session_id is not None:
            stmt = stmt.where(Document.is_demo.is_(True) | (Document.session_id == session_id))
        index_row = await db.scalar(stmt)
        if index_row is None:
            raise IndexNotFoundError(f"Index {index_id} for document {document_id} was not found.")
        if index_row.status != "ready":
            raise IndexNotReadyError(
                f"Index {index_id} is not ready for projection (status={index_row.status})."
            )
        return index_row

    def _resolve_embedding_provider_for_index(self, index_row: DocumentIndex) -> EmbeddingProvider:
        raw_provider = (
            index_row.config.get("embedding_provider", "gemini")
            if isinstance(index_row.config, Mapping)
            else "gemini"
        )
        provider_name = str(raw_provider or "gemini")
        provider = self._embedding_providers.get(provider_name)
        if provider is None:
            raise EmbeddingServiceError(f"Embedding provider '{provider_name}' is not configured.")
        return provider

    async def _read_cache(self, index_id: UUID) -> _CachedProjection | None:
        if self._redis is None:
            return None
        key = build_projection_cache_key(index_id)
        try:
            raw_call = self._redis.get(key)
            raw = await raw_call if inspect.isawaitable(raw_call) else raw_call
        except Exception as exc:
            self._logger.warning(
                "projection_cache_read_failed", index_id=str(index_id), error=str(exc)
            )
            return None
        if raw is None:
            return None
        try:
            decoded = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            payload = json.loads(decoded)
            if not isinstance(payload, dict):
                return None
            ratio_raw = payload.get("explained_variance_ratio")
            if not isinstance(ratio_raw, list) or len(ratio_raw) != 2:
                return None
            points_raw = payload.get("points")
            if not isinstance(points_raw, list):
                return None
            points = [VectorProjectionPoint.model_validate(item) for item in points_raw]
            mean_raw = payload.get("mean")
            components_raw = payload.get("components_2")
            if not isinstance(mean_raw, list) or not isinstance(components_raw, list):
                return None
            return _CachedProjection(
                strategy=str(payload["strategy"]),
                total_embedded_chunks=int(payload["total_embedded_chunks"]),
                truncated=bool(payload["truncated"]),
                explained_variance_ratio=(float(ratio_raw[0]), float(ratio_raw[1])),
                points=points,
                mean=[float(v) for v in mean_raw],
                components_2=[[float(v) for v in row] for row in components_raw],
                scale=float(payload["scale"]),
            )
        except Exception as exc:
            self._logger.warning(
                "projection_cache_decode_failed",
                index_id=str(index_id),
                error=str(exc),
            )
            return None

    async def _write_cache(self, index_id: UUID, entry: _CachedProjection) -> None:
        if self._redis is None:
            return
        key = build_projection_cache_key(index_id)
        payload = {
            "strategy": entry.strategy,
            "total_embedded_chunks": entry.total_embedded_chunks,
            "truncated": entry.truncated,
            "explained_variance_ratio": list(entry.explained_variance_ratio),
            "points": [point.model_dump(mode="json") for point in entry.points],
            "mean": entry.mean,
            "components_2": entry.components_2,
            "scale": entry.scale,
        }
        try:
            set_call = self._redis.set(key, json.dumps(payload), ex=self._cache_ttl_seconds)
            if inspect.isawaitable(set_call):
                await cast(Any, set_call)
        except Exception as exc:
            self._logger.warning(
                "projection_cache_write_failed", index_id=str(index_id), error=str(exc)
            )
