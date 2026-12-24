"""Stop hook running ruff check on modified Python files before ending a turn."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    from _metrics import emit_event
except ImportError:

    def emit_event(**kwargs: Any) -> None:
        return


_CHECKED_PREFIXES = ("src/", "tests/", "scripts/", ".agents/hooks/")


def _find_ruff(repo_root: Path) -> str | None:
    venv_ruff = repo_root / ".venv" / "bin" / "ruff"
    if venv_ruff.is_file() and os.access(venv_ruff, os.X_OK):
        return str(venv_ruff)
    return shutil.which("ruff")


def _changed_python_files(repo_root: Path) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    if proc.returncode != 0:
        return []

    files: list[str] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        status = line[:2]
        if status == "D " or status == " D":
            continue
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", maxsplit=1)[1].strip()
        if path_part.startswith('"') and path_part.endswith('"'):
            path_part = path_part[1:-1]
        if not path_part.endswith(".py"):
            continue
        if not path_part.startswith(_CHECKED_PREFIXES):
            continue
        if (repo_root / path_part).is_file():
            files.append(path_part)
    return sorted(set(files))


def _evaluate(payload: dict[str, Any]) -> dict[str, str]:
    if payload.get("terminationReason") != "NO_TOOL_CALL":
        return {"decision": "allow"}
    if bool(payload.get("continuationActive")):
        return {"decision": "allow"}
    raw_exec_num = payload.get("executionNum")
    if isinstance(raw_exec_num, int) and raw_exec_num > 0:
        return {"decision": "allow"}

    repo_root = Path(__file__).resolve().parents[2]
    changed_files = _changed_python_files(repo_root)
    if not changed_files:
        return {"decision": "allow"}

    ruff_bin = _find_ruff(repo_root)
    if ruff_bin is None:
        return {"decision": "allow"}

    try:
        proc = subprocess.run(
            [ruff_bin, "check", *changed_files],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {"decision": "allow"}

    if proc.returncode != 0:
        emit_event(
            repo_root=repo_root,
            event_type="stop_lint_fail",
            hook="stop_ruff_check",
            tool="ruff",
            passed=False,
            exit_code=proc.returncode,
            target=",".join(changed_files[:5]),
        )
        output = (proc.stdout + proc.stderr).strip()
        return {
            "decision": "continue",
            "reason": f"Ruff lint failed on modified Python files:\n{output[:1500]}",
        }
    return {"decision": "allow"}


def main() -> None:
    """Entry point reading Stop JSON from stdin and writing decision JSON to stdout."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except (json.JSONDecodeError, OSError):
        print(json.dumps({"decision": "allow"}))
        return

    if not isinstance(payload, dict):
        print(json.dumps({"decision": "allow"}))
        return

    print(json.dumps(_evaluate(payload)))


if __name__ == "__main__":
    main()
