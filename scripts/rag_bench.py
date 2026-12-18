"""Deterministic HTTP/SSE CLI runner for ChunkMe RAG benchmark experiments."""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from chunk_me.bench.analysis import analyze_experiment
from chunk_me.bench.client import (
    BenchClientError,
    BenchEnvSettings,
    RagBenchClient,
    _atomic_write_model,
    estimate_dry_run,
    load_runs_from_experiment_dir,
    merge_suggested_questions,
)
from chunk_me.bench.schemas import (
    BenchmarkQuestion,
    ExperimentConfig,
    QuestionSet,
    load_experiment_config,
    load_question_set,
    save_question_set,
    validate_experiment_cross_refs,
)
from chunk_me.schemas.retrieval import RetrieveRequest


def _load_config_and_questions(experiment_dir: Path) -> tuple[ExperimentConfig, QuestionSet]:
    config_path = experiment_dir / "configs.json"
    questions_path = experiment_dir / "questions.json"
    if not config_path.exists():
        raise FileNotFoundError(f"Missing {config_path}")
    if not questions_path.exists():
        raise FileNotFoundError(f"Missing {questions_path}")
    config = load_experiment_config(config_path)
    question_set = load_question_set(questions_path)
    validate_experiment_cross_refs(config, question_set)
    return config, question_set


def _cmd_validate(args: argparse.Namespace) -> int:
    experiment_dir = Path(args.experiment_dir)
    config, question_set = _load_config_and_questions(experiment_dir)
    resolved = config.resolve_all_batches()
    warnings = config.baseline_warnings()
    print(f"VALID: {config.shared.title} (slug={config.shared.slug})")
    print(f"  Indexes ({len(config.shared.indexes)}): {', '.join(config.shared.indexes.keys())}")
    print(f"  Questions: {len(question_set.questions)}")
    print(f"  Batches ({len(resolved)}):")
    for batch in resolved:
        selected = question_set.select_for_batch(batch)
        print(
            f"    - {batch.batch_id} [{batch.mode}] "
            f"{batch.side_a_label} vs {batch.side_b_label} "
            f"(baseline={batch.baseline_side}, queries={len(selected)})"
        )
    for warning in warnings:
        print(f"  WARNING: {warning}")
    return 0


def _cmd_dry_run(args: argparse.Namespace) -> int:
    experiment_dir = Path(args.experiment_dir)
    config, question_set = _load_config_and_questions(experiment_dir)
    estimate = estimate_dry_run(
        config,
        question_set,
        batch_ids=args.batch if args.batch else None,
    )
    print(json.dumps(estimate.model_dump(mode="json"), indent=2))
    return 0


async def _cmd_suggest_questions(args: argparse.Namespace) -> int:
    experiment_dir = Path(args.experiment_dir)
    config_path = experiment_dir / "configs.json"
    questions_path = experiment_dir / "questions.json"
    if not config_path.exists():
        raise FileNotFoundError(f"Missing {config_path}")
    config = load_experiment_config(config_path)
    existing: list[BenchmarkQuestion] = (
        load_question_set(questions_path).questions if questions_path.exists() else []
    )

    env_settings = BenchEnvSettings()
    base_url = args.base_url or env_settings.bench_base_url
    async with RagBenchClient(base_url=base_url, passcode=args.passcode) as client:
        doc = await client.ensure_document(config.shared.document, experiment_dir)
        resp = await client.suggest_questions(doc.id, force_refresh=args.force_refresh)

    suggested_tuples = [(q.question, q.category, q.rationale) for q in resp.questions]
    merged, added = merge_suggested_questions(existing, suggested_tuples)
    save_question_set(questions_path, merged)
    print(
        f"Suggested questions fetched (model={resp.model}, cached={resp.cached}): "
        f"added {added}, total {len(merged)} in {questions_path}"
    )
    return 0


async def _cmd_retrieve(args: argparse.Namespace) -> int:
    experiment_dir = Path(args.experiment_dir)
    config = load_experiment_config(experiment_dir / "configs.json")

    question_text: str | None = args.query
    if args.question_id is not None:
        qset = load_question_set(experiment_dir / "questions.json")
        lookup = qset.by_id()
        if args.question_id not in lookup:
            raise ValueError(f"Unknown --question-id '{args.question_id}'.")
        question_text = lookup[args.question_id].question
    if not question_text:
        raise ValueError("Provide either --query or --question-id for retrieve.")

    pipeline_cfg = config.shared.pipeline_defaults
    index_key: str | None = args.index
    if args.batch is not None:
        resolved = config.resolve_batch(args.batch)
        if args.side == "b":
            pipeline_cfg = resolved.config_b
            if index_key is None:
                index_key = resolved.index_b_key
        else:
            pipeline_cfg = resolved.config_a
            if index_key is None:
                index_key = resolved.index_a_key
    elif index_key is None:
        index_key = config.shared.baseline_index or next(iter(config.shared.indexes))

    if index_key not in config.shared.indexes:
        raise ValueError(f"Unknown index '{index_key}' in configs.json.")

    top_k = args.top_k if args.top_k is not None else pipeline_cfg.top_k
    env_settings = BenchEnvSettings()
    base_url = args.base_url or env_settings.bench_base_url

    async with RagBenchClient(base_url=base_url, passcode=args.passcode) as client:
        doc = await client.ensure_document(config.shared.document, experiment_dir)
        index_ids = await client.ensure_indexes(
            doc.id,
            {index_key: config.shared.indexes[index_key]},
        )
        req = RetrieveRequest(
            query=question_text,
            index_id=index_ids[index_key],
            top_k=top_k,
            use_reranker=pipeline_cfg.use_reranker,
            reranker_model=pipeline_cfg.reranker_model,
            llm_reranker_model=pipeline_cfg.llm_reranker_model,
            rrf_k=pipeline_cfg.rrf_k,
            retrieval_mode=pipeline_cfg.retrieval_mode,
            dense_weight=pipeline_cfg.dense_weight,
            sparse_weight=pipeline_cfg.sparse_weight,
            hydrate_parents=pipeline_cfg.hydrate_parents,
            rerank_target=pipeline_cfg.rerank_target,
            parent_score_aggregation=pipeline_cfg.parent_score_aggregation,
            fts_mode=pipeline_cfg.fts_mode,
            fts_length_norm=pipeline_cfg.fts_length_norm,
            candidate_multiplier=pipeline_cfg.candidate_multiplier,
            min_candidates=pipeline_cfg.min_candidates,
            rerank_pool_size=pipeline_cfg.rerank_pool_size,
            max_context_tokens=pipeline_cfg.max_context_tokens,
        )
        resp = await client.retrieve(doc.id, req)

    summary = {
        "document_id": str(resp.document_id),
        "index_key": index_key,
        "index_id": str(resp.index_id),
        "query": resp.query,
        "telemetry": resp.telemetry.model_dump(mode="json"),
        "chunks": [
            {
                "final_rank": c.final_rank,
                "raw_rank": c.raw_rank,
                "page_number": c.page_number,
                "section_path": c.section_path,
                "rrf_score": c.rrf_score,
                "rerank_score": c.rerank_score,
                "preview": c.content[:180],
            }
            for c in resp.chunks
        ],
        "near_miss_chunks": [
            {
                "final_rank": c.final_rank,
                "raw_rank": c.raw_rank,
                "page_number": c.page_number,
                "section_path": c.section_path,
                "rrf_score": c.rrf_score,
                "rerank_score": c.rerank_score,
                "preview": c.content[:180],
            }
            for c in resp.near_miss_chunks
        ],
    }
    print(json.dumps(summary, indent=2))
    return 0


async def _cmd_run(args: argparse.Namespace) -> int:
    experiment_dir = Path(args.experiment_dir)
    config, question_set = _load_config_and_questions(experiment_dir)
    env_settings = BenchEnvSettings()
    base_url = args.base_url or env_settings.bench_base_url

    async with RagBenchClient(base_url=base_url, passcode=args.passcode) as client:
        result = await client.run_experiment(
            experiment_dir,
            config,
            question_set,
            max_usd=args.max_usd,
            batch_ids=args.batch if args.batch else None,
            delay_seconds=args.delay,
            resume=not args.no_resume,
        )

    print(
        f"RUN COMPLETE: executed={result.executed_count}, skipped={result.skipped_count}, "
        f"total_spent_usd=${result.state.total_spent_usd:.6f}, "
        f"halted_by_budget={result.halted_by_budget}"
    )
    if result.state.halted_reason:
        print(f"  HALT REASON: {result.state.halted_reason}")
    print(f"  State file: {result.state_path}")
    return 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    experiment_dir = Path(args.experiment_dir)
    config, question_set = _load_config_and_questions(experiment_dir)
    runs_by_batch = load_runs_from_experiment_dir(experiment_dir, config, question_set)
    summary = analyze_experiment(config, question_set, runs_by_batch)

    out_path = (
        Path(args.output) if args.output else experiment_dir / "runs" / "analysis_summary.json"
    )
    _atomic_write_model(out_path, summary)
    print(f"ANALYSIS SAVED: {out_path}")
    print(
        f"  Total runs: {summary.total_runs} | Total cost: ${summary.total_cost_usd:.6f} | "
        f"Failures (A/B/Combined): "
        f"{summary.failure_taxonomy.side_a.total_failures}/"
        f"{summary.failure_taxonomy.side_b.total_failures}/"
        f"{summary.failure_taxonomy.combined.total_failures}"
    )
    for batch in summary.batches:
        print(
            f"  Batch {batch.batch_id} ({batch.side_a_label} vs {batch.side_b_label}): "
            f"runs={batch.total_runs}, cost=${batch.total_cost_usd:.6f}, "
            f"wins(A/B/Tie)={batch.answerable.wins_a}/{batch.answerable.wins_b}/"
            f"{batch.answerable.ties}, abstention_pass(A/B)="
            f"{batch.abstention.pass_rate_a}/{batch.abstention.pass_rate_b}"
        )
    print(f"  Top failure slices: {len(summary.top_failure_slices)}")
    return 0


async def _cmd_publish(args: argparse.Namespace) -> int:
    experiment_dir = Path(args.experiment_dir)
    config, question_set = _load_config_and_questions(experiment_dir)
    env_settings = BenchEnvSettings()
    base_url = args.base_url or env_settings.bench_base_url

    async with RagBenchClient(base_url=base_url, passcode=args.passcode) as client:
        report = await client.publish_experiment(
            experiment_dir,
            config,
            question_set,
            is_public=args.public,
            slug_override=args.slug,
        )

    slug_or_id = report.slug or str(report.id)
    print(
        f"PUBLISHED: id={report.id} slug={report.slug} public={report.is_public} "
        f"url=/results/{slug_or_id}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for ``rag_bench.py``."""
    parser = argparse.ArgumentParser(
        prog="rag_bench.py",
        description="Deterministic HTTP/SSE RAG benchmark runner for ChunkMe.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_validate = subparsers.add_parser(
        "validate",
        help="Validate configs.json, questions.json, and Baseline-First invariants offline.",
    )
    p_validate.add_argument("experiment_dir", help="Path to experiments/<date>-<slug>/")

    p_dry = subparsers.add_parser(
        "dry-run",
        help="Estimate index jobs, query counts, USD spend range, and wall-clock time offline.",
    )
    p_dry.add_argument("experiment_dir", help="Path to experiments/<date>-<slug>/")
    p_dry.add_argument(
        "--batch",
        action="append",
        default=[],
        help="Optional batch ID to estimate (repeatable).",
    )

    p_suggest = subparsers.add_parser(
        "suggest-questions",
        help="Generate synthetic questions via API and merge them into questions.json.",
    )
    p_suggest.add_argument("experiment_dir", help="Path to experiments/<date>-<slug>/")
    p_suggest.add_argument("--base-url", default=None, help="ChunkMe backend base URL.")
    p_suggest.add_argument("--passcode", default=None, help="Access passcode (defaults to .env).")
    p_suggest.add_argument(
        "--force-refresh",
        action="store_true",
        help="Bypass Redis 24h cache and regenerate questions.",
    )

    p_retrieve = subparsers.add_parser(
        "retrieve",
        help="Run a low-cost retrieval-only probe without LLM generation.",
    )
    p_retrieve.add_argument("experiment_dir", help="Path to experiments/<date>-<slug>/")
    p_retrieve.add_argument("--index", default=None, help="Index key from configs.json.")
    p_retrieve.add_argument("--batch", default=None, help="Optional batch ID for side settings.")
    p_retrieve.add_argument("--side", choices=["a", "b"], default="a", help="Batch side (a or b).")
    p_retrieve.add_argument("--query", default=None, help="Explicit query string.")
    p_retrieve.add_argument("--question-id", default=None, help="Question ID from questions.json.")
    p_retrieve.add_argument("--top-k", type=int, default=None, help="Override top_k.")
    p_retrieve.add_argument("--base-url", default=None, help="ChunkMe backend base URL.")
    p_retrieve.add_argument("--passcode", default=None, help="Access passcode (defaults to .env).")

    p_run = subparsers.add_parser(
        "run",
        help="Execute Arena batches over HTTP/SSE with checkpoints and --max-usd guard.",
    )
    p_run.add_argument("experiment_dir", help="Path to experiments/<date>-<slug>/")
    p_run.add_argument("--base-url", default=None, help="ChunkMe backend base URL.")
    p_run.add_argument("--passcode", default=None, help="Access passcode (defaults to .env).")
    p_run.add_argument(
        "--max-usd",
        type=float,
        default=None,
        help="Halt cleanly before launching the next query once cumulative spend reaches this cap.",
    )
    p_run.add_argument(
        "--batch",
        action="append",
        default=[],
        help="Optional batch ID to execute (repeatable).",
    )
    p_run.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="Optional pacing delay in seconds between queries.",
    )
    p_run.add_argument(
        "--no-resume",
        action="store_true",
        help="Ignore existing .state.json and re-run selected queries.",
    )

    p_analyze = subparsers.add_parser(
        "analyze",
        help="Distill runs/ snapshots into runs/analysis_summary.json offline.",
    )
    p_analyze.add_argument("experiment_dir", help="Path to experiments/<date>-<slug>/")
    p_analyze.add_argument(
        "--output",
        default=None,
        help="Output path (defaults to <experiment_dir>/runs/analysis_summary.json).",
    )

    p_publish = subparsers.add_parser(
        "publish",
        help="Publish completed snapshots and conclusions.md to POST /api/v1/results.",
    )
    p_publish.add_argument("experiment_dir", help="Path to experiments/<date>-<slug>/")
    p_publish.add_argument("--base-url", default=None, help="ChunkMe backend base URL.")
    p_publish.add_argument("--passcode", default=None, help="Access passcode (defaults to .env).")
    p_publish.add_argument(
        "--public",
        action="store_true",
        help="Publish report as public (requires admin passcode).",
    )
    p_publish.add_argument("--slug", default=None, help="Optional report slug override.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning POSIX exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            return _cmd_validate(args)
        if args.command == "dry-run":
            return _cmd_dry_run(args)
        if args.command == "suggest-questions":
            return asyncio.run(_cmd_suggest_questions(args))
        if args.command == "retrieve":
            return asyncio.run(_cmd_retrieve(args))
        if args.command == "run":
            return asyncio.run(_cmd_run(args))
        if args.command == "analyze":
            return _cmd_analyze(args)
        if args.command == "publish":
            return asyncio.run(_cmd_publish(args))
    except (BenchClientError, FileNotFoundError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
