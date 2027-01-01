"""Async HTTP/SSE client, credential loader, and backwards-compatible bench re-exports."""

import asyncio
import hashlib
import mimetypes
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import httpx
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from chunk_me.bench.errors import (
    BenchAuthError as BenchAuthError,
)
from chunk_me.bench.errors import (
    BenchClientError as BenchClientError,
)
from chunk_me.bench.errors import (
    BenchPublishError as BenchPublishError,
)
from chunk_me.bench.estimator import (
    DEFAULT_JUDGE_MODEL as DEFAULT_JUDGE_MODEL,
)
from chunk_me.bench.estimator import (
    estimate_dry_run as estimate_dry_run,
)
from chunk_me.bench.runner import (
    RunExecutionResult as RunExecutionResult,
)
from chunk_me.bench.runner import (
    load_run_state as load_run_state,
)
from chunk_me.bench.runner import (
    load_runs_from_experiment_dir as load_runs_from_experiment_dir,
)
from chunk_me.bench.runner import (
    merge_suggested_questions as merge_suggested_questions,
)
from chunk_me.bench.runner import (
    publish_experiment as _publish_experiment,
)
from chunk_me.bench.runner import (
    run_experiment as _run_experiment,
)
from chunk_me.bench.schemas import (
    ExperimentConfig,
    ExperimentDocumentRef,
    QuestionSet,
)
from chunk_me.bench.sse import SseRunAccumulator, consume_sse_lines
from chunk_me.schemas.arena import ArenaRunRead, ArenaStreamRequest
from chunk_me.schemas.auth import TokenResponse
from chunk_me.schemas.chunking import ChunkingConfig, compute_config_hash
from chunk_me.schemas.documents import DocumentSummary, IndexJobStatus
from chunk_me.schemas.profiler import UploadDocumentResponse
from chunk_me.schemas.query_generator import SuggestQuestionsResponse
from chunk_me.schemas.results import BenchmarkReportCreate, BenchmarkReportDetail
from chunk_me.schemas.retrieval import RetrieveRequest, RetrieveResponse

RETRYABLE_STATUS_CODES = frozenset({500, 502, 503, 504})

__all__ = [
    "DEFAULT_JUDGE_MODEL",
    "RETRYABLE_STATUS_CODES",
    "BenchAuthError",
    "BenchClientError",
    "BenchEnvSettings",
    "BenchPublishError",
    "RagBenchClient",
    "RunExecutionResult",
    "estimate_dry_run",
    "load_run_state",
    "load_runs_from_experiment_dir",
    "merge_suggested_questions",
    "resolve_passcode",
]


class BenchEnvSettings(BaseSettings):
    """Credential and endpoint configuration loaded via ``pydantic-settings``."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    admin_passcode: SecretStr | None = None
    demo_passcode: SecretStr | None = None
    admin_access_passcode: SecretStr | None = None
    demo_access_passcode: SecretStr | None = None
    bench_base_url: str = "http://localhost:8000"


def resolve_passcode(
    cli_passcode: str | None = None,
    env_settings: BenchEnvSettings | None = None,
) -> str:
    """Resolve passcode from explicit CLI argument or ``BenchEnvSettings`` without logging."""
    if cli_passcode is not None and cli_passcode.strip():
        return cli_passcode.strip()
    settings = env_settings or BenchEnvSettings()
    candidates = (
        settings.admin_passcode,
        settings.admin_access_passcode,
        settings.demo_passcode,
        settings.demo_access_passcode,
    )
    for secret in candidates:
        if secret is not None:
            value = secret.get_secret_value().strip()
            if value:
                return value
    raise BenchAuthError(
        "No access passcode provided. Pass --passcode or configure ADMIN_PASSCODE / "
        "DEMO_PASSCODE (or ADMIN_ACCESS_PASSCODE / DEMO_ACCESS_PASSCODE) in .env."
    )


def _extract_error_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
        if isinstance(data, dict) and "detail" in data:
            return str(data["detail"])
    except (ValueError, UnicodeDecodeError):
        data = None
    text = response.text.strip()
    return text[:400] if text else f"HTTP {response.status_code}"


def _parse_retry_after(header_value: str | None, attempt: int) -> float:
    if header_value is not None:
        try:
            seconds = float(header_value.strip())
            return max(0.0, min(seconds, 120.0))
        except ValueError:
            seconds = 0.0
    return float(min(60.0, 1.5 * (2**attempt)))


def _resolve_local_document_path(raw_path: str, experiment_dir: Path) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    in_exp = experiment_dir / candidate
    if in_exp.exists():
        return in_exp
    return candidate


def _find_matching_index(
    doc: DocumentSummary,
    cfg: ChunkingConfig,
) -> IndexJobStatus | None:
    target_hashes = {compute_config_hash(cfg)}
    if cfg.strip_headers_footers and not doc.has_cleaned_text:
        target_hashes.add(
            compute_config_hash(cfg.model_copy(update={"strip_headers_footers": False}))
        )
    for idx in doc.indexes:
        if idx.config_hash in target_hashes:
            return idx
    return None


class RagBenchClient:
    """Async HTTP/SSE client driving ChunkMe's document, retrieval, Arena, and results APIs."""

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:8000",
        passcode: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 120.0,
        max_retries: int = 5,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._passcode = passcode
        self._transport = transport
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._sleep_fn = sleep_fn
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            transport=self._transport,
            timeout=httpx.Timeout(self._timeout_seconds),
        )
        self._token: str | None = None

    async def __aenter__(self) -> "RagBenchClient":
        """Enter async context manager."""
        return self

    async def __aexit__(self, *_args: object) -> None:
        """Close underlying ``httpx.AsyncClient``."""
        await self.aclose()

    async def aclose(self) -> None:
        """Close underlying HTTP connections."""
        await self._client.aclose()

    async def sleep(self, seconds: float) -> None:
        """Pause execution for ``seconds`` via the configured async sleep function."""
        await self._sleep_fn(seconds)

    @staticmethod
    def _backoff_seconds(attempt: int) -> float:
        return float(min(30.0, 1.0 * (2**attempt)))

    async def _handle_transport_error(
        self,
        exc: httpx.TransportError,
        *,
        attempt: int,
        method: str,
        path: str,
    ) -> None:
        if attempt >= self._max_retries:
            raise BenchClientError(
                f"{method} {path} failed after {self._max_retries + 1} attempts: {exc}"
            ) from exc
        await self._sleep_fn(self._backoff_seconds(attempt))

    def _retry_delay_for_response(
        self,
        response: httpx.Response,
        attempt: int,
        *,
        method: str,
        path: str,
    ) -> float | None:
        if response.status_code == 429:
            if attempt >= self._max_retries:
                raise BenchClientError(
                    f"{method} {path} rate-limited (429): {_extract_error_detail(response)}"
                )
            return _parse_retry_after(response.headers.get("retry-after"), attempt)
        if response.status_code in RETRYABLE_STATUS_CODES:
            if attempt >= self._max_retries:
                raise BenchClientError(
                    f"{method} {path} failed with HTTP {response.status_code}: "
                    f"{_extract_error_detail(response)}"
                )
            return self._backoff_seconds(attempt)
        return None

    async def _handle_response_status(
        self,
        response: httpx.Response,
        *,
        attempt: int,
        method: str,
        path: str,
        reauthed: bool,
        allow_reauth: bool,
    ) -> Literal["ok", "retry", "reauth"]:
        if response.status_code == 401:
            if allow_reauth and not reauthed:
                await self.authenticate()
                return "reauth"
            if allow_reauth:
                raise BenchAuthError(f"{method} {path} unauthorized (401) after token refresh.")
            raise BenchAuthError("Authentication failed: invalid access passcode.")

        retry_delay = self._retry_delay_for_response(response, attempt, method=method, path=path)
        if retry_delay is not None:
            await self._sleep_fn(retry_delay)
            return "retry"

        if response.status_code >= 400:
            label = "Login" if path == "/api/v1/auth/login" else f"{method} {path}"
            raise BenchClientError(
                f"{label} failed with HTTP {response.status_code}: "
                f"{_extract_error_detail(response)}"
            )
        return "ok"

    async def authenticate(self) -> TokenResponse:
        """Exchange passcode for a Bearer JWT via ``POST /api/v1/auth/login``."""
        passcode = resolve_passcode(self._passcode)
        attempt = 0
        while True:
            try:
                response = await self._client.post(
                    "/api/v1/auth/login",
                    json={"passcode": passcode},
                )
            except httpx.TransportError as exc:
                await self._handle_transport_error(
                    exc, attempt=attempt, method="POST", path="/api/v1/auth/login"
                )
                attempt += 1
                continue

            action = await self._handle_response_status(
                response,
                attempt=attempt,
                method="POST",
                path="/api/v1/auth/login",
                reauthed=False,
                allow_reauth=False,
            )
            if action == "retry":
                attempt += 1
                continue

            token_resp = TokenResponse.model_validate(response.json())
            self._token = token_resp.access_token
            return token_resp

    async def _auth_headers(self) -> dict[str, str]:
        if self._token is None:
            await self.authenticate()
        token = self._token
        if token is None:
            raise BenchAuthError("Authentication succeeded without an access token.")
        return {"Authorization": f"Bearer {token}"}

    async def _request_with_retry(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        reauthed = False
        attempt = 0
        raw_headers = kwargs.pop("headers", None)
        extra_headers = dict(raw_headers) if raw_headers is not None else {}

        while True:
            headers = await self._auth_headers()
            merged_headers = {**headers, **extra_headers}
            try:
                response = await self._client.request(
                    method,
                    path,
                    headers=merged_headers,
                    **kwargs,
                )
            except httpx.TransportError as exc:
                await self._handle_transport_error(exc, attempt=attempt, method=method, path=path)
                attempt += 1
                continue

            action = await self._handle_response_status(
                response,
                attempt=attempt,
                method=method,
                path=path,
                reauthed=reauthed,
                allow_reauth=True,
            )
            if action == "reauth":
                reauthed = True
                continue
            if action == "retry":
                attempt += 1
                continue
            return response

    async def get_document(self, document_id: UUID) -> DocumentSummary:
        """Fetch metadata and index list for one accessible document."""
        resp = await self._request_with_retry("GET", f"/api/v1/documents/{document_id}")
        return DocumentSummary.model_validate(resp.json())

    async def list_documents(self) -> list[DocumentSummary]:
        """List accessible demo and session documents."""
        resp = await self._request_with_retry("GET", "/api/v1/documents")
        return [DocumentSummary.model_validate(item) for item in resp.json()]

    async def ensure_document(
        self,
        doc_ref: ExperimentDocumentRef,
        experiment_dir: Path,
    ) -> DocumentSummary:
        """Fetch an existing document by ID/sha256 or upload the local file."""
        if doc_ref.document_id is not None:
            return await self.get_document(doc_ref.document_id)
        if doc_ref.path is None:
            raise BenchClientError("Experiment document requires either 'document_id' or 'path'.")

        local_path = _resolve_local_document_path(doc_ref.path, experiment_dir)
        if not local_path.exists():
            raise BenchClientError(f"Document file not found: {local_path}")
        raw_bytes = local_path.read_bytes()
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        for existing in await self.list_documents():
            if existing.sha256 == sha256:
                return existing

        filename = doc_ref.filename or local_path.name
        guessed_type, _ = mimetypes.guess_type(filename)
        content_type = guessed_type or "application/octet-stream"
        resp = await self._request_with_retry(
            "POST",
            "/api/v1/documents/upload",
            files={"file": (filename, raw_bytes, content_type)},
        )
        return UploadDocumentResponse.model_validate(resp.json()).document

    async def ensure_indexes(
        self,
        document_id: UUID,
        indexes: Mapping[str, ChunkingConfig],
        *,
        poll_interval: float = 1.0,
        poll_timeout: float = 300.0,
    ) -> dict[str, UUID]:
        """Reuse ready indexes by ``config_hash`` or create/poll missing ones until ``ready``."""
        doc = await self.get_document(document_id)
        resolved_ids: dict[str, UUID] = {}
        pending: dict[str, UUID] = {}

        for key, cfg in indexes.items():
            existing = _find_matching_index(doc, cfg)
            if existing is not None and existing.status != "failed":
                resolved_ids[key] = existing.id
                if existing.status in {"pending", "running"}:
                    pending[key] = existing.id
                continue

            if doc.is_demo:
                raise BenchClientError(
                    f"Demo document '{doc.filename}' does not have a ready index for '{key}' "
                    "(demo documents are read-only and cannot be re-indexed)."
                )

            resp = await self._request_with_retry(
                "POST",
                f"/api/v1/documents/{document_id}/indexes",
                json={"config": cfg.model_dump(mode="json")},
            )
            job = IndexJobStatus.model_validate(resp.json())
            resolved_ids[key] = job.id
            if job.status == "failed":
                raise BenchClientError(
                    f"Index '{key}' ({job.id}) failed immediately: {job.error_message}"
                )
            if job.status in {"pending", "running"}:
                pending[key] = job.id

        started = time.monotonic()
        while pending:
            if time.monotonic() - started > poll_timeout:
                raise BenchClientError(
                    f"Timed out after {poll_timeout:.0f}s waiting for indexes: "
                    f"{', '.join(sorted(pending))}"
                )
            await self._sleep_fn(poll_interval)
            for key in list(pending):
                idx_id = pending[key]
                resp = await self._request_with_retry("GET", f"/api/v1/indexes/{idx_id}")
                job = IndexJobStatus.model_validate(resp.json())
                if job.status == "ready":
                    pending.pop(key)
                elif job.status == "failed":
                    raise BenchClientError(
                        f"Index '{key}' ({idx_id}) failed: {job.error_message or 'unknown error'}"
                    )

        return resolved_ids

    async def suggest_questions(
        self,
        document_id: UUID,
        *,
        force_refresh: bool = False,
    ) -> SuggestQuestionsResponse:
        """Request 5 stratified synthetic Arena questions for ``document_id``."""
        resp = await self._request_with_retry(
            "POST",
            f"/api/v1/documents/{document_id}/suggest-questions",
            json={"force_refresh": force_refresh},
        )
        return SuggestQuestionsResponse.model_validate(resp.json())

    async def retrieve(
        self,
        document_id: UUID,
        request: RetrieveRequest,
    ) -> RetrieveResponse:
        """Execute a low-cost hybrid retrieval probe without LLM generation."""
        resp = await self._request_with_retry(
            "POST",
            f"/api/v1/documents/{document_id}/retrieve",
            json=request.model_dump(mode="json"),
        )
        return RetrieveResponse.model_validate(resp.json())

    async def list_arena_runs(
        self,
        document_id: UUID,
        *,
        limit: int = 20,
    ) -> list[ArenaRunRead]:
        """Fetch recent persisted ``ArenaRunRead`` records for ``document_id``."""
        resp = await self._request_with_retry(
            "GET",
            "/api/v1/arena/runs",
            params={"document_id": str(document_id), "limit": limit},
        )
        return [ArenaRunRead.model_validate(item) for item in resp.json()]

    async def create_result(self, body: BenchmarkReportCreate) -> BenchmarkReportDetail:
        """Persist a benchmark report via ``POST /api/v1/results``."""
        resp = await self._request_with_retry(
            "POST",
            "/api/v1/results",
            json=body.model_dump(mode="json"),
        )
        return BenchmarkReportDetail.model_validate(resp.json())

    async def stream_arena_run(self, request: ArenaStreamRequest) -> ArenaRunRead:
        """Execute one Arena query over SSE and return the persisted ``ArenaRunRead``."""
        payload_json = request.model_dump(mode="json")
        reauthed = False
        attempt = 0

        while True:
            accumulator = SseRunAccumulator(request)
            headers = await self._auth_headers()
            try:
                async with self._client.stream(
                    "POST",
                    "/api/v1/arena/stream",
                    headers=headers,
                    json=payload_json,
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        action = await self._handle_response_status(
                            response,
                            attempt=attempt,
                            method="POST",
                            path="/api/v1/arena/stream",
                            reauthed=reauthed,
                            allow_reauth=True,
                        )
                        if action == "reauth":
                            reauthed = True
                            continue
                        if action == "retry":
                            attempt += 1
                            continue

                    await consume_sse_lines(response.aiter_lines(), accumulator)
                    if not accumulator.done_received:
                        if attempt >= self._max_retries:
                            raise BenchClientError(
                                "Arena SSE stream ended before receiving 'done' event."
                            )
                        await self._sleep_fn(self._backoff_seconds(attempt))
                        attempt += 1
                        continue
                    break
            except httpx.TransportError as exc:
                await self._handle_transport_error(
                    exc, attempt=attempt, method="POST", path="/api/v1/arena/stream"
                )
                attempt += 1
                continue

        fallback_run = accumulator.to_arena_run_read()
        try:
            persisted_runs = await self.list_arena_runs(request.document_id, limit=20)
        except BenchClientError:
            return fallback_run
        for item in persisted_runs:
            if item.id == fallback_run.id:
                if item.langfuse_trace_url is None and fallback_run.langfuse_trace_url is not None:
                    return item.model_copy(
                        update={"langfuse_trace_url": fallback_run.langfuse_trace_url}
                    )
                return item
        return fallback_run

    async def run_experiment(
        self,
        experiment_dir: Path,
        config: ExperimentConfig,
        question_set: QuestionSet,
        *,
        max_usd: float | None = None,
        batch_ids: Sequence[str] | None = None,
        delay_seconds: float = 0.0,
        resume: bool = True,
    ) -> RunExecutionResult:
        """Delegate experiment execution to ``chunk_me.bench.runner.run_experiment``."""
        return await _run_experiment(
            self,
            experiment_dir,
            config,
            question_set,
            max_usd=max_usd,
            batch_ids=batch_ids,
            delay_seconds=delay_seconds,
            resume=resume,
        )

    async def publish_experiment(
        self,
        experiment_dir: Path,
        config: ExperimentConfig,
        question_set: QuestionSet,
        *,
        is_public: bool = False,
        slug_override: str | None = None,
    ) -> BenchmarkReportDetail:
        """Delegate benchmark publishing to ``chunk_me.bench.runner.publish_experiment``."""
        return await _publish_experiment(
            self,
            experiment_dir,
            config,
            question_set,
            is_public=is_public,
            slug_override=slug_override,
        )
