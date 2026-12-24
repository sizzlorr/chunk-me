"""PreToolUse hook blocking pip, forbidden deps, secret reads, and destructive commands."""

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


_PIP_BIN_RE = re.compile(r"^pip(\d+(\.\d+)*)?$")
_PYTHON_BIN_RE = re.compile(r"^python(\d+(\.\d+)*)?$")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PKG_SPLIT_RE = re.compile(r"[<>=!~;\[\s]")
_DESTRUCTIVE_SQL_RE = re.compile(r"(?i)\bDROP\s+(?:DATABASE|TABLE|SCHEMA)\b")
_GIT_CLEAN_FORCE_RE = re.compile(r"^-[A-Za-z]*f[A-Za-z]*$")

_FORBIDDEN_PACKAGES = frozenset(
    {
        "litellm",
        "torch",
        "sentence-transformers",
        "cohere",
    }
)

_SECRET_ACCESS_CMDS = frozenset(
    {
        "cat",
        "less",
        "more",
        "head",
        "tail",
        "sed",
        "awk",
        "bat",
        "nl",
        "source",
        ".",
        "cp",
        "mv",
        "rm",
    }
)

_SAFE_ENV_SUFFIXES = (".example", ".sample", ".template")
_PROTECTED_BRANCHES = frozenset({"main", "master"})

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


def _repo_root(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd).resolve()
    return Path(__file__).resolve().parents[2]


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


def _is_secret_env_arg(token: str) -> bool:
    name = _basename(token)
    if name.endswith(_SAFE_ENV_SUFFIXES):
        return False
    return name == ".env" or name.startswith(".env.")


def _check_uv_add(tokens: list[str]) -> tuple[str, str] | None:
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
                "forbidden_dep",
                f"Forbidden dependency '{pkg}': keep the $0/mo Docker image lean "
                "and use LLMProvider / local FlashRank ONNX.",
            )
        if pkg == "deepeval" and not is_dev:
            return (
                "deepeval_non_dev",
                "Keep deepeval in --dev dependencies only (use: uv add --dev deepeval).",
            )
    return None


def _check_git(tokens: list[str]) -> tuple[str, str] | None:
    if len(tokens) < 2:
        return None
    subcmd = tokens[1]
    args = tokens[2:]

    if subcmd == "push":
        for tok in args:
            if tok in {"--force", "-f", "--force-with-lease"}:
                return (
                    "destructive_git",
                    "Never force-push (git push --force / -f / --force-with-lease).",
                )
        non_flags = [tok for tok in args if not tok.startswith("-")]
        for refspec in non_flags[1:] if len(non_flags) >= 2 else non_flags:
            target = refspec.rsplit(":", maxsplit=1)[-1]
            target_branch = target.removeprefix("refs/heads/")
            if target_branch in _PROTECTED_BRANCHES:
                return (
                    "direct_push_main",
                    f"Never push directly to '{target_branch}'; "
                    "push a feature branch and open a PR.",
                )
        return None

    if subcmd == "reset" and "--hard" in args:
        return (
            "destructive_git",
            "Blocked destructive 'git reset --hard'; use non-destructive git recovery.",
        )

    if subcmd == "clean":
        for tok in args:
            if tok == "--force" or _GIT_CLEAN_FORCE_RE.match(tok):
                return (
                    "destructive_git",
                    "Blocked destructive 'git clean -f'; inspect untracked files manually.",
                )

    return None


def _check_secret_access(head: str, tokens: list[str]) -> tuple[str, str] | None:
    if head not in _SECRET_ACCESS_CMDS:
        return None
    for tok in tokens[1:]:
        if tok == "--":
            continue
        if tok.startswith("-"):
            continue
        if _is_secret_env_arg(tok):
            return (
                "secret_file_read",
                f"Never read or manipulate secret env file '{tok}'; inspect .env.example instead.",
            )
    return None


def _check_destructive_sql(head: str, tokens: list[str]) -> tuple[str, str] | None:
    sql_client = head in {"psql", "sqlite3", "mysql"}
    inline_python = _PYTHON_BIN_RE.match(head) is not None or (
        head == "uv" and len(tokens) >= 3 and tokens[1] == "run"
    )
    if not sql_client and not inline_python:
        return None
    if inline_python and "-c" not in tokens:
        return None

    joined = " ".join(tokens)
    if _DESTRUCTIVE_SQL_RE.search(joined):
        return (
            "destructive_sql",
            "Blocked destructive SQL statement (DROP DATABASE / TABLE / SCHEMA).",
        )
    return None


def _check_segment(tokens: list[str]) -> tuple[str, str] | None:
    if not tokens:
        return None
    head = _basename(tokens[0])

    if _PIP_BIN_RE.match(head):
        return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")

    if _PYTHON_BIN_RE.match(head) and len(tokens) >= 3 and tokens[1] == "-m" and tokens[2] == "pip":
        return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")

    if head == "uv" and len(tokens) >= 2:
        subcmd = tokens[1]
        if subcmd == "pip":
            return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")
        if subcmd == "run" and len(tokens) >= 3:
            run_head = _basename(tokens[2])
            if _PIP_BIN_RE.match(run_head):
                return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")
            if (
                _PYTHON_BIN_RE.match(run_head)
                and len(tokens) >= 5
                and tokens[3] == "-m"
                and tokens[4] == "pip"
            ):
                return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")
        if subcmd == "add":
            return _check_uv_add(tokens)

    if head == "git":
        return _check_git(tokens)

    secret_violation = _check_secret_access(head, tokens)
    if secret_violation is not None:
        return secret_violation

    return _check_destructive_sql(head, tokens)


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
    root = _repo_root(payload)
    for segment in _split_shell_segments(command):
        violation = _check_segment(_tokenize(segment))
        if violation is not None:
            rule_id, reason = violation
            emit_event(
                repo_root=root,
                event_type="hook_deny",
                hook="pre_command_guard",
                rule_id=rule_id,
                target=segment,
            )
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
