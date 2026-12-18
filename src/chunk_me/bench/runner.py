"""Offline run state, snapshot loading, experiment execution, and report publishing."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from chunk_me.bench.analysis import build_report_payload, compute_run_cost_usd
from chunk_me.bench.errors import BenchClientError, BenchPublishError
from chunk_me.bench.estimator import select_batches
from chunk_me.bench.schemas import (
    BenchmarkQuestion,
    CompletedQueryRecord,
    ExperimentConfig,
    ExperimentDocumentRef,
    QuestionSet,
    ResolvedBatchSpec,
    RunState,
    atomic_write_model,
)
from chunk_me.schemas.arena import ArenaRunRead, ArenaStreamRequest
from chunk_me.schemas.chunking import ChunkingConfig
from chunk_me.schemas.documents import DocumentSummary
from chunk_me.schemas.query_generator import QuestionCategory
from chunk_me.schemas.results import BenchmarkReportCreate, BenchmarkReportDetail


class BenchApiClient(Protocol):
    """Subset of ``RagBenchClient`` transport methods required by orchestration."""

    async def ensure_document(
        self,
        doc_ref: ExperimentDocumentRef,
        experiment_dir: Path,
    ) -> DocumentSummary:
        """Resolve or upload the experiment document."""
        ...

    async def ensure_indexes(
        self,
        document_id: UUID,
        indexes: Mapping[str, ChunkingConfig],
        *,
        poll_interval: float = 1.0,
        poll_timeout: float = 300.0,
    ) -> dict[str, UUID]:
        """Ensure all referenced chunking indexes exist and reach ``ready``."""
        ...

    async def stream_arena_run(self, request: ArenaStreamRequest) -> ArenaRunRead:
        """Execute one Arena query over SSE and return the persisted run."""
        ...

    async def create_result(self, body: BenchmarkReportCreate) -> BenchmarkReportDetail:
        """Submit a constructed benchmark report to ``POST /api/v1/results``."""
        ...

    async def sleep(self, seconds: float) -> None:
        """Pause execution for ``seconds`` using the client's injected sleeper."""
        ...


@dataclass(frozen=True, slots=True)
class RunExecutionResult:
    """Outcome summary returned by ``run_experiment``."""

    state: RunState
    executed_count: int
    skipped_count: int
    halted_by_budget: bool
    state_path: Path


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


def _init_run_state(
    state_path: Path,
    *,
    resume: bool,
    selected_batch_ids: set[str] | None,
) -> RunState:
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
    return state


def _collect_pending_queries(
    experiment_dir: Path,
    resolved_batches: Sequence[ResolvedBatchSpec],
    question_set: QuestionSet,
    state: RunState,
    *,
    resume: bool,
) -> tuple[list[tuple[ResolvedBatchSpec, int, int, BenchmarkQuestion]], int]:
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
    return pending_items, skipped_count


def _record_completed_query(
    experiment_dir: Path,
    state_path: Path,
    state: RunState,
    *,
    batch_id: str,
    question_id: str,
    run: ArenaRunRead,
) -> None:
    run_cost = compute_run_cost_usd(run)
    rel_snapshot = Path("runs") / batch_id / f"{question_id}.json"
    atomic_write_model(experiment_dir / rel_snapshot, run)

    state_key = RunState.key_for(batch_id, question_id)
    state.completed[state_key] = CompletedQueryRecord(
        batch_id=batch_id,
        question_id=question_id,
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


async def run_experiment(
    client: BenchApiClient,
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
    try:
        resolved_batches = select_batches(config, batch_ids)
    except KeyError as exc:
        msg = str(exc.args[0]) if exc.args else str(exc)
        raise BenchClientError(msg) from exc

    selected_batch_ids = set(batch_ids) if batch_ids is not None else None
    state_path = experiment_dir / ".state.json"
    state = _init_run_state(
        state_path,
        resume=resume,
        selected_batch_ids=selected_batch_ids,
    )

    doc = await client.ensure_document(config.shared.document, experiment_dir)
    state.document_id = doc.id
    state.document_filename = doc.filename
    state.document_sha256 = doc.sha256

    needed_index_keys = {
        key for resolved in resolved_batches for key in (resolved.index_a_key, resolved.index_b_key)
    }
    needed_indexes = {k: config.shared.indexes[k] for k in sorted(needed_index_keys)}
    index_ids_by_key = await client.ensure_indexes(doc.id, needed_indexes)
    state.index_ids.update(index_ids_by_key)
    state.updated_at = datetime.now(tz=UTC).isoformat()
    atomic_write_model(state_path, state)

    pending_items, skipped_count = _collect_pending_queries(
        experiment_dir,
        resolved_batches,
        question_set,
        state,
        resume=resume,
    )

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
        run = await client.stream_arena_run(request)
        _record_completed_query(
            experiment_dir,
            state_path,
            state,
            batch_id=resolved.batch_id,
            question_id=question.id,
            run=run,
        )
        executed_count += 1

        if delay_seconds > 0 and pos + 1 < len(pending_items):
            await client.sleep(delay_seconds)

    return RunExecutionResult(
        state=state,
        executed_count=executed_count,
        skipped_count=skipped_count,
        halted_by_budget=False,
        state_path=state_path,
    )


def _build_report_create_body(
    experiment_dir: Path,
    config: ExperimentConfig,
    question_set: QuestionSet,
    *,
    is_public: bool,
    slug_override: str | None,
) -> BenchmarkReportCreate:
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
        "indexes": {key: cfg.model_dump(mode="json") for key, cfg in config.shared.indexes.items()},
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
    return BenchmarkReportCreate(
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


async def publish_experiment(
    client: BenchApiClient,
    experiment_dir: Path,
    config: ExperimentConfig,
    question_set: QuestionSet,
    *,
    is_public: bool = False,
    slug_override: str | None = None,
) -> BenchmarkReportDetail:
    """Validate ``conclusions.md`` + snapshots and publish to ``POST /api/v1/results``."""
    create_body = _build_report_create_body(
        experiment_dir,
        config,
        question_set,
        is_public=is_public,
        slug_override=slug_override,
    )
    return await client.create_result(create_body)
