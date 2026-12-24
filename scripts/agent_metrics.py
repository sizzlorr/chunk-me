"""Offline empirical governance metrics and SPC gap-diagnostics CLI for chunk_me (M22)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from agent_metrics_core import (
    DEFAULT_METRICS_DIR,
    DEFAULT_PROTOCOL_VERSION,
    BaselineReport,
    GovernanceGap,
    HookEvent,
    MetricsSummary,
    ReviewerStats,
    RootCauseAudits,
    RunRecord,
    append_run,
    compute_scope_drift,
    compute_summary,
    current_branch,
    detect_gaps,
    extract_planned_files,
    git_touched_files,
    load_events,
    load_runs,
    mine_git_baseline,
    utc_now_iso,
)

__all__ = [
    "DEFAULT_METRICS_DIR",
    "DEFAULT_PROTOCOL_VERSION",
    "BaselineReport",
    "GovernanceGap",
    "HookEvent",
    "MetricsSummary",
    "ReviewerStats",
    "RootCauseAudits",
    "RunRecord",
    "append_run",
    "compute_scope_drift",
    "compute_summary",
    "detect_gaps",
    "extract_planned_files",
    "load_events",
    "load_runs",
    "main",
    "mine_git_baseline",
]


def _parse_reviewer_arg(raw: str) -> tuple[str, ReviewerStats]:
    parts = raw.split(":")
    if len(parts) != 4:
        raise ValueError(f"Invalid --reviewer '{raw}': expected 'name:raised:confirmed:dismissed'.")
    name = parts[0].strip()
    if not name:
        raise ValueError(f"Empty reviewer name in '{raw}'.")
    raised, confirmed, dismissed = (int(parts[1]), int(parts[2]), int(parts[3]))
    return (name, ReviewerStats(raised=raised, confirmed=confirmed, dismissed=dismissed))


def _parse_count_arg(raw: str, flag: str) -> tuple[str, int]:
    name, sep, count_str = raw.partition(":")
    if not sep or not name.strip():
        raise ValueError(f"Invalid {flag} '{raw}': expected 'name:count'.")
    count = int(count_str)
    if count < 0:
        raise ValueError(f"Negative count in {flag} '{raw}'.")
    return (name.strip(), count)


def _resolve_scope_drift_args(
    args: argparse.Namespace,
    repo_root: Path,
) -> tuple[list[str], int, int]:
    drift_files = list(args.scope_drift_file or [])
    planned_count = int(args.planned_files)
    touched_count = int(args.touched_files)

    plan_arg: str | None = getattr(args, "auto_scope_drift_from_plan", None)
    if plan_arg:
        plan_path = Path(plan_arg)
        if not plan_path.is_absolute():
            plan_path = repo_root / plan_path
        if not plan_path.is_file():
            raise ValueError(f"Plan file not found for --auto-scope-drift-from-plan: {plan_path}")
        planned = extract_planned_files(plan_path.read_text(encoding="utf-8"))
        touched = git_touched_files(repo_root)
        drift_files = compute_scope_drift(planned, touched)
        planned_count = len(planned)
        touched_count = len(touched)

    return (drift_files, planned_count, touched_count)


def _cmd_baseline(args: argparse.Namespace, repo_root: Path) -> int:
    report = mine_git_baseline(
        repo_root,
        limit=args.limit,
        window_commits=args.window_commits,
    )
    if args.write:
        metrics_dir = Path(args.metrics_dir)
        metrics_dir.mkdir(parents=True, exist_ok=True)
        out_path = metrics_dir / "baseline.json"
        out_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(report.model_dump_json(indent=2))
        return 0

    print(f"Baseline Report ({report.protocol_version}, window={report.window_commits} commits)")
    print(f"  Commits scanned:               {report.commits_scanned}")
    print(f"  Feature commits matched:       {report.feature_commits}")
    print(f"  Review rework commits:         {report.review_rework_commits}")
    print(f"  Fix commits total:             {report.fix_commits}")
    print(
        f"  Features w/ escaped defects:   {report.features_with_escaped_defects} "
        f"({report.escaped_defect_rate_pct:.1f}%)"
    )
    if report.escaped_defect_examples:
        print("  Examples:")
        for ex in report.escaped_defect_examples:
            print(f"    - {ex}")
    return 0


def _cmd_record_review(args: argparse.Namespace, repo_root: Path) -> int:
    reviewers = dict(_parse_reviewer_arg(raw) for raw in (args.reviewer or []))
    categories: dict[str, int] = {}
    for raw in args.category or []:
        name, count = _parse_count_arg(raw, "--category")
        categories[name] = categories.get(name, 0) + count

    severities: dict[str, int] = {}
    for raw in args.severity or []:
        name, count = _parse_count_arg(raw, "--severity")
        severities[name] = severities.get(name, 0) + count

    drift_files, planned_count, touched_count = _resolve_scope_drift_args(args, repo_root)
    record = RunRecord(
        ts=utc_now_iso(),
        record_type="review",
        feature_id=args.feature_id,
        branch=args.branch or current_branch(repo_root),
        protocol_version=args.protocol_version,
        verdict=args.verdict,
        rounds_to_pass=args.rounds,
        reviewers=reviewers,
        confirmed_by_category=categories,
        confirmed_by_severity=severities,
        worker_replacements=args.worker_replacements,
        tampering_events=args.tampering_events,
        root_cause_audits=RootCauseAudits(
            worker_fault=args.worker_faults,
            spec_fault=args.spec_faults,
        ),
        scope_drift_files=drift_files,
        planned_files_count=planned_count,
        touched_files_count=touched_count,
    )
    runs_path = Path(args.metrics_dir) / "runs.jsonl"
    append_run(runs_path, record)
    print(f"Recorded review run for '{record.feature_id}' -> {runs_path}")
    return 0


def _cmd_record_ship(args: argparse.Namespace, repo_root: Path) -> int:
    drift_files, planned_count, touched_count = _resolve_scope_drift_args(args, repo_root)
    record = RunRecord(
        ts=utc_now_iso(),
        record_type="ship",
        feature_id=args.feature_id,
        branch=args.branch or current_branch(repo_root),
        protocol_version=args.protocol_version,
        verdict=args.verdict,
        rounds_to_pass=0,
        scope_drift_files=drift_files,
        planned_files_count=planned_count,
        touched_files_count=touched_count,
    )
    runs_path = Path(args.metrics_dir) / "runs.jsonl"
    append_run(runs_path, record)
    print(f"Recorded ship run for '{record.feature_id}' -> {runs_path}")
    return 0


def _load_baseline_if_needed(
    args: argparse.Namespace,
    repo_root: Path,
) -> BaselineReport | None:
    if args.include_git_baseline:
        return mine_git_baseline(repo_root)
    baseline_path = Path(args.metrics_dir) / "baseline.json"
    if baseline_path.is_file():
        try:
            return BaselineReport.model_validate_json(baseline_path.read_text(encoding="utf-8"))
        except ValueError:
            return None
    return None


def _cmd_summary(args: argparse.Namespace, repo_root: Path) -> int:
    metrics_dir = Path(args.metrics_dir)
    events, skipped_events = load_events(metrics_dir / "events.jsonl")
    runs, skipped_runs = load_runs(metrics_dir / "runs.jsonl")
    baseline = _load_baseline_if_needed(args, repo_root)
    summary = compute_summary(
        events,
        runs,
        protocol_version=args.protocol_version,
        baseline=baseline,
    )
    if args.json:
        print(summary.model_dump_json(indent=2))
        return 0

    print(f"Governance Metrics Summary (protocol={summary.protocol_version})")
    print(
        f"  Data loaded: {summary.events_count} events, {summary.reviews_count} reviews, "
        f"{summary.ships_count} ships"
    )
    if skipped_events or skipped_runs:
        print(f"  Skipped corrupt lines: events={skipped_events}, runs={skipped_runs}")
    escaped = (
        f"{summary.escaped_defect_rate_pct:.1f}%"
        if summary.escaped_defect_rate_pct is not None
        else "n/a (run baseline --write or --include-git-baseline)"
    )
    print(f"  1. Escaped Defect Rate:        {escaped}")
    print(
        f"  2. Hook Denies / Stop Fails:   {sum(summary.hook_denies_by_rule.values())} denies "
        f"{summary.hook_denies_by_rule}, {summary.stop_lint_fails} stop_lint_fails"
    )
    if summary.gate_stats:
        print("  3. Gate First-Pass Rates:")
        for tool, gs in summary.gate_stats.items():
            print(
                f"     - {tool}: {gs.first_pass_rate_pct:.1f}% first-pass "
                f"({gs.first_pass_sessions}/{gs.total_sessions} sessions), "
                f"{gs.pass_rate_pct:.1f}% overall ({gs.passed}/{gs.total})"
            )
    else:
        print("  3. Gate First-Pass Rates:      n/a")
    if summary.gate_chain_failures:
        print(f"     - gate_chain failures: {summary.gate_chain_failures} (unattributed)")
    if summary.reviewer_precision:
        print("  4. Reviewer Precision:")
        for name, rp in summary.reviewer_precision.items():
            print(
                f"     - {name}: {rp.precision_pct:.1f}% "
                f"({rp.confirmed}/{rp.raised} confirmed, {rp.dismissed} dismissed)"
            )
    else:
        print("  4. Reviewer Precision:         n/a")
    print(f"  5. Top Confirmed Categories:   {summary.top_confirmed_categories or 'none'}")
    print(
        f"  6. Mean Rounds / Escalations:  {summary.mean_rounds_to_pass:.2f} rounds, "
        f"{summary.escalation_rate_pct:.1f}% escalated"
    )
    print(
        f"  7. Root-Cause Audits:          spec_fault={summary.spec_faults}, "
        f"worker_fault={summary.worker_faults} ({summary.spec_fault_pct:.1f}% spec_fault)"
    )
    print(
        f"  8. Scope Drift:                {summary.scope_drift_pct:.1f}% "
        f"({summary.scope_drift_files_total}/{summary.touched_files_total} files across "
        f"{summary.drift_features_count} features)"
    )
    return 0


def _cmd_gaps(args: argparse.Namespace, repo_root: Path) -> int:
    metrics_dir = Path(args.metrics_dir)
    events, _ = load_events(metrics_dir / "events.jsonl")
    runs, _ = load_runs(metrics_dir / "runs.jsonl")
    baseline = _load_baseline_if_needed(args, repo_root)
    summary = compute_summary(
        events,
        runs,
        protocol_version=args.protocol_version,
        baseline=baseline,
    )
    gaps = detect_gaps(summary)
    if args.json:
        print(json.dumps([g.model_dump() for g in gaps], indent=2))
        return 0

    if not gaps:
        print("No governance gaps triggered under current SPC thresholds.")
        return 0

    print(f"Governance Gaps Detected ({len(gaps)}):")
    for gap in gaps:
        print(f"  [{gap.priority}] {gap.metric}: {gap.observed}")
        print(f"       -> {gap.recommendation}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent_metrics",
        description="Empirical agent governance metrics & SPC gap diagnostics for chunk_me.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("baseline", help="Mine git history for a retrospective v0-baseline.")
    p_base.add_argument("--limit", type=int, default=30)
    p_base.add_argument("--window-commits", type=int, default=15)
    p_base.add_argument("--metrics-dir", default=str(DEFAULT_METRICS_DIR))
    p_base.add_argument("--write", action="store_true")
    p_base.add_argument("--json", action="store_true")

    p_rev = sub.add_parser("record-review", help="Append a review record to runs.jsonl.")
    p_rev.add_argument("--feature-id", required=True)
    p_rev.add_argument("--branch", default=None)
    p_rev.add_argument("--verdict", choices=("CLEAN_PASS", "ESCALATED"), default="CLEAN_PASS")
    p_rev.add_argument("--rounds", type=int, default=1)
    p_rev.add_argument("--protocol-version", default=DEFAULT_PROTOCOL_VERSION)
    p_rev.add_argument("--reviewer", action="append", default=[])
    p_rev.add_argument("--category", action="append", default=[])
    p_rev.add_argument("--severity", action="append", default=[])
    p_rev.add_argument("--worker-replacements", type=int, default=0)
    p_rev.add_argument("--tampering-events", type=int, default=0)
    p_rev.add_argument("--worker-faults", type=int, default=0)
    p_rev.add_argument("--spec-faults", type=int, default=0)
    p_rev.add_argument("--planned-files", type=int, default=0)
    p_rev.add_argument("--touched-files", type=int, default=0)
    p_rev.add_argument("--scope-drift-file", action="append", default=[])
    p_rev.add_argument("--auto-scope-drift-from-plan", default=None)
    p_rev.add_argument("--metrics-dir", default=str(DEFAULT_METRICS_DIR))

    p_ship = sub.add_parser("record-ship", help="Append a ship record to runs.jsonl.")
    p_ship.add_argument("--feature-id", required=True)
    p_ship.add_argument("--branch", default=None)
    p_ship.add_argument("--protocol-version", default=DEFAULT_PROTOCOL_VERSION)
    p_ship.add_argument("--verdict", choices=("CLEAN_PASS", "ESCALATED"), default="CLEAN_PASS")
    p_ship.add_argument("--planned-files", type=int, default=0)
    p_ship.add_argument("--touched-files", type=int, default=0)
    p_ship.add_argument("--scope-drift-file", action="append", default=[])
    p_ship.add_argument("--auto-scope-drift-from-plan", default=None)
    p_ship.add_argument("--metrics-dir", default=str(DEFAULT_METRICS_DIR))

    p_sum = sub.add_parser("summary", help="Print the 8-KPI governance metrics scorecard.")
    p_sum.add_argument("--protocol-version", default=None)
    p_sum.add_argument("--metrics-dir", default=str(DEFAULT_METRICS_DIR))
    p_sum.add_argument("--include-git-baseline", action="store_true")
    p_sum.add_argument("--json", action="store_true")

    p_gaps = sub.add_parser("gaps", help="Evaluate SPC diagnostic thresholds and list fixes.")
    p_gaps.add_argument("--protocol-version", default=None)
    p_gaps.add_argument("--metrics-dir", default=str(DEFAULT_METRICS_DIR))
    p_gaps.add_argument("--include-git-baseline", action="store_true")
    p_gaps.add_argument("--json", action="store_true")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for governance metrics recording and diagnostics."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    repo_root = Path.cwd().resolve()

    try:
        if args.command == "baseline":
            return _cmd_baseline(args, repo_root)
        if args.command == "record-review":
            return _cmd_record_review(args, repo_root)
        if args.command == "record-ship":
            return _cmd_record_ship(args, repo_root)
        if args.command == "summary":
            return _cmd_summary(args, repo_root)
        if args.command == "gaps":
            return _cmd_gaps(args, repo_root)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    parser.error(f"Unknown command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
