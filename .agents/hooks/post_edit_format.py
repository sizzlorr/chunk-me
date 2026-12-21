"""PostToolUse hook auto-formatting edited Python files with ruff format."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _find_ruff(repo_root: Path) -> str | None:
    venv_ruff = repo_root / ".venv" / "bin" / "ruff"
    if venv_ruff.is_file() and os.access(venv_ruff, os.X_OK):
        return str(venv_ruff)
    return shutil.which("ruff")


def _extract_target_path(payload: dict[str, Any]) -> str:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return ""
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return ""
    for key in ("Path", "TargetFile"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _run_format(payload: dict[str, Any]) -> None:
    if payload.get("error"):
        return

    raw_path = _extract_target_path(payload)
    if not raw_path:
        return

    repo_root = Path(__file__).resolve().parents[2]
    target = Path(raw_path)
    if not target.is_absolute():
        target = repo_root / target
    resolved = target.resolve()

    if not resolved.is_relative_to(repo_root):
        return
    if resolved.suffix != ".py" or not resolved.is_file():
        return

    ruff_bin = _find_ruff(repo_root)
    if ruff_bin is None:
        return

    try:
        subprocess.run(
            [ruff_bin, "format", "--quiet", str(resolved)],
            cwd=repo_root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return


def main() -> None:
    """Entry point reading PostToolUse JSON from stdin and always returning {}."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if isinstance(payload, dict):
            _run_format(payload)
    except (json.JSONDecodeError, OSError):
        pass
    print("{}")


if __name__ == "__main__":
    main()
