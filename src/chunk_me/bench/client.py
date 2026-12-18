"""Async HTTP/SSE client, credential loader, dry-run estimator, and checkpoint runner."""

import asyncio
import hashlib
import json
import mimetypes
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from chunk_me.bench.analysis import build_report_payload, compute_run_cost_usd
from chunk_me.bench.schemas import (
    BatchDryRunEstimate,
    BenchmarkQuestion,
    CompletedQueryRecord,
    DryRunEstimate,
    ExperimentConfig,
    ExperimentDocumentRef,
    QuestionSet,
    ResolvedBatchSpec,
    RunState,
    atomic_write_model,
)
from chunk_me.core.model_catalog import calculate_cost_usd
from chunk_me.schemas.arena import (
    ArenaRunRead,
    ArenaStreamRequest,
    RetrievalSnapshot,
    SideMetrics,
)
from chunk_me.schemas.auth import TokenResponse
from chunk_me.schemas.chunking import ChunkingConfig, compute_config_hash
from chunk_me.schemas.documents import DocumentSummary, IndexJobStatus
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.profiler import UploadDocumentResponse
from chunk_me.schemas.query_generator import QuestionCategory, SuggestQuestionsResponse
from chunk_me.schemas.results import BenchmarkReportCreate, BenchmarkReportDetail
from chunk_me.schemas.retrieval import RetrieveRequest, RetrieveResponse

RETRYABLE_STATUS_CODES = frozenset({500, 502, 503, 504})
DEFAULT_JUDGE_MODEL = "gemini-3.5-flash-lite"


class BenchClientError(Exception):
    """Base error raised by ``RagBenchClient`` operations."""


class BenchAuthError(BenchClientError):
    """Raised when authentication credentials are missing or rejected."""


class BenchPublishError(BenchClientError):
    """Raised when publishing an experiment report fails validation or HTTP submission."""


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


def load_run_state(state_path: Path) -> RunState:
    """Load an existing ``.state.json`` file or return a fresh ``RunState``."""
    if not state_path.exists():
        return RunState()
    raw = json.loads(state_path.read_text(encoding="utf-8"))
    return RunState.model_validate(raw)


def _normalize_question_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def merge_suggested_questions(
    existing: Sequence[BenchmarkQuestion],
    suggested_items: Sequence[tuple[str, QuestionCategory, str]],
) -> tuple[list[BenchmarkQuestion], int]:
    """Merge suggested questions into existing ones without overwriting targeted entries."""
    seen_texts = {_normalize_question_key(item.question) for item in existing}
    existing_ids = {item.id for item in existing}
    merged = list(existing)
    added = 0
    counter = 1

    for text, category, rationale in suggested_items:
        norm = _normalize_question_key(text)
        if norm in seen_texts:
            continue
        while f"sq-{counter}" in existing_ids:
            counter += 1
        new_id = f"sq-{counter}"
        existing_ids.add(new_id)
        seen_texts.add(norm)
        merged.append(
            BenchmarkQuestion(
                id=new_id,
                question=text,
                category=category,
                expect_abstention=(category == "abstention_probe"),
                rationale=rationale,
                source="suggested",
            )
        )
        added += 1
    return merged, added


def load_runs_from_experiment_dir(
    experiment_dir: Path,
    config: ExperimentConfig,
    question_set: QuestionSet,
) -> dict[str, list[tuple[str, ArenaRunRead]]]:
    """Load persisted raw ``ArenaRunRead`` snapshots from ``runs/<batch_id>/<question_id>.json``."""
    runs_dir = experiment_dir / "runs"
    result: dict[str, list[tuple[str, ArenaRunRead]]] = {}
    for resolved in config.resolve_all_batches():
        batch_dir = runs_dir / resolved.batch_id
        if not batch_dir.exists():
            continue
        batch_entries: list[tuple[str, ArenaRunRead]] = []
        selected_questions = question_set.select_for_batch(resolved)
        seen_qids: set[str] = set()
        for question in selected_questions:
            snap_path = batch_dir / f"{question.id}.json"
            if snap_path.exists():
                run = ArenaRunRead.model_validate_json(snap_path.read_text(encoding="utf-8"))
                batch_entries.append((question.id, run))
                seen_qids.add(question.id)
        for extra_file in sorted(batch_dir.glob("*.json")):
            qid = extra_file.stem
            if qid not in seen_qids:
                run = ArenaRunRead.model_validate_json(extra_file.read_text(encoding="utf-8"))
                batch_entries.append((qid, run))
        if batch_entries:
            result[resolved.batch_id] = batch_entries
    return result


def _estimate_side_cost_range(
    model_id: str,
    *,
    reranker_enabled: bool,
    reranker_model: str | None,
    llm_reranker_model: str | None,
    include_rerank_cost: bool,
) -> tuple[float, float]:
    low = calculate_cost_usd(model_id, input_tokens=1500, output_tokens=250)
    high = calculate_cost_usd(model_id, input_tokens=4500, output_tokens=700)
    if include_rerank_cost and reranker_enabled and reranker_model == "llm_listwise":
        rerank_model = llm_reranker_model or DEFAULT_JUDGE_MODEL
        low += calculate_cost_usd(rerank_model, input_tokens=1500, output_tokens=120)
        high += calculate_cost_usd(rerank_model, input_tokens=3000, output_tokens=250)
    return low, high


def estimate_dry_run(
    config: ExperimentConfig,
    question_set: QuestionSet,
    *,
    batch_ids: Sequence[str] | None = None,
) -> DryRunEstimate:
    """Estimate index jobs, query counts, USD spend range, and wall-clock time offline."""
    selected_batch_ids = set(batch_ids) if batch_ids is not None else None
    resolved_batches = [
        resolved
        for resolved in config.resolve_all_batches()
        if selected_batch_ids is None or resolved.batch_id in selected_batch_ids
    ]
    if selected_batch_ids is not None:
        known_ids = {b.id for b in config.batches}
        unknown = sorted(selected_batch_ids - known_ids)
        if unknown:
            raise KeyError(f"Unknown batch_id(s): {', '.join(unknown)}")

    required_indexes: list[str] = []
    seen_indexes: set[str] = set()
    batch_estimates: list[BatchDryRunEstimate] = []
    total_queries = 0
    answerable_queries = 0
    abstention_queries = 0
    total_low = 0.0
    total_high = 0.0
    sec_low = 0.0
    sec_high = 0.0

    for resolved in resolved_batches:
        for idx_key in (resolved.index_a_key, resolved.index_b_key):
            if idx_key not in seen_indexes:
                seen_indexes.add(idx_key)
                required_indexes.append(idx_key)

        questions = question_set.select_for_batch(resolved)
        q_count = len(questions)
        total_queries += q_count
        abst_count = sum(
            1 for q in questions if q.expect_abstention or q.category == "abstention_probe"
        )
        abstention_queries += abst_count
        answerable_queries += q_count - abst_count

        a_low, a_high = _estimate_side_cost_range(
            resolved.model_a,
            reranker_enabled=resolved.config_a.use_reranker,
            reranker_model=resolved.config_a.reranker_model,
            llm_reranker_model=resolved.config_a.llm_reranker_model,
            include_rerank_cost=True,
        )
        b_low, b_high = _estimate_side_cost_range(
            resolved.model_b,
            reranker_enabled=resolved.config_b.use_reranker,
            reranker_model=resolved.config_b.reranker_model,
            llm_reranker_model=resolved.config_b.llm_reranker_model,
            include_rerank_cost=resolved.mode != "model_comparison",
        )
        judge_low = 0.0
        judge_high = 0.0
        if resolved.run_eval:
            judge_id = resolved.judge_model or DEFAULT_JUDGE_MODEL
            judge_low = calculate_cost_usd(judge_id, input_tokens=4000, output_tokens=500)
            judge_high = calculate_cost_usd(judge_id, input_tokens=8000, output_tokens=900)

        per_query_low = a_low + b_low + judge_low
        per_query_high = a_high + b_high + judge_high
        b_cost_low = round(per_query_low * q_count, 6)
        b_cost_high = round(per_query_high * q_count, 6)
        b_sec_low = round((4.0 if resolved.run_eval else 2.0) * q_count, 1)
        b_sec_high = round((15.0 if resolved.run_eval else 8.0) * q_count, 1)

        total_low += b_cost_low
        total_high += b_cost_high
        sec_low += b_sec_low
        sec_high += b_sec_high

        batch_estimates.append(
            BatchDryRunEstimate(
                batch_id=resolved.batch_id,
                batch_label=resolved.batch_label,
                mode=resolved.mode,
                query_count=q_count,
                estimated_cost_usd_low=b_cost_low,
                estimated_cost_usd_high=b_cost_high,
                estimated_seconds_low=b_sec_low,
                estimated_seconds_high=b_sec_high,
            )
        )

    return DryRunEstimate(
        slug=config.shared.slug,
        title=config.shared.title,
        required_indexes=required_indexes,
        total_queries=total_queries,
        answerable_queries=answerable_queries,
        abstention_queries=abstention_queries,
        estimated_cost_usd_low=round(total_low, 6),
        estimated_cost_usd_high=round(total_high, 6),
        estimated_seconds_low=round(sec_low, 1),
        estimated_seconds_high=round(sec_high, 1),
        baseline_warnings=config.baseline_warnings(),
        batches=batch_estimates,
    )


@dataclass(frozen=True, slots=True)
class RunExecutionResult:
    """Outcome summary returned by ``RagBenchClient.run_experiment``."""

    state: RunState
    executed_count: int
    skipped_count: int
    halted_by_budget: bool
    state_path: Path


class _SseRunAccumulator:
    """Builds a fallback ``ArenaRunRead`` directly from parsed Arena SSE frames."""

    def __init__(self, request: ArenaStreamRequest) -> None:
        self.request = request
        self.run_id: UUID | None = None
        self.created_at: datetime = datetime.now(tz=UTC)
        self.retrieval_a: RetrievalSnapshot | None = None
        self.retrieval_b: RetrievalSnapshot | None = None
        self.parts_a: list[str] = []
        self.parts_b: list[str] = []
        self.metrics_a: SideMetrics | None = None
        self.metrics_b: SideMetrics | None = None
        self.eval_result: ArenaEvalResult | None = None
        self.langfuse_trace_id: str | None = None
        self.langfuse_trace_url: str | None = None
        self.errors_by_side: dict[str, str] = {}

    def apply_event(self, event_name: str, data_raw: str) -> None:
        """Apply one parsed SSE event payload to the accumulated run state."""
        if not data_raw:
            return
        payload = json.loads(data_raw)
        if not isinstance(payload, dict):
            return

        if event_name == "run_started":
            self.run_id = UUID(str(payload["run_id"]))
            raw_created = payload.get("created_at")
            if isinstance(raw_created, str) and raw_created:
                self.created_at = datetime.fromisoformat(raw_created)
        elif event_name == "retrieval":
            side = str(payload.get("side", ""))
            snapshot_data = {k: v for k, v in payload.items() if k != "side"}
            snapshot = RetrievalSnapshot.model_validate(snapshot_data)
            if side in {"shared", "a"}:
                self.retrieval_a = snapshot
            elif side == "b":
                self.retrieval_b = snapshot
        elif event_name == "delta":
            side = str(payload.get("side", ""))
            text = str(payload.get("text", ""))
            if side == "a":
                self.parts_a.append(text)
            elif side == "b":
                self.parts_b.append(text)
        elif event_name == "metrics":
            metrics = SideMetrics.model_validate(payload)
            if metrics.side == "a":
                self.metrics_a = metrics
            else:
                self.metrics_b = metrics
        elif event_name == "eval_result":
            self.eval_result = ArenaEvalResult.model_validate(payload)
        elif event_name == "error":
            side = str(payload.get("side", "global"))
            message = str(payload.get("message", "Unknown Arena streaming error."))
            if side == "global":
                raise BenchClientError(f"Arena stream failed: {message}")
            self.errors_by_side[side] = message
        elif event_name == "done":
            raw_tid = payload.get("langfuse_trace_id")
            raw_turl = payload.get("langfuse_trace_url")
            if isinstance(raw_tid, str) and raw_tid:
                self.langfuse_trace_id = raw_tid
            if isinstance(raw_turl, str) and raw_turl:
                self.langfuse_trace_url = raw_turl

    def to_arena_run_read(self) -> ArenaRunRead:
        """Finalize accumulated SSE frames into an ``ArenaRunRead`` fallback record."""
        if self.run_id is None or self.retrieval_a is None:
            raise BenchClientError("Arena SSE stream ended without run_started/retrieval frames.")
        cfg_a, cfg_b = self.request.resolved_configs()
        model_b = self.request.model_b or self.request.model_a
        metrics_a = self.metrics_a or SideMetrics(
            side="a",
            model=self.request.model_a,
            error=self.errors_by_side.get("a"),
        )
        metrics_b = self.metrics_b or SideMetrics(
            side="b",
            model=model_b,
            error=self.errors_by_side.get("b"),
        )
        return ArenaRunRead(
            id=self.run_id,
            document_id=self.request.document_id,
            mode=self.request.mode,
            query=self.request.query,
            index_a_id=self.request.index_a_id,
            index_b_id=self.request.index_b_id,
            model_a=self.request.model_a,
            model_b=model_b,
            retrieval_a=self.retrieval_a,
            retrieval_b=self.retrieval_b,
            response_a="".join(self.parts_a),
            response_b="".join(self.parts_b),
            metrics_a=metrics_a,
            metrics_b=metrics_b,
            eval_result=self.eval_result,
            config_a=cfg_a,
            config_b=cfg_b,
            batch_id=self.request.batch_id,
            batch_index=self.request.batch_index,
            batch_size=self.request.batch_size,
            langfuse_trace_id=self.langfuse_trace_id,
            langfuse_trace_url=self.langfuse_trace_url,
            created_at=self.created_at,
        )


def _extract_error_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
        if isinstance(data, dict) and "detail" in data:
            return str(data["detail"])
    except Exception:
        pass
    text = response.text.strip()
    return text[:400] if text else f"HTTP {response.status_code}"


def _parse_retry_after(header_value: str | None, attempt: int) -> float:
    if header_value is not None:
        try:
            seconds = float(header_value.strip())
            return max(0.0, min(seconds, 120.0))
        except ValueError:
            pass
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
                if attempt >= self._max_retries:
                    raise BenchClientError(
                        f"POST /api/v1/auth/login failed after {self._max_retries + 1} "
                        f"attempts: {exc}"
                    ) from exc
                await self._sleep_fn(float(min(30.0, 1.0 * (2**attempt))))
                attempt += 1
                continue

            if response.status_code == 401:
                raise BenchAuthError("Authentication failed: invalid access passcode.")

            retry_delay = self._retry_delay_for_response(
                response, attempt, method="POST", path="/api/v1/auth/login"
            )
            if retry_delay is not None:
                await self._sleep_fn(retry_delay)
                attempt += 1
                continue

            if response.status_code >= 400:
                raise BenchClientError(
                    f"Login failed with HTTP {response.status_code}: "
                    f"{_extract_error_detail(response)}"
                )
            token_resp = TokenResponse.model_validate(response.json())
            self._token = token_resp.access_token
            return token_resp

    async def _auth_headers(self) -> dict[str, str]:
        if self._token is None:
            await self.authenticate()
        assert self._token is not None
        return {"Authorization": f"Bearer {self._token}"}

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
            return float(min(30.0, 1.0 * (2**attempt)))
        return None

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
                if attempt >= self._max_retries:
                    raise BenchClientError(
                        f"{method} {path} failed after {self._max_retries + 1} attempts: {exc}"
                    ) from exc
                await self._sleep_fn(float(min(30.0, 1.0 * (2**attempt))))
                attempt += 1
                continue

            if response.status_code == 401:
                if not reauthed:
                    reauthed = True
                    await self.authenticate()
                    continue
                raise BenchAuthError(f"{method} {path} unauthorized (401) after token refresh.")

            retry_delay = self._retry_delay_for_response(
                response, attempt, method=method, path=path
            )
            if retry_delay is not None:
                await self._sleep_fn(retry_delay)
                attempt += 1
                continue

            if response.status_code >= 400:
                raise BenchClientError(
                    f"{method} {path} failed with HTTP {response.status_code}: "
                    f"{_extract_error_detail(response)}"
                )
            return response

    async def get_document(self, document_id: UUID) -> DocumentSummary:
        """Fetch metadata and index list for one accessible document."""
        resp = await self._request_with_retry("GET", f"/api/v1/documents/{document_id}")
        return DocumentSummary.model_validate(resp.json())

    async def list_documents(self) -> list[DocumentSummary]:
        """List accessible demo and session documents."""
        resp = await self._request_with_retry("GET", "/api/v1/documents")
        raw_items = resp.json()
        return [DocumentSummary.model_validate(item) for item in raw_items]

    async def ensure_document(
        self,
        doc_ref: ExperimentDocumentRef,
        experiment_dir: Path,
    ) -> DocumentSummary:
        """Fetch an existing document by ID/sha256 or upload the local file."""
        if doc_ref.document_id is not None:
            return await self.get_document(doc_ref.document_id)

        assert doc_ref.path is not None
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
        uploaded = UploadDocumentResponse.model_validate(resp.json())
        return uploaded.document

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
        raw_items = resp.json()
        return [ArenaRunRead.model_validate(item) for item in raw_items]

    async def stream_arena_run(self, request: ArenaStreamRequest) -> ArenaRunRead:
        """Execute one Arena query over SSE and return the persisted ``ArenaRunRead``."""
        payload_json = request.model_dump(mode="json")
        reauthed = False
        attempt = 0

        while True:
            accumulator = _SseRunAccumulator(request)
            headers = await self._auth_headers()
            try:
                async with self._client.stream(
                    "POST",
                    "/api/v1/arena/stream",
                    headers=headers,
                    json=payload_json,
                ) as response:
                    if response.status_code == 401:
                        await response.aread()
                        if not reauthed:
                            reauthed = True
                            await self.authenticate()
                            continue
                        raise BenchAuthError(
                            "POST /api/v1/arena/stream unauthorized (401) after token refresh."
                        )

                    if (
                        response.status_code == 429
                        or response.status_code in RETRYABLE_STATUS_CODES
                    ):
                        await response.aread()
                        retry_delay = self._retry_delay_for_response(
                            response, attempt, method="POST", path="/api/v1/arena/stream"
                        )
                        if retry_delay is not None:
                            await self._sleep_fn(retry_delay)
                            attempt += 1
                            continue

                    if response.status_code >= 400:
                        await response.aread()
                        raise BenchClientError(
                            f"POST /api/v1/arena/stream failed with HTTP {response.status_code}: "
                            f"{_extract_error_detail(response)}"
                        )

                    event_name = "message"
                    data_lines: list[str] = []
                    async for raw_line in response.aiter_lines():
                        line = raw_line.rstrip("\r")
                        if line == "":
                            if data_lines:
                                accumulator.apply_event(event_name, "\n".join(data_lines))
                            event_name = "message"
                            data_lines = []
                            continue
                        if line.startswith(":"):
                            continue
                        if line.startswith("event:"):
                            event_name = line[6:].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].lstrip())
                    if data_lines:
                        accumulator.apply_event(event_name, "\n".join(data_lines))
                    break
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise BenchClientError(
                        f"POST /api/v1/arena/stream failed after {self._max_retries + 1} "
                        f"attempts: {exc}"
                    ) from exc
                await self._sleep_fn(float(min(30.0, 1.0 * (2**attempt))))
                attempt += 1
                continue

        fallback_run = accumulator.to_arena_run_read()
        try:
            persisted_runs = await self.list_arena_runs(request.document_id, limit=20)
            for item in persisted_runs:
                if item.id == fallback_run.id:
                    if (
                        item.langfuse_trace_url is None
                        and fallback_run.langfuse_trace_url is not None
                    ):
                        return item.model_copy(
                            update={"langfuse_trace_url": fallback_run.langfuse_trace_url}
                        )
                    return item
        except BenchClientError:
            pass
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
        """Execute pending Arena queries sequentially with checkpoints and ``--max-usd`` guard."""
        selected_batch_ids = set(batch_ids) if batch_ids is not None else None
        resolved_batches = [
            resolved
            for resolved in config.resolve_all_batches()
            if selected_batch_ids is None or resolved.batch_id in selected_batch_ids
        ]
        if selected_batch_ids is not None:
            known = {b.id for b in config.batches}
            unknown = sorted(selected_batch_ids - known)
            if unknown:
                raise BenchClientError(f"Unknown batch_id(s): {', '.join(unknown)}")

        state_path = experiment_dir / ".state.json"
        if resume:
            state = load_run_state(state_path)
        elif selected_batch_ids is not None:
            state = load_run_state(state_path)
            state.completed = {
                key: rec
                for key, rec in state.completed.items()
                if rec.batch_id not in selected_batch_ids
            }
            state.total_spent_usd = round(
                sum(item.cost_usd for item in state.completed.values()),
                8,
            )
        else:
            state = RunState()
        state.halted_reason = None

        doc = await self.ensure_document(config.shared.document, experiment_dir)
        state.document_id = doc.id
        state.document_filename = doc.filename
        state.document_sha256 = doc.sha256

        needed_index_keys = {
            key
            for resolved in resolved_batches
            for key in (resolved.index_a_key, resolved.index_b_key)
        }
        needed_indexes = {k: config.shared.indexes[k] for k in sorted(needed_index_keys)}
        index_ids_by_key = await self.ensure_indexes(doc.id, needed_indexes)
        state.index_ids.update(index_ids_by_key)
        state.updated_at = datetime.now(tz=UTC).isoformat()
        atomic_write_model(state_path, state)

        pending_items: list[tuple[ResolvedBatchSpec, int, int, BenchmarkQuestion]] = []
        skipped_count = 0
        for resolved in resolved_batches:
            questions = question_set.select_for_batch(resolved)
            total_in_batch = len(questions)
            for idx, question in enumerate(questions):
                state_key = RunState.key_for(resolved.batch_id, question.id)
                if resume and state_key in state.completed:
                    snap_file = experiment_dir / state.completed[state_key].snapshot_path
                    if snap_file.exists():
                        skipped_count += 1
                        continue
                pending_items.append((resolved, idx, total_in_batch, question))

        executed_count = 0
        for pos, (resolved, batch_index, batch_size, question) in enumerate(pending_items):
            if max_usd is not None and state.total_spent_usd >= max_usd:
                state.halted_reason = (
                    f"Budget cap reached: spent ${state.total_spent_usd:.6f} >= "
                    f"--max-usd ${max_usd:.6f}."
                )
                state.updated_at = datetime.now(tz=UTC).isoformat()
                atomic_write_model(state_path, state)
                return RunExecutionResult(
                    state=state,
                    executed_count=executed_count,
                    skipped_count=skipped_count,
                    halted_by_budget=True,
                    state_path=state_path,
                )

            request = config.build_arena_request(
                resolved,
                document_id=doc.id,
                index_ids_by_key=state.index_ids,
                question=question,
                batch_index=batch_index,
                batch_size=batch_size,
            )
            run = await self.stream_arena_run(request)
            run_cost = compute_run_cost_usd(run)

            rel_snapshot = Path("runs") / resolved.batch_id / f"{question.id}.json"
            atomic_write_model(experiment_dir / rel_snapshot, run)

            state_key = RunState.key_for(resolved.batch_id, question.id)
            state.completed[state_key] = CompletedQueryRecord(
                batch_id=resolved.batch_id,
                question_id=question.id,
                run_id=run.id,
                snapshot_path=rel_snapshot.as_posix(),
                cost_usd=run_cost,
                completed_at=datetime.now(tz=UTC).isoformat(),
            )
            state.total_spent_usd = round(
                sum(item.cost_usd for item in state.completed.values()),
                8,
            )
            state.updated_at = datetime.now(tz=UTC).isoformat()
            atomic_write_model(state_path, state)
            executed_count += 1

            if delay_seconds > 0 and pos + 1 < len(pending_items):
                await self._sleep_fn(delay_seconds)

        return RunExecutionResult(
            state=state,
            executed_count=executed_count,
            skipped_count=skipped_count,
            halted_by_budget=False,
            state_path=state_path,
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
        """Validate ``conclusions.md`` + snapshots and publish to ``POST /api/v1/results``."""
        conclusions_path = experiment_dir / "conclusions.md"
        if not conclusions_path.exists():
            raise BenchPublishError(
                f"Missing {conclusions_path}. Author grounded conclusions.md before publishing."
            )
        conclusions_md = conclusions_path.read_text(encoding="utf-8").strip()
        if not conclusions_md:
            raise BenchPublishError("conclusions.md is empty; write conclusions before publishing.")

        runs_by_batch = load_runs_from_experiment_dir(experiment_dir, config, question_set)
        if not runs_by_batch:
            raise BenchPublishError(
                "No completed run snapshots found under runs/. Execute 'run' before 'publish'."
            )

        payload = build_report_payload(config, question_set, runs_by_batch)
        state = load_run_state(experiment_dir / ".state.json")
        doc_filename = (
            state.document_filename
            or config.shared.document.filename
            or (
                Path(config.shared.document.path).name
                if config.shared.document.path is not None
                else None
            )
            or f"{config.shared.slug}.txt"
        )
        experiment_meta: dict[str, Any] = {
            "experiment_slug": config.shared.slug,
            "document_filename": doc_filename,
            "baseline_index": config.shared.baseline_index,
            "indexes": {
                key: cfg.model_dump(mode="json") for key, cfg in config.shared.indexes.items()
            },
            "batches": [
                {
                    "id": b.batch_id,
                    "label": b.batch_label,
                    "mode": b.mode,
                    "side_a_label": b.side_a_label,
                    "side_b_label": b.side_b_label,
                    "baseline_side": b.baseline_side,
                }
                for b in config.resolve_all_batches()
            ],
        }
        create_body = BenchmarkReportCreate(
            title=config.shared.title,
            slug=slug_override or config.shared.slug,
            document_filename=doc_filename,
            is_public=is_public,
            conclusions_md=conclusions_md,
            experiment_meta=experiment_meta,
            side_a_label=payload.side_a_label,
            side_b_label=payload.side_b_label,
            payload=payload,
        )
        resp = await self._request_with_retry(
            "POST",
            "/api/v1/results",
            json=create_body.model_dump(mode="json"),
        )
        return BenchmarkReportDetail.model_validate(resp.json())
