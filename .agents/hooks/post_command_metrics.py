"""PostToolUse hook passively recording quality-gate run outcomes to .agent-metrics/."""

from __future__ import annotations

import json
import re
import sys
from typing import Any

from _common import basename, extract_command, repo_root, split_shell_segments, tokenize

try:
    from _metrics import emit_event
except ImportError:

    def emit_event(**kwargs: Any) -> None:
        return


_EXIT_CODE_TEXT_RE = re.compile(
    r"(?i)(?:command\s+)?(?:exited\s+with|exit)\s+(?:status|code)\s+(\d+)"
)


def _detect_tool(tokens: list[str]) -> str | None:
    if not tokens:
        return None
    head = basename(tokens[0])
    args = tokens[1:]

    if head == "uv" and len(args) >= 2 and args[0] == "run":
        head = basename(args[1])
        args = args[2:]

    if head == "ruff" and args and args[0] in {"check", "format"}:
        return "ruff"
    if head == "mypy":
        return "mypy"
    if head == "pytest":
        return "pytest"
    if head in {"python", "python3"} and len(args) >= 2 and args[0] == "-m":
        if args[1] == "pytest":
            return "pytest"
        if args[1] == "mypy":
            return "mypy"
        if args[1] == "ruff":
            return "ruff"
    if head == "npm":
        if len(args) >= 2 and args[0] == "run" and args[1] == "build":
            return "npm_build"
        if len(args) >= 2 and args[0] == "run" and args[1] == "lint:boundaries":
            return "npm_boundaries"
        if (args and args[0] == "test") or (
            len(args) >= 2 and args[0] == "run" and args[1] == "test"
        ):
            return "npm_test"
    if head == "depcruise":
        return "npm_boundaries"
    if head == "tsc" and "-b" in args:
        return "npm_build"
    if head == "vite" and args and args[0] == "build":
        return "npm_build"
    if head == "vitest":
        return "npm_test"
    return None


def _detect_gate_tools(command: str) -> list[str]:
    seen: list[str] = []
    for segment in split_shell_segments(command):
        tool = _detect_tool(tokenize(segment))
        if tool is not None and tool not in seen:
            seen.append(tool)
    return seen


def _last_exit_code(text: str) -> int | None:
    matches = _EXIT_CODE_TEXT_RE.findall(text)
    if not matches:
        return None
    return int(matches[-1])


def _resolve_outcome(payload: dict[str, Any]) -> tuple[bool, int]:
    error = payload.get("error")
    if error:
        if isinstance(error, str):
            code = _last_exit_code(error)
            if code is not None:
                return (code == 0, code)
        return (False, 1)

    for container_key in ("toolResponse", "toolResult", "result"):
        container = payload.get(container_key)
        if isinstance(container, dict):
            for code_key in ("exitCode", "exit_code", "returncode", "returnCode"):
                raw_code = container.get(code_key)
                if isinstance(raw_code, int) and not isinstance(raw_code, bool):
                    return (raw_code == 0, raw_code)
            for text_key in ("output", "stdout", "stderr", "text"):
                raw_text = container.get(text_key)
                if isinstance(raw_text, str):
                    code = _last_exit_code(raw_text)
                    if code is not None:
                        return (code == 0, code)
        elif isinstance(container, str):
            code = _last_exit_code(container)
            if code is not None:
                return (code == 0, code)

    return (True, 0)


def _record_metrics(payload: dict[str, Any]) -> None:
    command = extract_command(payload)
    if not command:
        return
    tools = _detect_gate_tools(command)
    if not tools:
        return

    passed, exit_code = _resolve_outcome(payload)
    root = repo_root(payload)

    if passed:
        for tool in tools:
            emit_event(
                repo_root=root,
                event_type="gate_run",
                hook="post_command_metrics",
                tool=tool,
                passed=True,
                exit_code=exit_code,
            )
    elif len(tools) == 1:
        emit_event(
            repo_root=root,
            event_type="gate_run",
            hook="post_command_metrics",
            tool=tools[0],
            passed=False,
            exit_code=exit_code,
        )
    else:
        emit_event(
            repo_root=root,
            event_type="gate_run",
            hook="post_command_metrics",
            tool="gate_chain",
            passed=False,
            exit_code=exit_code,
            target=",".join(tools),
        )


def main() -> None:
    """Entry point reading PostToolUse JSON from stdin and always returning {}."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if isinstance(payload, dict):
            _record_metrics(payload)
    except (json.JSONDecodeError, OSError):
        pass
    print("{}")


if __name__ == "__main__":
    main()
