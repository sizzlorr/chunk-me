"""Unit tests for scripts/agent_metrics.py (M22 empirical governance metrics CLI)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "agent_metrics.py"


_CACHED_AM: Any = None


def _load_module() -> Any:
    global _CACHED_AM
    if _CACHED_AM is not None:
        return _CACHED_AM
    scripts_dir = str(SCRIPT_PATH.parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location("agent_metrics", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_metrics"] = module
    spec.loader.exec_module(module)
    _CACHED_AM = module
    return module


def test_load_events_and_runs_handles_missing_and_corrupt(tmp_path: Path) -> None:
    am = _load_module()
    assert am.load_events(tmp_path / "missing.jsonl") == ([], 0)
    assert am.load_runs(tmp_path / "missing.jsonl") == ([], 0)

    events_path = tmp_path / "events.jsonl"
    events_path.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "ts": "2026-12-24T12:00:00Z",
                        "branch": "feat/x",
                        "protocol_version": "v1-hybrid",
                        "event_type": "hook_deny",
                        "hook": "pre_edit_guard",
                        "rule_id": "anti_cheat_skip",
                    }
                ),
                "{corrupt-json",
                "",
            ]
        ),
        encoding="utf-8",
    )
    events, skipped = am.load_events(events_path)
    assert len(events) == 1
    assert skipped == 1
    assert events[0].rule_id == "anti_cheat_skip"

    runs_path = tmp_path / "runs.jsonl"
    runs_path.write_text(
        json.dumps(
            {
                "ts": "2026-12-24T12:05:00Z",
                "record_type": "review",
                "feature_id": "m22",
                "branch": "feat/m22",
            }
        )
        + "\nnot json\n",
        encoding="utf-8",
    )
    runs, skipped_runs = am.load_runs(runs_path)
    assert len(runs) == 1
    assert skipped_runs == 1
    assert runs[0].feature_id == "m22"


def test_extract_planned_files_and_scope_drift() -> None:
    am = _load_module()
    plan_text = """
    - [x] Update `.gitignore` and `pyproject.toml`
    - [x] Add `scripts/agent_metrics.py`
    - [x] Touch `tests/unit/test_*.py` and `tests/integration/`
    - [x] Update `frontend/src/components/ui/*`
    - Ignore broad roots `src/chunk_me/*`, `src/chunk_me/`, `frontend/src/`, `tests/`
    - Ignore placeholder `src/chunk_me/.../foo.py`
    """
    planned = am.extract_planned_files(plan_text)
    assert planned == {
        ".gitignore",
        "pyproject.toml",
        "scripts/agent_metrics.py",
        "tests/unit/test_*.py",
        "tests/integration/",
        "frontend/src/components/ui/*",
    }

    drift = am.compute_scope_drift(
        planned,
        [
            ".gitignore",
            "scripts/agent_metrics.py",
            "tests/unit/test_agent_metrics.py",
            "tests/integration/test_db.py",
            "frontend/src/components/ui/Tooltip.tsx",
            "docs/features/m22/spec.md",
            "docs/DEV_LOG.md",
            "docs/PLAN.md",
            "README.md",
            "docs/SPEC.md",
            "src/chunk_me/main.py",
        ],
    )
    assert drift == ["src/chunk_me/main.py"]


def test_cli_record_review_and_ship(tmp_path: Path) -> None:
    am = _load_module()
    metrics_dir = tmp_path / "metrics"
    assert (
        am.main(
            [
                "record-review",
                "--metrics-dir",
                str(metrics_dir),
                "--feature-id",
                "m22",
                "--branch",
                "feat/m22",
                "--verdict",
                "CLEAN_PASS",
                "--rounds",
                "2",
                "--reviewer",
                "spec-code-reviewer:4:3:1",
                "--category",
                "TEST_GAP:2",
                "--severity",
                "MEDIUM:2",
                "--worker-replacements",
                "1",
                "--worker-faults",
                "1",
                "--planned-files",
                "5",
                "--touched-files",
                "6",
                "--scope-drift-file",
                "README.md",
            ]
        )
        == 0
    )
    assert (
        am.main(
            [
                "record-ship",
                "--metrics-dir",
                str(metrics_dir),
                "--feature-id",
                "m22",
                "--branch",
                "feat/m22",
                "--planned-files",
                "5",
                "--touched-files",
                "5",
            ]
        )
        == 0
    )

    runs, skipped = am.load_runs(metrics_dir / "runs.jsonl")
    assert skipped == 0
    assert len(runs) == 2
    assert runs[0].record_type == "review"
    assert runs[0].reviewers["spec-code-reviewer"].confirmed == 3
    assert runs[0].scope_drift_files == ["README.md"]
    assert runs[1].record_type == "ship"


def test_compute_summary_and_detect_gaps_triggers_all_priorities() -> None:
    am = _load_module()
    events = [
        am.HookEvent(
            ts="2026-12-24T10:00:00Z",
            branch="feat/a",
            protocol_version="v1-hybrid",
            event_type="hook_deny",
            hook="pre_command_guard",
            rule_id="secret_file_read",
        ),
        *[
            am.HookEvent(
                ts=f"2026-12-24T10:0{i}:00Z",
                branch="feat/a",
                protocol_version="v1-hybrid",
                event_type="hook_deny",
                hook="pre_edit_guard",
                rule_id="anti_cheat_noqa",
            )
            for i in range(3)
        ],
        *[
            am.HookEvent(
                ts=f"2026-12-24T10:0{i}:30Z",
                branch="feat/a",
                protocol_version="v1-hybrid",
                event_type="gate_run",
                hook="post_command_metrics",
                tool="gate_chain",
                passed=False,
                exit_code=1,
            )
            for i in range(3)
        ],
        am.HookEvent(
            ts="2026-12-24T10:10:00Z",
            branch="feat/a",
            protocol_version="v1-hybrid",
            event_type="gate_run",
            hook="post_command_metrics",
            tool="mypy",
            passed=False,
            exit_code=1,
        ),
        am.HookEvent(
            ts="2026-12-24T10:11:00Z",
            branch="feat/a",
            protocol_version="v1-hybrid",
            event_type="gate_run",
            hook="post_command_metrics",
            tool="mypy",
            passed=True,
            exit_code=0,
        ),
        am.HookEvent(
            ts="2026-12-24T10:12:00Z",
            branch="feat/b",
            protocol_version="v1-hybrid",
            event_type="gate_run",
            hook="post_command_metrics",
            tool="mypy",
            passed=False,
            exit_code=1,
        ),
        am.HookEvent(
            ts="2026-12-24T10:15:00Z",
            branch="feat/other",
            protocol_version="v0-other",
            event_type="hook_deny",
            hook="pre_edit_guard",
            rule_id="ignored_version",
        ),
    ]
    runs = [
        am.RunRecord(
            ts=f"2026-12-24T11:0{i}:00Z",
            record_type="review",
            feature_id=f"f{i}",
            branch=f"feat/f{i}",
            protocol_version="v1-hybrid",
            verdict="CLEAN_PASS",
            rounds_to_pass=2,
            reviewers={"architecture-critic": am.ReviewerStats(raised=2, confirmed=1, dismissed=1)},
            confirmed_by_category={"SCHEMA_PARITY": 1},
            tampering_events=1 if i == 0 else 0,
            root_cause_audits=am.RootCauseAudits(
                worker_fault=1 if i == 0 else 0,
                spec_fault=1 if i in {1, 2} else 0,
            ),
            scope_drift_files=["extra.py"],
            planned_files_count=3,
            touched_files_count=4,
        )
        for i in range(3)
    ]
    baseline = am.BaselineReport(
        generated_at="2026-12-24T09:00:00Z",
        commits_scanned=20,
        feature_commits=4,
        features_with_escaped_defects=1,
        escaped_defect_rate_pct=25.0,
    )

    summary = am.compute_summary(events, runs, protocol_version="v1-hybrid", baseline=baseline)
    assert summary.events_count == 10
    assert summary.gate_chain_failures == 3
    assert "gate_chain" not in summary.gate_stats
    assert "ignored_version" not in summary.hook_denies_by_rule
    assert summary.gate_stats["mypy"].first_pass_rate_pct == 0.0
    assert summary.reviewer_precision["architecture-critic"].precision_pct == 50.0
    assert summary.mean_rounds_to_pass == 2.0
    assert summary.spec_fault_pct == 66.7
    assert summary.drift_features_count == 3
    assert summary.scope_drift_pct == 25.0

    gaps = am.detect_gaps(summary)
    gap_map = {g.metric: g.priority for g in gaps}
    assert "gate_first_pass:gate_chain" not in gap_map
    assert gap_map["tampering_events"] == "P0"
    assert gap_map["secret_access_attempts"] == "P0"
    assert gap_map["escaped_defect_rate_pct"] == "P0"
    assert gap_map["reviewer_precision:architecture-critic"] == "P1"
    assert gap_map["recurring_category:SCHEMA_PARITY"] == "P1"
    assert gap_map["spec_fault_pct"] == "P1"
    assert gap_map["gate_first_pass:mypy"] == "P1"
    assert gap_map["mean_rounds_to_pass"] == "P2"
    assert gap_map["scope_drift_pct"] == "P2"
    assert gap_map["hook_deny:anti_cheat_noqa"] == "P2"


def test_drift_deduplicates_per_feature_and_respects_protocol_filter() -> None:
    am = _load_module()
    runs = [
        # Feature f1 has review + ship (ship wins: 0 drift / 4 touched)
        am.RunRecord(
            ts="2026-12-24T10:00:00Z",
            record_type="review",
            feature_id="f1",
            branch="feat/f1",
            protocol_version="v1-hybrid",
            scope_drift_files=["old.py"],
            touched_files_count=4,
        ),
        am.RunRecord(
            ts="2026-12-24T10:05:00Z",
            record_type="ship",
            feature_id="f1",
            branch="feat/f1",
            protocol_version="v1-hybrid",
            scope_drift_files=[],
            touched_files_count=4,
        ),
        # Feature f2 is reviewed only (NOT dropped despite f1 having a ship row!)
        am.RunRecord(
            ts="2026-12-24T10:10:00Z",
            record_type="review",
            feature_id="f2",
            branch="feat/f2",
            protocol_version="v1-hybrid",
            scope_drift_files=["unplanned.py"],
            touched_files_count=2,
        ),
        # Different protocol version should NOT count toward drift_features_count
        am.RunRecord(
            ts="2026-12-24T10:15:00Z",
            record_type="ship",
            feature_id="f3",
            branch="feat/f3",
            protocol_version="v0-other",
            scope_drift_files=["other.py"],
            touched_files_count=2,
        ),
    ]
    summary = am.compute_summary([], runs, protocol_version="v1-hybrid")
    assert summary.drift_features_count == 2
    assert summary.scope_drift_files_total == 1
    assert summary.touched_files_total == 6
    assert summary.scope_drift_pct == 16.7
    # Only 2 unique features in v1-hybrid -> scope_drift_pct gap (< 3 features) must NOT fire!
    assert all(g.metric != "scope_drift_pct" for g in am.detect_gaps(summary))
    assert am.detect_gaps(am.compute_summary([], [])) == []
    assert (
        am.main(
            [
                "record-ship",
                "--metrics-dir",
                str(Path("/tmp/unused-missing-plan-metrics")),
                "--feature-id",
                "m22",
                "--branch",
                "feat/m22",
                "--auto-scope-drift-from-plan",
                "/tmp/does-not-exist-plan-xyz.md",
            ]
        )
        == 2
    )


def test_mine_git_baseline_detects_escaped_defect_on_pr_merge(tmp_path: Path) -> None:
    am = _load_module()

    def _git(*args: str) -> None:
        proc = subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.returncode == 0

    _git("init", "-b", "main")
    _git("config", "user.email", "test@example.com")
    _git("config", "user.name", "Test User")

    base_file = tmp_path / "README.md"
    base_file.write_text("# Demo\n", encoding="utf-8")
    _git("add", "-A")
    _git("commit", "-m", "chore: init")

    _git("checkout", "-b", "feat/m1")
    target = tmp_path / "src" / "app.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")
    _git("add", "-A")
    _git("commit", "-m", "add app module")

    _git("checkout", "main")
    _git("merge", "--no-ff", "feat/m1", "-m", "Merge pull request #1 from repo/feat/m1")

    target.write_text("x = 2\n", encoding="utf-8")
    _git("add", "-A")
    _git("commit", "-m", "review(round-1): tighten validation")

    target.write_text("x = 3\n", encoding="utf-8")
    _git("add", "-A")
    _git("commit", "-m", "fix(m1): handle edge case")

    report = am.mine_git_baseline(tmp_path, limit=10, window_commits=5)
    assert report.feature_commits == 1
    assert report.review_rework_commits == 1
    assert report.fix_commits == 1
    assert report.features_with_escaped_defects == 1
    assert report.escaped_defect_rate_pct == 100.0
    assert len(report.escaped_defect_examples) == 1


def test_gate_chain_failure_marks_chained_tools_first_pass_false() -> None:
    am = _load_module()
    events = [
        am.HookEvent(
            ts="2026-12-24T10:00:00Z",
            branch="feat/chain",
            protocol_version="v1-hybrid",
            event_type="gate_run",
            hook="post_command_metrics",
            tool="gate_chain",
            passed=False,
            exit_code=1,
            target="ruff,mypy",
        ),
        am.HookEvent(
            ts="2026-12-24T10:01:00Z",
            branch="feat/chain",
            protocol_version="v1-hybrid",
            event_type="gate_run",
            hook="post_command_metrics",
            tool="ruff",
            passed=True,
            exit_code=0,
        ),
        am.HookEvent(
            ts="2026-12-24T10:01:00Z",
            branch="feat/chain",
            protocol_version="v1-hybrid",
            event_type="gate_run",
            hook="post_command_metrics",
            tool="mypy",
            passed=True,
            exit_code=0,
        ),
    ]
    summary = am.compute_summary(events, [])
    assert summary.gate_chain_failures == 1
    assert summary.gate_stats["ruff"].first_pass_rate_pct == 0.0
    assert summary.gate_stats["mypy"].first_pass_rate_pct == 0.0
    assert summary.gate_stats["ruff"].pass_rate_pct == 100.0
    assert summary.gate_stats["mypy"].pass_rate_pct == 100.0


def test_mine_git_baseline_detects_non_colon_fix_commit(tmp_path: Path) -> None:
    am = _load_module()

    def _git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, text=True, check=True)

    _git("init", "-b", "main")
    _git("config", "user.email", "test@example.com")
    _git("config", "user.name", "Test User")

    target = tmp_path / "src" / "lifespan.py"
    target.parent.mkdir(parents=True)
    target.write_text("interval = 900\n", encoding="utf-8")
    _git("add", "-A")
    _git("commit", "-m", "feat(m24): optimize db lifecycle")

    target.write_text("interval = 21600\n", encoding="utf-8")
    _git("add", "-A")
    _git("commit", "-m", "fix Neon usage")

    report = am.mine_git_baseline(tmp_path, limit=10, window_commits=5)
    assert report.feature_commits == 1
    assert report.fix_commits == 1
    assert report.features_with_escaped_defects == 1
    assert report.escaped_defect_rate_pct == 100.0
