"""PostToolUse hook passively recording quality-gate run outcomes to .agent-metrics/."""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

try:
    from _metrics import emit_event
except ImportError:

    def emit_event(**kwargs: Any) -> None:
        return


_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_EXIT_CODE_TEXT_RE = re.compile(r"(?i)(?:command\s+)?exited\s+with\s+(?:status|code)\s+(\d+)")


def _repo_root(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd).resolve()
    return Path(__file__).resolve().parents[2]


def _split_shell_segments(command: str) -> list[str]:
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    length = len(command)

    while i < length:
        ch = command[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch in {";", "\n"}:
                segment = "".join(buf).strip()
                if segment:
                    segments.append(segment)
                buf = []
                i += 1
                continue
            if ch in {"&", "|"}:
                next_ch = command[i + 1] if i + 1 < length else ""
                segment = "".join(buf).strip()
                if segment:
                    segments.append(segment)
                buf = []
                i += 2 if next_ch == ch else 1
                continue
        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return segments


def _tokenize(segment: str) -> list[str]:
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()
    idx = 0
    while idx < len(tokens) and _ENV_ASSIGN_RE.match(tokens[idx]):
        idx += 1
    return tokens[idx:]


def _basename(token: str) -> str:
    return token.rsplit("/", maxsplit=1)[-1].lower()


def _detect_tool(tokens: list[str]) -> str | None:
    if not tokens:
        return None
    head = _basename(tokens[0])
    args = tokens[1:]

    if head == "uv" and len(args) >= 2 and args[0] == "run":
        head = _basename(args[1])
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
        if (args and args[0] == "test") or (
            len(args) >= 2 and args[0] == "run" and args[1] == "test"
        ):
            return "npm_test"
    if head == "tsc" and "-b" in args:
        return "npm_build"
    if head == "vite" and args and args[0] == "build":
        return "npm_build"
    if head == "vitest":
        return "npm_test"
    return None


def _detect_gate_tools(command: str) -> list[str]:
    seen: list[str] = []
    for segment in _split_shell_segments(command):
        tool = _detect_tool(_tokenize(segment))
        if tool is not None and tool not in seen:
            seen.append(tool)
    return seen


def _extract_command(payload: dict[str, Any]) -> str:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return ""
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return ""
    for key in ("CommandLine", "command_line", "command"):
        value = args.get(key)
        if isinstance(value, str):
            return value
    return ""


def _resolve_outcome(payload: dict[str, Any]) -> tuple[bool, int]:
    error = payload.get("error")
    if error:
        if isinstance(error, str):
            match = _EXIT_CODE_TEXT_RE.search(error)
            if match:
                code = int(match.group(1))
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
                    match = _EXIT_CODE_TEXT_RE.search(raw_text)
                    if match:
                        code = int(match.group(1))
                        return (code == 0, code)
        elif isinstance(container, str):
            match = _EXIT_CODE_TEXT_RE.search(container)
            if match:
                code = int(match.group(1))
                return (code == 0, code)

    return (True, 0)


def _record_metrics(payload: dict[str, Any]) -> None:
    command = _extract_command(payload)
    if not command:
        return
    tools = _detect_gate_tools(command)
    if not tools:
        return

    passed, exit_code = _resolve_outcome(payload)
    root = _repo_root(payload)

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
