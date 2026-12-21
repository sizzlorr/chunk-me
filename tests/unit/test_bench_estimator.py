"""Unit tests for M19 passcode resolution, dry-run estimation, and batch selection."""

from pathlib import Path
from uuid import uuid4

import pytest

from chunk_me.bench.client import (
    BenchAuthError,
    BenchEnvSettings,
    estimate_dry_run,
    resolve_passcode,
)
from chunk_me.bench.estimator import select_batches
from tests.unit.bench_fixtures import sample_experiment


def test_resolve_passcode_and_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in (
        "ADMIN_PASSCODE",
        "DEMO_PASSCODE",
        "ADMIN_ACCESS_PASSCODE",
        "DEMO_ACCESS_PASSCODE",
    ):
        monkeypatch.delenv(var, raising=False)

    env_both = BenchEnvSettings(
        _env_file=None,  # type: ignore[call-arg]
        demo_passcode="demo-secret",  # type: ignore[arg-type]
        admin_access_passcode="admin-secret",  # type: ignore[arg-type]
    )
    assert resolve_passcode(None, env_both) == "admin-secret"
    assert resolve_passcode("cli-secret", env_both) == "cli-secret"

    env_empty = BenchEnvSettings(_env_file=None)  # type: ignore[call-arg]
    with pytest.raises(BenchAuthError):
        resolve_passcode(None, env_empty)

    cfg, qset = sample_experiment(tmp_path, doc_id=uuid4())
    estimate = estimate_dry_run(cfg, qset)
    assert estimate.total_queries == 2
    assert estimate.answerable_queries == 1
    assert estimate.abstention_queries == 1
    assert estimate.required_indexes == ["baseline"]
    assert 0.0 < estimate.estimated_cost_usd_low < estimate.estimated_cost_usd_high


def test_select_batches_filters_and_rejects_unknown_ids(tmp_path: Path) -> None:
    cfg, _ = sample_experiment(tmp_path, doc_id=uuid4())
    selected = select_batches(cfg, ["b1"])
    assert [batch.batch_id for batch in selected] == ["b1"]

    with pytest.raises(KeyError, match="missing-batch"):
        select_batches(cfg, ["missing-batch"])
