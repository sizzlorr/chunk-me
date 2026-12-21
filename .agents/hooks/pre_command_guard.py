"""PreToolUse hook blocking pip invocations and forbidden dependencies in run_command."""

from __future__ import annotations

import json
import re
import shlex
import sys
from typing import Any

_PIP_BIN_RE = re.compile(r"^pip(\d+(\.\d+)*)?$")
_PYTHON_BIN_RE = re.compile(r"^python(\d+(\.\d+)*)?$")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PKG_SPLIT_RE = re.compile(r"[<>=!~;\[\s]")

_FORBIDDEN_PACKAGES = frozenset(
    {
        "litellm",
        "torch",
        "sentence-transformers",
        "cohere",
    }
)

_UV_ADD_VALUE_FLAGS = frozenset(
    {
        "--group",
        "--optional",
        "--extra",
        "--bounds",
        "--python",
        "--directory",
        "--project",
        "--package",
        "--index",
        "--default-index",
        "--find-links",
        "--branch",
        "--tag",
        "--rev",
        "--subdirectory",
        "--color",
        "--config-file",
        "--cache-dir",
    }
)


def _split_shell_segments(command: str) -> list[str]:
    """Split chained shell commands on &&, ||, ;, |, and newlines outside quotes."""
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


def _normalize_pkg(token: str) -> str:
    base = _PKG_SPLIT_RE.split(token, maxsplit=1)[0]
    return base.lower().replace("_", "-")


def _check_uv_add(tokens: list[str]) -> str | None:
    is_dev = False
    packages: list[str] = []
    skip_next = False
    after_double_dash = False

    i = 2
    while i < len(tokens):
        tok = tokens[i]
        if skip_next:
            skip_next = False
            i += 1
            continue
        if after_double_dash:
            packages.append(tok)
            i += 1
            continue
        if tok == "--":
            after_double_dash = True
            i += 1
            continue
        if tok == "--dev":
            is_dev = True
            i += 1
            continue
        if tok == "--group" and i + 1 < len(tokens):
            if tokens[i + 1] == "dev":
                is_dev = True
            skip_next = True
            i += 1
            continue
        if tok.startswith("--group="):
            if tok.split("=", maxsplit=1)[1] == "dev":
                is_dev = True
            i += 1
            continue
        if tok in _UV_ADD_VALUE_FLAGS:
            skip_next = True
            i += 1
            continue
        if tok.startswith("-"):
            i += 1
            continue
        packages.append(tok)
        i += 1

    for raw_pkg in packages:
        pkg = _normalize_pkg(raw_pkg)
        if pkg in _FORBIDDEN_PACKAGES:
            return (
                f"Forbidden dependency '{pkg}': keep the $0/mo Docker image lean "
                "and use LLMProvider / local FlashRank ONNX."
            )
        if pkg == "deepeval" and not is_dev:
            return "Keep deepeval in --dev dependencies only (use: uv add --dev deepeval)."
    return None


def _check_segment(tokens: list[str]) -> str | None:
    if not tokens:
        return None
    head = _basename(tokens[0])

    if _PIP_BIN_RE.match(head):
        return "Use uv exclusively (uv add / uv run). Never invoke pip."

    if _PYTHON_BIN_RE.match(head) and len(tokens) >= 3 and tokens[1] == "-m" and tokens[2] == "pip":
        return "Use uv exclusively (uv add / uv run). Never invoke pip."

    if head == "uv" and len(tokens) >= 2:
        subcmd = tokens[1]
        if subcmd == "pip":
            return "Use uv exclusively (uv add / uv run). Never invoke pip."
        if subcmd == "run" and len(tokens) >= 3:
            run_head = _basename(tokens[2])
            if _PIP_BIN_RE.match(run_head):
                return "Use uv exclusively (uv add / uv run). Never invoke pip."
            if (
                _PYTHON_BIN_RE.match(run_head)
                and len(tokens) >= 5
                and tokens[3] == "-m"
                and tokens[4] == "pip"
            ):
                return "Use uv exclusively (uv add / uv run). Never invoke pip."
        if subcmd == "add":
            return _check_uv_add(tokens)

    return None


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


def _evaluate(payload: dict[str, Any]) -> dict[str, str]:
    command = _extract_command(payload)
    if not command:
        return {"decision": "allow"}
    for segment in _split_shell_segments(command):
        reason = _check_segment(_tokenize(segment))
        if reason is not None:
            return {"decision": "deny", "reason": reason}
    return {"decision": "allow"}


def main() -> None:
    """Entry point reading PreToolUse JSON from stdin and writing decision JSON to stdout."""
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
