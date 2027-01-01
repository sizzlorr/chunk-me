"""Core models, JSONL I/O, git-baseline mining, KPI rollups, and SPC diagnostics (M22)."""

from __future__ import annotations

import datetime as dt
import fnmatch
import re
import subprocess
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_METRICS_DIR = Path(".agent-metrics")
DEFAULT_PROTOCOL_VERSION = "v1-hybrid"
_IGNORED_DRIFT_PREFIXES = ("docs/features/",)
_IGNORED_DRIFT_FILES = frozenset(
    {
        "README.md",
        "GLOSSARY.md",
        "docs/DEV_LOG.md",
        "docs/PLAN.md",
        "docs/SPEC.md",
        "docs/RAG_CONFIG_SPEC.md",
        "docs/DEPLOYMENT.md",
        "docs/ENGINEERING_CHALLENGES.md",
        "docs/OUT_OF_SCOPE.md",
    }
)
_BACKTICK_PATH_RE = re.compile(
    r"`((?:src|tests|scripts|frontend|alembic|\.agents|docs)/[A-Za-z0-9_./\-*]+"
    r"|\.gitignore|pyproject\.toml|AGENTS\.md|README\.md|Dockerfile|uv\.lock)`"
)
_FEATURE_COMMIT_RE = re.compile(r"^(?:feat(?:\([^)]*\))?:|Merge pull request #\d+.*feat/)", re.I)
_REVIEW_COMMIT_RE = re.compile(r"^review\(round-\d+\):", re.I)
_FIX_COMMIT_RE = re.compile(r"^fix(?:\([^)]*\))?(?::|\s)", re.I)
_SECRET_RULES = frozenset({"secret_file_edit", "secret_file_read"})
_GATE_TOOLS = ("ruff", "mypy", "pytest", "npm_boundaries", "npm_build", "npm_test")
_BROAD_ROOT_PREFIXES = frozenset(
    {
        "src",
        "src/chunk_me",
        "tests",
        "scripts",
        "frontend",
        "frontend/src",
        "alembic",
        "docs",
        ".agents",
    }
)


class HookEvent(BaseModel):
    """Single passive hook telemetry event from .agent-metrics/events.jsonl."""

    model_config = ConfigDict(extra="ignore")

    ts: str
    branch: str = "unknown"
    protocol_version: str = DEFAULT_PROTOCOL_VERSION
    event_type: Literal["hook_deny", "gate_run", "stop_lint_fail"]
    hook: str
    rule_id: str | None = None
    tool: str | None = None
    passed: bool | None = None
    exit_code: int | None = None
    target: str | None = None


class ReviewerStats(BaseModel):
    """Per-reviewer finding counts for a single review cycle."""

    model_config = ConfigDict(extra="ignore")

    raised: int = Field(default=0, ge=0)
    confirmed: int = Field(default=0, ge=0)
    dismissed: int = Field(default=0, ge=0)


class RootCauseAudits(BaseModel):
    """Root-cause audit attribution counts for repeated task/review failures."""

    model_config = ConfigDict(extra="ignore")

    worker_fault: int = Field(default=0, ge=0)
    spec_fault: int = Field(default=0, ge=0)


class RunRecord(BaseModel):
    """Structured review or ship record stored in .agent-metrics/runs.jsonl."""

    model_config = ConfigDict(extra="ignore")

    ts: str
    record_type: Literal["review", "ship"]
    feature_id: str
    branch: str
    protocol_version: str = DEFAULT_PROTOCOL_VERSION
    verdict: Literal["CLEAN_PASS", "ESCALATED"] = "CLEAN_PASS"
    rounds_to_pass: int = Field(default=1, ge=0)
    reviewers: dict[str, ReviewerStats] = Field(default_factory=dict)
    confirmed_by_category: dict[str, int] = Field(default_factory=dict)
    confirmed_by_severity: dict[str, int] = Field(default_factory=dict)
    worker_replacements: int = Field(default=0, ge=0)
    tampering_events: int = Field(default=0, ge=0)
    root_cause_audits: RootCauseAudits = Field(default_factory=RootCauseAudits)
    scope_drift_files: list[str] = Field(default_factory=list)
    planned_files_count: int = Field(default=0, ge=0)
    touched_files_count: int = Field(default=0, ge=0)


class BaselineReport(BaseModel):
    """Retrospective v0-baseline metrics mined from git history."""

    model_config = ConfigDict(extra="ignore")

    generated_at: str
    protocol_version: str = "v0-baseline"
    commits_scanned: int = 0
    feature_commits: int = 0
    review_rework_commits: int = 0
    fix_commits: int = 0
    features_with_escaped_defects: int = 0
    escaped_defect_rate_pct: float = 0.0
    window_commits: int = 15
    escaped_defect_examples: list[str] = Field(default_factory=list)


class GateStats(BaseModel):
    """Per-tool gate pass statistics across recorded gate_run events."""

    total: int = 0
    passed: int = 0
    first_pass_sessions: int = 0
    total_sessions: int = 0
    pass_rate_pct: float = 0.0
    first_pass_rate_pct: float = 0.0


class ReviewerPrecision(BaseModel):
    """Aggregated reviewer precision stats."""

    raised: int = 0
    confirmed: int = 0
    dismissed: int = 0
    precision_pct: float = 0.0


class MetricsSummary(BaseModel):
    """8-KPI scorecard aggregated for a protocol version."""

    protocol_version: str
    events_count: int = 0
    reviews_count: int = 0
    ships_count: int = 0
    escaped_defect_rate_pct: float | None = None
    hook_denies_by_rule: dict[str, int] = Field(default_factory=dict)
    stop_lint_fails: int = 0
    gate_chain_failures: int = 0
    gate_stats: dict[str, GateStats] = Field(default_factory=dict)
    reviewer_precision: dict[str, ReviewerPrecision] = Field(default_factory=dict)
    top_confirmed_categories: dict[str, int] = Field(default_factory=dict)
    category_run_counts: dict[str, int] = Field(default_factory=dict)
    mean_rounds_to_pass: float = 0.0
    escalation_rate_pct: float = 0.0
    worker_replacements: int = 0
    tampering_events: int = 0
    worker_faults: int = 0
    spec_faults: int = 0
    spec_fault_pct: float = 0.0
    drift_features_count: int = 0
    scope_drift_files_total: int = 0
    touched_files_total: int = 0
    scope_drift_pct: float = 0.0


class GovernanceGap(BaseModel):
    """Actionable governance gap triggered by SPC threshold evaluation."""

    priority: Literal["P0", "P1", "P2"]
    metric: str
    observed: str
    recommendation: str


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601 Z."""
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_jsonl[ModelT: BaseModel](path: Path, model_cls: type[ModelT]) -> tuple[list[ModelT], int]:
    if not path.is_file():
        return ([], 0)
    records: list[ModelT] = []
    skipped = 0
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            records.append(model_cls.model_validate_json(line))
        except ValueError:
            skipped += 1
    return (records, skipped)


def load_events(path: Path) -> tuple[list[HookEvent], int]:
    """Load HookEvent records from JSONL, returning (events, skipped_corrupt_lines)."""
    return _load_jsonl(path, HookEvent)


def load_runs(path: Path) -> tuple[list[RunRecord], int]:
    """Load RunRecord entries from JSONL, returning (runs, skipped_corrupt_lines)."""
    return _load_jsonl(path, RunRecord)


def append_run(path: Path, record: RunRecord) -> None:
    """Append a validated RunRecord to runs.jsonl."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")


def extract_planned_files(plan_md_text: str) -> set[str]:
    """Extract repo-relative file paths and scoped globs/dirs from backticks in plan.md."""
    planned: set[str] = set()
    for match in _BACKTICK_PATH_RE.finditer(plan_md_text):
        candidate = match.group(1).strip()
        if "..." in candidate:
            continue
        if candidate.endswith("/"):
            dir_prefix = candidate.rstrip("/")
            if not dir_prefix or dir_prefix in _BROAD_ROOT_PREFIXES:
                continue
            planned.add(candidate)
            continue
        if "*" in candidate:
            glob_prefix = candidate.split("*", maxsplit=1)[0].rstrip("/")
            if not glob_prefix or glob_prefix in _BROAD_ROOT_PREFIXES:
                continue
            planned.add(candidate)
            continue
        planned.add(candidate)
    return planned


def compute_scope_drift(planned_files: set[str], touched_files: Sequence[str]) -> list[str]:
    """Return sorted touched files absent from planned_files (ignoring docs bookkeeping)."""
    dir_prefixes = tuple(p for p in planned_files if p.endswith("/"))
    glob_patterns = tuple(p for p in planned_files if "*" in p)
    drift: set[str] = set()
    for raw_path in touched_files:
        path = raw_path.strip().removeprefix("./")
        if not path:
            continue
        if path in _IGNORED_DRIFT_FILES or path.startswith(_IGNORED_DRIFT_PREFIXES):
            continue
        if path in planned_files:
            continue
        if dir_prefixes and any(path.startswith(prefix) for prefix in dir_prefixes):
            continue
        if glob_patterns and any(fnmatch.fnmatch(path, pattern) for pattern in glob_patterns):
            continue
        drift.add(path)
    return sorted(drift)


def git_touched_files(repo_root: Path, base_ref: str = "main") -> list[str]:
    """List files changed between base_ref and HEAD plus uncommitted working-tree changes."""
    files: set[str] = set()
    try:
        diff_proc = subprocess.run(
            ["git", "diff", "--name-only", f"{base_ref}...HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if diff_proc.returncode == 0:
            files.update(line.strip() for line in diff_proc.stdout.splitlines() if line.strip())

        status_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if status_proc.returncode == 0:
            for line in status_proc.stdout.splitlines():
                if len(line) < 4:
                    continue
                path_part = line[3:].strip()
                if " -> " in path_part:
                    path_part = path_part.split(" -> ", maxsplit=1)[1].strip()
                if path_part:
                    files.add(path_part.strip('"'))
    except (OSError, subprocess.SubprocessError):
        return sorted(files)
    return sorted(files)


def current_branch(repo_root: Path) -> str:
    """Return current git branch name, falling back to 'unknown'."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def _parse_git_log_commits(output: str) -> list[tuple[str, str, set[str]]]:
    """Parse --pretty=format:COMMIT:%H|%s --name-only output into chronological commits."""
    commits: list[tuple[str, str, set[str]]] = []
    current_sha = ""
    current_subject = ""
    current_files: set[str] = set()

    for line in output.splitlines():
        if line.startswith("COMMIT:"):
            if current_sha:
                commits.append((current_sha, current_subject, current_files))
            sha, _, subject = line[len("COMMIT:") :].partition("|")
            current_sha = sha
            current_subject = subject
            current_files = set()
        elif line.strip():
            current_files.add(line.strip())
    if current_sha:
        commits.append((current_sha, current_subject, current_files))

    commits.reverse()
    return commits


def _match_escaped_defects(
    commits: Sequence[tuple[str, str, set[str]]],
    feature_indices: Sequence[int],
    window_commits: int,
) -> tuple[int, list[str]]:
    escaped_features = 0
    examples: list[str] = []
    for feat_idx in feature_indices:
        feat_sha, feat_subject, feat_files = commits[feat_idx]
        code_files = {
            path
            for path in feat_files
            if not path.startswith("docs/") and path not in _IGNORED_DRIFT_FILES
        }
        if not code_files:
            continue
        end_idx = min(len(commits), feat_idx + 1 + window_commits)
        for follow_sha, follow_subject, follow_files in commits[feat_idx + 1 : end_idx]:
            if _FIX_COMMIT_RE.search(follow_subject) and (code_files & follow_files):
                escaped_features += 1
                if len(examples) < 5:
                    examples.append(
                        f"{feat_sha[:7]} {feat_subject} -> {follow_sha[:7]} {follow_subject}"
                    )
                break
    return (escaped_features, examples)


def mine_git_baseline(
    repo_root: Path,
    *,
    limit: int = 30,
    window_commits: int = 15,
) -> BaselineReport:
    """Mine git log (-m --first-parent) to estimate rework and escaped defect rates."""
    empty = BaselineReport(generated_at=utc_now_iso(), window_commits=window_commits)
    try:
        proc = subprocess.run(
            [
                "git",
                "log",
                f"-n{max(limit * 4, 40)}",
                "-m",
                "--first-parent",
                "--date=iso-strict",
                "--pretty=format:COMMIT:%H|%s",
                "--name-only",
            ],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return empty

    if proc.returncode != 0 or not proc.stdout.strip():
        return empty

    commits = _parse_git_log_commits(proc.stdout)
    feature_indices = [
        idx for idx, (_, subject, _) in enumerate(commits) if _FEATURE_COMMIT_RE.search(subject)
    ]
    if limit > 0 and len(feature_indices) > limit:
        feature_indices = feature_indices[-limit:]

    review_rework = sum(1 for _, subject, _ in commits if _REVIEW_COMMIT_RE.search(subject))
    fix_total = sum(1 for _, subject, _ in commits if _FIX_COMMIT_RE.search(subject))
    escaped_features, examples = _match_escaped_defects(commits, feature_indices, window_commits)

    feature_count = len(feature_indices)
    escaped_pct = round((escaped_features / feature_count) * 100.0, 1) if feature_count else 0.0
    return BaselineReport(
        generated_at=utc_now_iso(),
        commits_scanned=len(commits),
        feature_commits=feature_count,
        review_rework_commits=review_rework,
        fix_commits=fix_total,
        features_with_escaped_defects=escaped_features,
        escaped_defect_rate_pct=escaped_pct,
        window_commits=window_commits,
        escaped_defect_examples=examples,
    )


def _aggregate_events(
    events: Sequence[HookEvent],
) -> tuple[dict[str, int], int, int, dict[str, GateStats]]:
    hook_denies: Counter[str] = Counter()
    stop_lint_fails = 0
    gate_chain_failures = 0
    gate_totals: Counter[str] = Counter()
    gate_passed: Counter[str] = Counter()
    seen_gate_sessions: dict[tuple[str, str], bool] = {}

    for event in events:
        if event.event_type == "hook_deny":
            hook_denies[event.rule_id or "unknown"] += 1
        elif event.event_type == "stop_lint_fail":
            stop_lint_fails += 1
        elif event.event_type == "gate_run" and event.tool:
            if event.tool == "gate_chain":
                if not event.passed:
                    gate_chain_failures += 1
                    if event.target:
                        for raw_tool in event.target.split(","):
                            chained_tool = raw_tool.strip()
                            if chained_tool:
                                seen_gate_sessions.setdefault((event.branch, chained_tool), False)
                continue
            gate_totals[event.tool] += 1
            is_pass = bool(event.passed)
            if is_pass:
                gate_passed[event.tool] += 1
            session_key = (event.branch, event.tool)
            if session_key not in seen_gate_sessions:
                seen_gate_sessions[session_key] = is_pass

    gate_stats: dict[str, GateStats] = {}
    all_tools = list(dict.fromkeys([*_GATE_TOOLS, *sorted(gate_totals.keys())]))
    for tool in all_tools:
        total = gate_totals[tool]
        if total == 0:
            continue
        passed = gate_passed[tool]
        sessions = [ok for (_, t), ok in seen_gate_sessions.items() if t == tool]
        first_pass_ok = sum(1 for ok in sessions if ok)
        total_sessions = len(sessions)
        gate_stats[tool] = GateStats(
            total=total,
            passed=passed,
            first_pass_sessions=first_pass_ok,
            total_sessions=total_sessions,
            pass_rate_pct=round((passed / total) * 100.0, 1),
            first_pass_rate_pct=(
                round((first_pass_ok / total_sessions) * 100.0, 1) if total_sessions else 0.0
            ),
        )

    denies_sorted = dict(sorted(hook_denies.items(), key=lambda kv: (-kv[1], kv[0])))
    return (denies_sorted, stop_lint_fails, gate_chain_failures, gate_stats)


def _deduplicate_drift_runs(runs: Sequence[RunRecord]) -> list[RunRecord]:
    """Select one drift record per feature_id, preferring latest ship over latest review."""
    by_feature: dict[str, RunRecord] = {}
    for run in runs:
        existing = by_feature.get(run.feature_id)
        if existing is None or run.record_type == "ship" or existing.record_type != "ship":
            by_feature[run.feature_id] = run
    return list(by_feature.values())


def compute_summary(
    events: Sequence[HookEvent],
    runs: Sequence[RunRecord],
    *,
    protocol_version: str | None = None,
    baseline: BaselineReport | None = None,
) -> MetricsSummary:
    """Compute the 8-KPI scorecard over filtered hook events and run records."""
    version_label = protocol_version or "all"
    filtered_events = (
        [e for e in events if e.protocol_version == protocol_version]
        if protocol_version is not None
        else list(events)
    )
    filtered_runs = (
        [r for r in runs if r.protocol_version == protocol_version]
        if protocol_version is not None
        else list(runs)
    )

    hook_denies, stop_lint_fails, gate_chain_failures, gate_stats = _aggregate_events(
        filtered_events
    )
    review_runs = [r for r in filtered_runs if r.record_type == "review"]
    ship_runs = [r for r in filtered_runs if r.record_type == "ship"]

    reviewer_agg: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    cat_totals: Counter[str] = Counter()
    cat_runs: Counter[str] = Counter()
    worker_replacements = 0
    tampering_events = 0
    worker_faults = 0
    spec_faults = 0
    rounds_list: list[int] = []
    escalated = 0

    for run in review_runs:
        rounds_list.append(run.rounds_to_pass)
        if run.verdict == "ESCALATED":
            escalated += 1
        for name, stats in run.reviewers.items():
            reviewer_agg[name][0] += stats.raised
            reviewer_agg[name][1] += stats.confirmed
            reviewer_agg[name][2] += stats.dismissed
        for cat, count in run.confirmed_by_category.items():
            if count > 0:
                cat_totals[cat] += count
                cat_runs[cat] += 1
        worker_replacements += run.worker_replacements
        tampering_events += run.tampering_events
        worker_faults += run.root_cause_audits.worker_fault
        spec_faults += run.root_cause_audits.spec_fault

    reviewer_precision = {
        name: ReviewerPrecision(
            raised=raised,
            confirmed=confirmed,
            dismissed=dismissed,
            precision_pct=round((confirmed / raised) * 100.0, 1) if raised else 0.0,
        )
        for name, (raised, confirmed, dismissed) in sorted(reviewer_agg.items())
    }

    drift_runs = _deduplicate_drift_runs(filtered_runs)
    drift_files_total = sum(len(r.scope_drift_files) for r in drift_runs)
    touched_total = sum(r.touched_files_count for r in drift_runs)
    scope_drift_pct = (
        round((drift_files_total / touched_total) * 100.0, 1) if touched_total else 0.0
    )

    total_audits = worker_faults + spec_faults
    return MetricsSummary(
        protocol_version=version_label,
        events_count=len(filtered_events),
        reviews_count=len(review_runs),
        ships_count=len(ship_runs),
        escaped_defect_rate_pct=baseline.escaped_defect_rate_pct if baseline is not None else None,
        hook_denies_by_rule=hook_denies,
        stop_lint_fails=stop_lint_fails,
        gate_chain_failures=gate_chain_failures,
        gate_stats=gate_stats,
        reviewer_precision=reviewer_precision,
        top_confirmed_categories=dict(cat_totals.most_common()),
        category_run_counts=dict(cat_runs.most_common()),
        mean_rounds_to_pass=round(sum(rounds_list) / len(rounds_list), 2) if rounds_list else 0.0,
        escalation_rate_pct=round((escalated / len(review_runs)) * 100.0, 1)
        if review_runs
        else 0.0,
        worker_replacements=worker_replacements,
        tampering_events=tampering_events,
        worker_faults=worker_faults,
        spec_faults=spec_faults,
        spec_fault_pct=round((spec_faults / total_audits) * 100.0, 1) if total_audits else 0.0,
        drift_features_count=len(drift_runs),
        scope_drift_files_total=drift_files_total,
        touched_files_total=touched_total,
        scope_drift_pct=scope_drift_pct,
    )


def _detect_p0_gaps(summary: MetricsSummary) -> list[GovernanceGap]:
    gaps: list[GovernanceGap] = []
    if summary.tampering_events >= 1:
        gaps.append(
            GovernanceGap(
                priority="P0",
                metric="tampering_events",
                observed=f"{summary.tampering_events} tampering event(s)",
                recommendation=(
                    "Inspect the offending diff immediately, promote the bypass pattern into "
                    ".agents/hooks/pre_edit_guard.py, and confirm Overseer authored the handoff."
                ),
            )
        )
    secret_attempts = sum(
        count for rule_id, count in summary.hook_denies_by_rule.items() if rule_id in _SECRET_RULES
    )
    if secret_attempts >= 1:
        gaps.append(
            GovernanceGap(
                priority="P0",
                metric="secret_access_attempts",
                observed=f"{secret_attempts} blocked .env access attempt(s)",
                recommendation=(
                    "Audit which task prompt led an agent toward .env/.env.prod and reinforce "
                    "using .env.example in task instructions."
                ),
            )
        )
    if summary.escaped_defect_rate_pct is not None and summary.escaped_defect_rate_pct > 0.0:
        gaps.append(
            GovernanceGap(
                priority="P0",
                metric="escaped_defect_rate_pct",
                observed=f"{summary.escaped_defect_rate_pct:.1f}% of features had follow-up fix:",
                recommendation=(
                    "Inspect follow-up fix diffs and convert each blind spot into a regression "
                    "test plus a deterministic hook or reviewer rubric check."
                ),
            )
        )
    return gaps


def _detect_p1_gaps(summary: MetricsSummary) -> list[GovernanceGap]:
    gaps: list[GovernanceGap] = []
    for reviewer, stats in summary.reviewer_precision.items():
        if stats.raised >= 5 and stats.precision_pct < 55.0:
            gaps.append(
                GovernanceGap(
                    priority="P1",
                    metric=f"reviewer_precision:{reviewer}",
                    observed=(
                        f"{stats.precision_pct:.1f}% ({stats.confirmed}/{stats.raised} confirmed)"
                    ),
                    recommendation=(
                        f"Tighten the rubric for '{reviewer}' and reinforce the Anti-Bureaucracy "
                        "Clause to eliminate low-signal findings."
                    ),
                )
            )
    for category, run_count in summary.category_run_counts.items():
        if run_count >= 3:
            gaps.append(
                GovernanceGap(
                    priority="P1",
                    metric=f"recurring_category:{category}",
                    observed=f"Confirmed in {run_count} separate review runs",
                    recommendation=(
                        f"Promote '{category}' left: add a deterministic PreToolUse hook or an "
                        "explicit start-issue checklist gate."
                    ),
                )
            )
    total_audits = summary.worker_faults + summary.spec_faults
    if total_audits >= 2 and summary.spec_fault_pct > 20.0:
        gaps.append(
            GovernanceGap(
                priority="P1",
                metric="spec_fault_pct",
                observed=(
                    f"{summary.spec_fault_pct:.1f}% ({summary.spec_faults}/{total_audits} audits)"
                ),
                recommendation=(
                    "Tighten docs/features/*/plan.md contracts: lock exact signatures, edge cases, "
                    "and disjoint target_files before dispatching workers."
                ),
            )
        )
    for tool, gstats in summary.gate_stats.items():
        if gstats.total >= 3 and gstats.first_pass_rate_pct < 75.0:
            gaps.append(
                GovernanceGap(
                    priority="P1",
                    metric=f"gate_first_pass:{tool}",
                    observed=(
                        f"{gstats.first_pass_rate_pct:.1f}% "
                        f"({gstats.first_pass_sessions}/{gstats.total_sessions} sessions)"
                    ),
                    recommendation=(
                        f"Require targeted '{tool}' checks inside worker verification commands "
                        "before handoff to review."
                    ),
                )
            )
    return gaps


def _detect_p2_gaps(summary: MetricsSummary) -> list[GovernanceGap]:
    gaps: list[GovernanceGap] = []
    if summary.reviews_count >= 3 and summary.mean_rounds_to_pass > 1.5:
        gaps.append(
            GovernanceGap(
                priority="P2",
                metric="mean_rounds_to_pass",
                observed=f"{summary.mean_rounds_to_pass:.2f} rounds ({summary.reviews_count} runs)",
                recommendation=(
                    "Split tasks smaller and run the Contract & Schema Worker first so parallel "
                    "implementation slices hit CLEAN_PASS in <= 1.5 rounds."
                ),
            )
        )
    if summary.drift_features_count >= 3 and summary.scope_drift_pct > 15.0:
        gaps.append(
            GovernanceGap(
                priority="P2",
                metric="scope_drift_pct",
                observed=(
                    f"{summary.scope_drift_pct:.1f}% "
                    f"({summary.scope_drift_files_total}/{summary.touched_files_total} files)"
                ),
                recommendation=(
                    "Enforce target_files diff checks in review and refine plan.md file lists "
                    "before starting implementation."
                ),
            )
        )
    for rule_id, count in summary.hook_denies_by_rule.items():
        if rule_id in _SECRET_RULES:
            continue
        if count >= 3:
            gaps.append(
                GovernanceGap(
                    priority="P2",
                    metric=f"hook_deny:{rule_id}",
                    observed=f"Blocked {count} time(s)",
                    recommendation=(
                        f"Surface '{rule_id}' more clearly in .agents/rules/ or AGENTS.md with a "
                        "1-line example so agents stop hitting it repeatedly."
                    ),
                )
            )
    return gaps


def detect_gaps(summary: MetricsSummary) -> list[GovernanceGap]:
    """Evaluate deterministic SPC thresholds and return prioritized governance gaps."""
    gaps = [*_detect_p0_gaps(summary), *_detect_p1_gaps(summary), *_detect_p2_gaps(summary)]
    priority_order = {"P0": 0, "P1": 1, "P2": 2}
    gaps.sort(key=lambda g: (priority_order[g.priority], g.metric))
    return gaps
