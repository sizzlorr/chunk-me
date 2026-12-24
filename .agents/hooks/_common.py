"""Shared stdlib-only shell parsing and path helpers for Antigravity hooks."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Any

ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SAFE_ENV_SUFFIXES = (".example", ".sample", ".template")
FORBIDDEN_PACKAGES = frozenset(
    {
        "litellm",
        "torch",
        "sentence-transformers",
        "cohere",
    }
)


def repo_root(payload: dict[str, Any]) -> Path:
    """Resolve repository root from hook payload cwd or fallback to script ancestry."""
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        candidate = Path(cwd).resolve()
        if (candidate / "AGENTS.md").is_file() or (candidate / ".agents").is_dir():
            return candidate
    return Path(__file__).resolve().parents[2]


def split_shell_segments(command: str) -> list[str]:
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


def extract_command_substitutions(command: str) -> list[str]:
    """Extract executable $(...) and backtick substitutions outside single quotes."""
    found: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    length = len(command)

    while i < length:
        ch = command[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            i += 1
            continue
        if not in_single:
            is_cmd_sub = ch == "$" and i + 1 < length and command[i + 1] == "("
            is_proc_sub = (
                not in_double and ch in {"<", ">"} and i + 1 < length and command[i + 1] == "("
            )
            if is_cmd_sub or is_proc_sub:
                depth = 1
                j = i + 2
                inner_single = False
                inner_double = False
                inner_esc = False
                while j < length and depth > 0:
                    c2 = command[j]
                    if inner_esc:
                        inner_esc = False
                        j += 1
                        continue
                    if c2 == "\\" and not inner_single:
                        inner_esc = True
                        j += 1
                        continue
                    if c2 == "'" and not inner_double:
                        inner_single = not inner_single
                    elif c2 == '"' and not inner_single:
                        inner_double = not inner_double
                    elif not inner_single and not inner_double:
                        if c2 == "(":
                            depth += 1
                        elif c2 == ")":
                            depth -= 1
                    j += 1
                if depth == 0:
                    inner = command[i + 2 : j - 1].strip()
                    if inner:
                        found.append(inner)
                    i = j
                    continue
            if ch == "`":
                j = i + 1
                while j < length and command[j] != "`":
                    if command[j] == "\\" and j + 1 < length:
                        j += 2
                        continue
                    j += 1
                if j < length:
                    inner = command[i + 1 : j].strip()
                    if inner:
                        found.append(inner)
                    i = j + 1
                    continue
        i += 1
    return found


def tokenize(segment: str) -> list[str]:
    """Tokenize a shell segment and strip leading VAR=val environment assignments."""
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()
    idx = 0
    while idx < len(tokens) and ENV_ASSIGN_RE.match(tokens[idx]):
        idx += 1
    return tokens[idx:]


def basename(token: str) -> str:
    """Return lowercase basename of a POSIX-style path or command token."""
    return token.rsplit("/", maxsplit=1)[-1].lower()


def is_secret_env_name(token: str) -> bool:
    """Return True if token targets a secret .env file (excluding safe template suffixes)."""
    name = basename(token)
    if name.endswith(SAFE_ENV_SUFFIXES):
        return False
    return name == ".env" or name.startswith(".env.")


def strip_redirection_syntax(token: str) -> str:
    """Strip shell redirection operators attached to a token (e.g., <.env, .env>/dev/null)."""
    cleaned = re.sub(r"^\d*[<>]+&?", "", token)
    cleaned = re.split(r"[<>]", cleaned, maxsplit=1)[0]
    return cleaned.strip()


def extract_command(payload: dict[str, Any]) -> str:
    """Extract CommandLine string from a PreToolUse/PostToolUse hook payload."""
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
