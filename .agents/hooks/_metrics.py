"""Stdlib-only, fail-open JSONL telemetry emitter for Antigravity hooks."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "v1-hybrid"
_DISABLED_ENV = "CHUNKME_AGENT_METRICS_DISABLED"
_METRICS_DIR_ENV = "CHUNKME_AGENT_METRICS_DIR"
_MAX_TARGET_LEN = 240

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]+"), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"), "sk-[REDACTED]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{12,}"), "AIza[REDACTED]"),
    (re.compile(r"\bghp_[0-9A-Za-z]{12,}"), "ghp_[REDACTED]"),
    (
        re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*://[^:/\s@]*:)([^@\s'\"`]+)(@)"),
        r"\1[REDACTED]\3",
    ),
    (
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:API_KEY|KEY|TOKEN|PASSCODE|SECRET|PASSWORD)[A-Z0-9_]*)"
            r"\s*=\s*([^\s'\"`]+|'[^']*'|\"[^\"]*\")"
        ),
        r"\1=[REDACTED]",
    ),
)


def _is_disabled() -> bool:
    return os.environ.get(_DISABLED_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _metrics_dir(repo_root: Path) -> Path:
    override = os.environ.get(_METRICS_DIR_ENV, "").strip()
    if override:
        return Path(override)
    return repo_root / ".agent-metrics"


def _redact(value: str) -> str:
    redacted = value
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    if len(redacted) > _MAX_TARGET_LEN:
        return redacted[:_MAX_TARGET_LEN] + "..."
    return redacted


def _current_branch(repo_root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0:
            branch = proc.stdout.strip()
            if branch:
                return branch
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def emit_event(
    *,
    repo_root: Path,
    event_type: str,
    hook: str,
    rule_id: str | None = None,
    tool: str | None = None,
    passed: bool | None = None,
    exit_code: int | None = None,
    target: str | None = None,
    protocol_version: str = PROTOCOL_VERSION,
) -> None:
    """Append a single redacted telemetry event to .agent-metrics/events.jsonl (fail-open)."""
    if _is_disabled():
        return

    try:
        record: dict[str, Any] = {
            "ts": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "branch": _current_branch(repo_root),
            "protocol_version": protocol_version,
            "event_type": event_type,
            "hook": hook,
        }
        if rule_id is not None:
            record["rule_id"] = rule_id
        if tool is not None:
            record["tool"] = tool
        if passed is not None:
            record["passed"] = passed
        if exit_code is not None:
            record["exit_code"] = exit_code
        if target is not None:
            record["target"] = _redact(target)

        out_dir = _metrics_dir(repo_root)
        out_dir.mkdir(parents=True, exist_ok=True)
        events_path = out_dir / "events.jsonl"
        line = json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n"
        with events_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return
