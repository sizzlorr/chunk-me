"""Idempotent demo document seeder populating 3 read-only docs across 2 strategies each."""

import asyncio
import hashlib
from dataclasses import dataclass
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import get_settings
from chunk_me.core.database import create_db_engine, create_session_factory
from chunk_me.core.logging import configure_logging, get_logger
from chunk_me.core.redis import create_redis_client
from chunk_me.db.models import Document, DocumentFigure
from chunk_me.schemas.chunking import (
    ChunkingConfig,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
)
from chunk_me.schemas.documents import FigureDraft
from chunk_me.services.analyzer import DocumentStructureAnalyzer
from chunk_me.services.embeddings import GeminiEmbeddingService
from chunk_me.services.indexing import IndexingService


@dataclass(frozen=True, slots=True)
class DemoDocumentSpec:
    """Definition of a pre-seeded read-only demo document and its two contrasting indexes."""

    filename: str
    content_type: str
    raw_text: str
    strategies: tuple[ChunkingConfig, ChunkingConfig]


DEMO_DOCUMENTS: tuple[DemoDocumentSpec, ...] = (
    DemoDocumentSpec(
        filename="rfc-hybrid-rag-architecture.md",
        content_type="text/markdown",
        raw_text="""# RFC-014: Hybrid RAG Retrieval Architecture

## 1. Executive Summary
Production Retrieval-Augmented Generation (RAG) systems frequently fail when relying solely on
dense vector embeddings. Exact identifiers such as error codes (`ERR_TIMEOUT_504`), configuration
flags (`sslmode=require`), and API symbols often get diluted inside dense semantic vectors.
Conversely, pure keyword BM25 search misses paraphrased user intent.

## 2. Two-Stage Retrieval Pipeline
### 2.1 Dense + Sparse Reciprocal Rank Fusion (RRF)
The first stage executes two parallel candidate queries inside PostgreSQL:
1. Dense cosine similarity over `pgvector` HNSW indexes (`vector(768)` via `gemini-embedding-001`).
2. Sparse lexical ranking via `tsvector` GIN indexes and `websearch_to_tsquery('english', query)`.

Candidates from both legs are merged with `FULL OUTER JOIN` using Reciprocal Rank Fusion:
`rrf_score = 1 / (k + dense_rank) + 1 / (k + sparse_rank)` where `k = 60`.

### 2.2 Cross-Encoder Reranking
Top fused candidates are passed to a lightweight ONNX cross-encoder (`ms-marco-MiniLM-L-12-v2`).
Unlike bi-encoders that encode query and passage independently, a cross-encoder attends jointly
across query and passage tokens to detect fine-grained entailment and answer specificity.

## 3. Operational Guardrails
- Always scope queries by `index_id` before ranking to prevent cross-strategy leakage.
- Offload CPU-bound ONNX inference via `asyncio.to_thread` to protect FastAPI event-loop latency.
- Cache document embeddings in Redis keyed by model, dimensions, task type, and content SHA-256.
""",
        strategies=(
            MarkdownConfig(
                headers_to_split_on=["#", "##", "###"],
                max_chunk_size=260,
                strip_headers=False,
            ),
            RecursiveConfig(
                chunk_size=180,
                chunk_overlap=32,
            ),
        ),
    ),
    DemoDocumentSpec(
        filename="chunkme-api-reference.md",
        content_type="text/markdown",
        raw_text="""# ChunkMe Workbench API Reference

## Authentication & Session Isolation
ChunkMe uses passcode-gated signed Bearer JWTs (`Authorization: Bearer <token>`) rather than
third-party cookies so the application works seamlessly inside Hugging Face Spaces iframes.

| Endpoint | Method | Auth | Purpose |
| :--- | :--- | :--- | :--- |
| `/api/v1/auth/login` | `POST` | Public | Exchange demo passcode for signed HS256 JWT |
| `/api/v1/documents` | `GET` | Bearer | List demo docs + current session uploads |
| `/api/v1/documents/upload` | `POST` | Bearer | Upload file and pause at Profiler HITL gate |
| `/api/v1/documents/{id}/approve` | `POST` | Bearer | Resume Profiler and start indexing |
| `/api/v1/indexes/{id}` | `GET` | Bearer | Poll chunking and embedding progress |

## Human-in-the-Loop (HITL) Ingestion Flow
When a document is uploaded, `DocumentParser` normalizes PDF, Markdown, or TXT content and stores
it in PostgreSQL. The LangGraph `ProfilerAgent` extracts structural features without sending the
entire document to an LLM, generates a recommended `ChunkingConfig`, and pauses at `interrupt()`.

Once the user reviews or edits parameters in the Workbench UI, `POST /api/v1/documents/{id}/approve`
resumes the checkpointed thread via `Command(resume=approved_config)` and schedules asynchronous
batched embedding in the background.

## Read-Only Demo Documents
Documents marked `is_demo=True` are globally visible across sessions and protected against deletion
or mutation (`HTTP 403 Forbidden`). Users may compare strategies or models freely against demo docs.
""",
        strategies=(
            MarkdownConfig(
                headers_to_split_on=["#", "##"],
                max_chunk_size=260,
                strip_headers=False,
            ),
            ParentChildConfig(
                parent_chunk_size=420,
                child_chunk_size=140,
                child_overlap=24,
            ),
        ),
    ),
    DemoDocumentSpec(
        filename="rag-evaluation-handbook.md",
        content_type="text/markdown",
        raw_text="""# Practical RAG Evaluation & Observability Handbook

Evaluating a RAG workbench requires separating retrieval quality from generator quality.
If retrieval fails to surface the supporting passage, even the strongest frontier LLM will either
abstain or hallucinate unsupported claims.

## Core Groundedness Metrics
Faithfulness measures whether every factual claim in the generated answer is directly entailed by
the retrieved context chunks. Hallucinated numbers, dates, or invented API parameters sharply
penalize faithfulness even if the answer sounds fluent.

Answer relevancy evaluates how directly and completely the response addresses the user's actual
question without padding or off-topic digressions.

Citation accuracy verifies both syntax and grounding: every inline `[n]` marker must reference a
valid retrieved chunk index `1 <= n <= len(chunks)`, and the cited chunk must actually support the
adjacent statement.

## Parent-Child vs. Fixed Recursive Trade-offs
Small child chunks (150-256 tokens) produce sharper embedding vectors because each vector encodes a
single focused concept rather than blending multiple subtopics. However, LLMs answering synthesis
questions often need surrounding sentences, caveats, or table headers to avoid partial answers.
Parent-child hydration resolves this tension by searching over fine child embeddings while
hydrating the encompassing parent chunk (800-1200 tokens) into both the reranker and the LLM prompt.

## Measuring Latency & Cost Budgets
Track Time To First Token (TTFT), total generation latency, input/output token counts, and per-run
USD cost alongside retrieval stage timings (`embed_ms`, `db_search_ms`, `rerank_ms`) so engineers
can quantify accuracy-versus-latency trade-offs empirically in the side-by-side Arena.
""",
        strategies=(
            ParentChildConfig(
                parent_chunk_size=420,
                child_chunk_size=140,
                child_overlap=24,
            ),
            RecursiveConfig(
                chunk_size=200,
                chunk_overlap=32,
            ),
        ),
    ),
)


async def _connect_optional_redis(redis_url: str) -> Redis | None:
    client = create_redis_client(get_settings())
    _ = redis_url
    try:
        await client.ping()
        return client
    except Exception:
        await client.aclose()
        return None


async def persist_document_figures(
    session: AsyncSession,
    *,
    document_id: UUID,
    figures: list[FigureDraft],
) -> None:
    """Persist extracted ``DocumentFigure`` rows when seeding fresh PDF demo documents."""
    if not figures:
        return
    existing_ids = set(
        await session.scalars(
            select(DocumentFigure.figure_id).where(DocumentFigure.document_id == document_id)
        )
    )
    missing = [fig for fig in figures if fig.figure_id not in existing_ids]
    if not missing:
        return
    session.add_all(
        [
            DocumentFigure(
                document_id=document_id,
                figure_id=fig.figure_id,
                page_number=fig.page_number,
                source_type=fig.source_type,
                image_sha256=fig.image_sha256,
                media_type=fig.media_type,
                image_bytes=fig.image_bytes,
                width=fig.width,
                height=fig.height,
                nearby_caption=fig.nearby_caption,
            )
            for fig in missing
        ]
    )
    await session.commit()


async def seed_demo_documents() -> None:
    """Idempotently seed all demo documents and index each across two strategies."""
    settings = get_settings()
    configure_logging(settings)
    logger = get_logger(__name__)

    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    redis_client = await _connect_optional_redis(settings.redis_url.get_secret_value())
    analyzer = DocumentStructureAnalyzer()
    embedding_provider = GeminiEmbeddingService(settings, redis_client=redis_client)
    indexing_service = IndexingService(
        session_factory,
        embedding_provider,
        batch_size=settings.embedding_batch_size,
    )

    try:
        for spec in DEMO_DOCUMENTS:
            encoded = spec.raw_text.encode("utf-8")
            digest = hashlib.sha256(encoded).hexdigest()
            features = analyzer.analyze(
                raw_text=spec.raw_text,
                filename=spec.filename,
                content_type=spec.content_type,
                page_count=1,
            )

            async with session_factory() as session:
                existing = await session.scalar(
                    select(Document).where(
                        Document.is_demo.is_(True),
                        Document.filename == spec.filename,
                    )
                )
                if existing is None:
                    doc = Document(
                        session_id=None,
                        is_demo=True,
                        filename=spec.filename,
                        content_type=spec.content_type,
                        byte_size=len(encoded),
                        sha256=digest,
                        raw_text=spec.raw_text,
                        page_map=[],
                        features=features.model_dump(mode="json"),
                        expires_at=None,
                    )
                    session.add(doc)
                    await session.commit()
                    document_id = doc.id
                    logger.info("demo_document_created", filename=spec.filename)
                else:
                    document_id = existing.id
                    if existing.features is None:
                        existing.features = features.model_dump(mode="json")
                        await session.commit()
                    logger.info("demo_document_exists", filename=spec.filename)

            for strategy_cfg in spec.strategies:
                index_row = await indexing_service.index_document(
                    document_id=document_id,
                    config=strategy_cfg,
                )
                logger.info(
                    "demo_index_ready",
                    filename=spec.filename,
                    strategy=index_row.strategy,
                    status=index_row.status,
                    total_chunks=index_row.total_chunks,
                )
    finally:
        if redis_client is not None:
            await redis_client.aclose()
        await engine.dispose()


def main() -> None:
    """CLI entrypoint for seeding pre-indexed read-only demo documents."""
    asyncio.run(seed_demo_documents())


if __name__ == "__main__":
    main()
