"""Document upload, listing, HITL profiler approval, and strategy indexing endpoints."""

from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import defer, selectinload

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.core.budget import require_daily_budget
from chunk_me.core.cleanup import delete_checkpoint_threads
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.logging import get_logger
from chunk_me.core.rate_limit import require_ip_rate_limit, require_session_rate_limit
from chunk_me.core.sanitization import sanitize_fallback_reason
from chunk_me.core.security import get_app_settings, get_current_session
from chunk_me.db.figures import load_accessible_figure, persist_document_figures
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.documents import (
    DocumentSummary,
    IndexJobStatus,
    UpdateInstructionsRequest,
)
from chunk_me.schemas.profiler import (
    ApproveIndexRequest,
    CreateIndexRequest,
    ProfilerStateResponse,
    UploadDocumentResponse,
)
from chunk_me.schemas.query_generator import (
    SuggestQuestionsRequest,
    SuggestQuestionsResponse,
)
from chunk_me.services.indexing import IndexingService
from chunk_me.services.parser import DocumentParseError, DocumentParser
from chunk_me.services.projection import invalidate_projection_cache
from chunk_me.services.query_generator import QueryGenerationError, QueryGeneratorService

router = APIRouter(prefix="/documents", tags=["documents"])


def get_profiler_agent(request: Request) -> ProfilerAgent:
    """Retrieve the ``ProfilerAgent`` singleton from FastAPI application state."""
    return cast(ProfilerAgent, request.app.state.profiler_agent)


def get_indexing_service(request: Request) -> IndexingService:
    """Retrieve the ``IndexingService`` singleton from FastAPI application state."""
    return cast(IndexingService, request.app.state.indexing_service)


def get_query_generator(request: Request) -> QueryGeneratorService:
    """Retrieve the ``QueryGeneratorService`` singleton from FastAPI application state."""
    return cast(QueryGeneratorService, request.app.state.query_generator)


_MULTIPART_OVERHEAD_BYTES = 1_048_576
_UPLOAD_READ_CHUNK_BYTES = 65_536
_LOGGER = get_logger(__name__)
_DEFERRED_DOCUMENT_COLUMNS = (
    defer(Document.raw_text),
    defer(Document.cleaned_raw_text),
    defer(Document.page_map),
    defer(Document.cleaned_page_map),
)


async def _cleanup_checkpoint_thread_best_effort(request: Request, thread_id: str | None) -> None:
    """Best-effort delete LangGraph checkpoint rows for a finished or deleted Profiler thread."""
    if not thread_id:
        return
    session_factory = getattr(request.app.state, "db_session_factory", None)
    if session_factory is None:
        return
    try:
        await delete_checkpoint_threads(
            cast(async_sessionmaker[AsyncSession], session_factory),
            [thread_id],
        )
    except Exception as exc:
        _LOGGER.warning(
            "checkpoint_thread_cleanup_failed",
            thread_id=thread_id,
            error=str(exc),
        )


async def _read_upload_bounded(
    file: UploadFile,
    *,
    max_bytes: int,
    chunk_size: int = _UPLOAD_READ_CHUNK_BYTES,
) -> bytes:
    """Read an ``UploadFile`` in bounded chunks, aborting immediately above ``max_bytes``."""
    buffer = bytearray()
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File size exceeds maximum allowed limit ({max_bytes} bytes).",
            )
    return bytes(buffer)


async def _load_accessible_document(
    db: AsyncSession,
    *,
    document_id: UUID,
    session_id: str,
    include_raw_text: bool = False,
) -> Document:
    deferred = (
        (
            defer(Document.cleaned_raw_text),
            defer(Document.page_map),
            defer(Document.cleaned_page_map),
        )
        if include_raw_text
        else _DEFERRED_DOCUMENT_COLUMNS
    )
    stmt = (
        select(Document)
        .options(selectinload(Document.indexes), *deferred)
        .where(
            Document.id == document_id,
            Document.is_demo.is_(True) | (Document.session_id == session_id),
        )
    )
    doc = await db.scalar(stmt)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} was not found.",
        )
    return doc


@router.get("", response_model=list[DocumentSummary])
async def list_documents(
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> list[DocumentSummary]:
    """List pre-seeded demo documents and documents belonging to the current session."""
    stmt = (
        select(Document)
        .options(selectinload(Document.indexes), *_DEFERRED_DOCUMENT_COLUMNS)
        .where(Document.is_demo.is_(True) | (Document.session_id == session.session_id))
        .order_by(Document.is_demo.desc(), Document.created_at.desc())
    )
    docs = list(await db.scalars(stmt))
    return [DocumentSummary.model_validate(doc) for doc in docs]


@router.get("/{document_id}", response_model=DocumentSummary)
async def get_document(
    document_id: UUID,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> DocumentSummary:
    """Retrieve metadata and index statuses for a single accessible document."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
    )
    return DocumentSummary.model_validate(doc)


@router.patch("/{document_id}/instructions", response_model=DocumentSummary)
async def update_document_instructions(
    document_id: UUID,
    payload: UpdateInstructionsRequest,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> DocumentSummary:
    """Persist or clear document-level custom instructions on a session-owned document."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
    )
    if doc.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo documents are read-only and their instructions cannot be modified.",
        )
    doc.custom_instructions = payload.custom_instructions
    await db.commit()
    return DocumentSummary.model_validate(doc)


@router.get("/{document_id}/profiler", response_model=ProfilerStateResponse)
async def get_document_profiler_state(
    document_id: UUID,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
    profiler_agent: ProfilerAgent = Depends(get_profiler_agent),
) -> ProfilerStateResponse:
    """Return pending HITL Profiler features and recommendation for page-refresh recovery."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
    )
    if not doc.profiler_thread_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document has no pending Profiler approval thread.",
        )

    pending = await profiler_agent.get_pending_profile(thread_id=doc.profiler_thread_id)
    if pending is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profiler checkpoint state was not found.",
        )
    features, recommendation = pending
    return ProfilerStateResponse(
        document_id=doc.id,
        thread_id=doc.profiler_thread_id,
        features=features,
        recommendation=recommendation,
    )


@router.delete("/{document_id}/profiler", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_document_profiler(
    document_id: UUID,
    request: Request,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Dismiss a pending HITL Profiler approval thread without enqueueing an index."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
    )
    if doc.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo documents are read-only and cannot be modified.",
        )
    thread_id = doc.profiler_thread_id
    if thread_id is not None:
        doc.profiler_thread_id = None
        await db.commit()
        await _cleanup_checkpoint_thread_best_effort(request, thread_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: UUID,
    request: Request,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Delete a user-uploaded session document (pre-seeded demo docs are immutable)."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
    )
    if doc.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo documents are read-only and cannot be deleted.",
        )
    index_ids = [idx.id for idx in doc.indexes]
    thread_id = doc.profiler_thread_id
    await db.delete(doc)
    await db.commit()
    await _cleanup_checkpoint_thread_best_effort(request, thread_id)
    redis_client = cast(Redis | None, getattr(request.app.state, "redis_client", None))
    for index_id in index_ids:
        await invalidate_projection_cache(redis_client, index_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/upload",
    response_model=UploadDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("upload", fail_closed=True)),
    _ip_rate_limit: None = Depends(
        require_ip_rate_limit("upload", limit=10, window_seconds=60, fail_closed=True)
    ),
    _budget: None = Depends(require_daily_budget),
    settings: Settings = Depends(get_app_settings),
    db: AsyncSession = Depends(get_db_session),
    profiler_agent: ProfilerAgent = Depends(get_profiler_agent),
) -> UploadDocumentResponse:
    """Parse an uploaded document and pause at the LangGraph Profiler HITL approval gate."""
    raw_content_length = request.headers.get("content-length")
    if raw_content_length is not None:
        try:
            content_length = int(raw_content_length)
        except ValueError:
            content_length = -1
        if content_length > settings.max_upload_bytes + _MULTIPART_OVERHEAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=(
                    "Request body exceeds maximum allowed limit "
                    f"({settings.max_upload_bytes} bytes)."
                ),
            )

    if session.role != "admin":
        count_stmt = select(func.count(Document.id)).where(
            Document.is_demo.is_(False),
            Document.session_id == session.session_id,
        )
        existing_docs = int((await db.scalar(count_stmt)) or 0)
        if existing_docs >= settings.max_demo_session_documents:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Demo session upload limit reached ({settings.max_demo_session_documents} "
                    "documents). Delete an existing document before uploading another."
                ),
            )

    raw_bytes = await _read_upload_bounded(file, max_bytes=settings.max_upload_bytes)
    parser = DocumentParser(
        max_bytes=settings.max_upload_bytes,
        max_pages=settings.max_pdf_pages,
        parse_timeout_seconds=settings.pdf_parse_timeout_seconds,
    )
    try:
        parsed = await parser.parse(
            filename=file.filename or "upload.txt",
            content=raw_bytes,
            content_type=file.content_type,
        )
    except DocumentParseError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    doc = Document(
        session_id=session.session_id,
        is_demo=False,
        filename=parsed.filename,
        content_type=parsed.content_type,
        byte_size=parsed.byte_size,
        sha256=parsed.sha256,
        raw_text=parsed.raw_text,
        cleaned_raw_text=parsed.cleaned_raw_text,
        page_map=[span.model_dump(mode="json") for span in parsed.page_map],
        cleaned_page_map=(
            [span.model_dump(mode="json") for span in parsed.cleaned_page_map]
            if parsed.cleaned_page_map is not None
            else None
        ),
        expires_at=(
            None
            if session.role == "admin"
            else datetime.now(tz=UTC) + timedelta(hours=settings.session_document_ttl_hours)
        ),
    )
    db.add(doc)
    await db.flush()

    if parsed.figures:
        await persist_document_figures(
            db,
            document_id=doc.id,
            figures=parsed.figures,
        )

    figure_samples = [fig.nearby_caption for fig in parsed.figures if fig.nearby_caption][:6]
    thread_id, features, recommendation = await profiler_agent.start_profile(
        document_id=doc.id,
        filename=parsed.filename,
        content_type=parsed.content_type,
        page_count=parsed.page_count,
        raw_text=parsed.raw_text,
        header_footer_blocks_stripped=parsed.header_footer_blocks_stripped,
        header_footer_samples=parsed.header_footer_samples,
        figure_count=parsed.figure_count,
        figure_samples=figure_samples,
    )
    doc.features = features.model_dump(mode="json")
    doc.profiler_thread_id = thread_id
    await db.commit()

    doc_summary = DocumentSummary(
        id=doc.id,
        filename=doc.filename,
        content_type=doc.content_type,
        byte_size=doc.byte_size,
        sha256=doc.sha256,
        is_demo=doc.is_demo,
        session_id=doc.session_id,
        has_cleaned_text=doc.has_cleaned_text,
        figure_count=doc.figure_count,
        features=doc.features,
        profiler_thread_id=doc.profiler_thread_id,
        created_at=doc.created_at,
        indexes=[],
    )
    return UploadDocumentResponse(
        document=doc_summary,
        features=features,
        recommendation=recommendation,
        thread_id=thread_id,
    )


@router.post("/{document_id}/approve", response_model=IndexJobStatus)
async def approve_document_index(
    document_id: UUID,
    payload: ApproveIndexRequest,
    request: Request,
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("index", fail_closed=True)),
    _ip_rate_limit: None = Depends(
        require_ip_rate_limit("index", limit=15, window_seconds=60, fail_closed=True)
    ),
    _budget: None = Depends(require_daily_budget),
    db: AsyncSession = Depends(get_db_session),
    profiler_agent: ProfilerAgent = Depends(get_profiler_agent),
) -> IndexJobStatus:
    """Resume the paused Profiler LangGraph thread with the approved ``ChunkingConfig``."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
    )
    if doc.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo documents are read-only and cannot be re-indexed.",
        )
    if not doc.profiler_thread_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document has no pending Profiler approval thread.",
        )

    thread_id = doc.profiler_thread_id
    index_id = await profiler_agent.approve_and_enqueue(
        thread_id=thread_id,
        approved_config=payload.config,
        name=payload.name,
    )
    doc.profiler_thread_id = None
    await db.commit()
    await _cleanup_checkpoint_thread_best_effort(request, thread_id)

    index_row = await db.get(DocumentIndex, index_id)
    if index_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Enqueued index {index_id} was not found.",
        )
    return IndexJobStatus.model_validate(index_row)


@router.post(
    "/{document_id}/indexes",
    response_model=IndexJobStatus,
    status_code=status.HTTP_201_CREATED,
)
async def create_document_index(
    document_id: UUID,
    payload: CreateIndexRequest,
    request: Request,
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("index", fail_closed=True)),
    _ip_rate_limit: None = Depends(
        require_ip_rate_limit("index", limit=15, window_seconds=60, fail_closed=True)
    ),
    _budget: None = Depends(require_daily_budget),
    db: AsyncSession = Depends(get_db_session),
    indexing_service: IndexingService = Depends(get_indexing_service),
) -> IndexJobStatus:
    """Create and enqueue an additional chunking strategy on an existing session document."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
    )
    if doc.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo documents are read-only and cannot be modified.",
        )

    index_row, should_process = await indexing_service.get_or_create_index(
        db,
        document_id=doc.id,
        config=payload.config,
        name=payload.name,
    )
    thread_id = doc.profiler_thread_id
    if thread_id is not None:
        doc.profiler_thread_id = None
    await db.commit()
    await _cleanup_checkpoint_thread_best_effort(request, thread_id)
    if should_process:
        indexing_service.start_background_indexing_for_index(index_id=index_row.id)

    return IndexJobStatus.model_validate(index_row)


@router.post("/{document_id}/suggest-questions", response_model=SuggestQuestionsResponse)
async def suggest_document_questions(
    document_id: UUID,
    payload: SuggestQuestionsRequest = Body(default_factory=SuggestQuestionsRequest),
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("suggest_questions", fail_closed=True)),
    _ip_rate_limit: None = Depends(
        require_ip_rate_limit("suggest_questions", limit=10, window_seconds=60, fail_closed=True)
    ),
    _budget: None = Depends(require_daily_budget),
    db: AsyncSession = Depends(get_db_session),
    query_generator: QueryGeneratorService = Depends(get_query_generator),
) -> SuggestQuestionsResponse:
    """Generate 5 stratified synthetic Arena benchmark questions on demand."""
    doc = await _load_accessible_document(
        db,
        document_id=document_id,
        session_id=session.session_id,
        include_raw_text=True,
    )
    try:
        return await query_generator.suggest_questions(
            document_id=doc.id,
            filename=doc.filename,
            sha256=doc.sha256,
            raw_text=doc.raw_text,
            features=doc.features,
            force_refresh=payload.force_refresh,
        )
    except QueryGenerationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=sanitize_fallback_reason(exc),
        ) from exc


@router.get("/{document_id}/figures/{figure_id}/image")
async def get_document_figure_image(
    document_id: UUID,
    figure_id: str,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Serve an extracted PDF figure thumbnail scoped to demo or owning session."""
    figure = await load_accessible_figure(
        db,
        document_id=document_id,
        figure_id=figure_id,
        session_id=session.session_id,
    )
    if figure is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Figure {figure_id} was not found for document {document_id}.",
        )
    return Response(
        content=figure.image_bytes,
        media_type=figure.media_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )
