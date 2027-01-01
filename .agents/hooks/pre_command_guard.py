"""PreToolUse hook blocking pip, forbidden deps, secret reads, and destructive commands."""

from __future__ import annotations

import json
import re
import sys
from typing import Any

from _common import (
    FORBIDDEN_PACKAGES,
    basename,
    extract_command,
    extract_command_substitutions,
    is_secret_env_name,
    repo_root,
    split_shell_segments,
    strip_redirection_syntax,
    tokenize,
)

try:
    from _metrics import emit_event
except ImportError:

    def emit_event(**kwargs: Any) -> None:
        return


_PIP_BIN_RE = re.compile(r"^pip(\d+(\.\d+)*)?$")
_PYTHON_BIN_RE = re.compile(r"^python(\d+(\.\d+)*)?$")
_PKG_SPLIT_RE = re.compile(r"[<>=!~;\[\s]")
_DESTRUCTIVE_SQL_RE = re.compile(r"(?i)\bDROP\s+(?:DATABASE|TABLE|SCHEMA)\b")
_SHORT_FORCE_FLAG_RE = re.compile(r"^-[A-Za-z]*f[A-Za-z]*$")
_SHORT_BRANCH_DELETE_FORCE_RE = re.compile(r"^-[A-Za-z]*D[A-Za-z]*$")
_ATTACHED_INPUT_REDIR_RE = re.compile(r"(?<!<)(?:<>|<)(?!<)([^<>\s]+)")

_SECRET_ACCESS_CMDS = frozenset(
    {
        "cat",
        "less",
        "more",
        "head",
        "tail",
        "sed",
        "awk",
        "grep",
        "egrep",
        "fgrep",
        "rg",
        "bat",
        "nl",
        "source",
        ".",
        "cp",
        "mv",
        "rm",
        "base64",
        "strings",
        "diff",
        "xxd",
        "od",
    }
)

_PROTECTED_BRANCHES = frozenset({"main", "master"})
_SHELL_WRAPPERS = frozenset({"sh", "bash", "zsh", "dash"})

_GIT_GLOBAL_VALUE_FLAGS = frozenset(
    {
        "-C",
        "-c",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--config-env",
        "--super-prefix",
        "--exec-path",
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


def _normalize_pkg(token: str) -> str:
    base = _PKG_SPLIT_RE.split(token, maxsplit=1)[0]
    return base.lower().replace("_", "-")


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
        if pkg in FORBIDDEN_PACKAGES:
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


def _parse_git_subcommand(tokens: list[str]) -> tuple[str, list[str]] | None:
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in _GIT_GLOBAL_VALUE_FLAGS:
            idx += 2
            continue
        if any(tok.startswith(f"{flag}=") for flag in _GIT_GLOBAL_VALUE_FLAGS):
            idx += 1
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        return (tok, tokens[idx + 1 :])
    return None


def _check_git(tokens: list[str]) -> tuple[str, str] | None:
    parsed = _parse_git_subcommand(tokens)
    if parsed is None:
        return None
    subcmd, args = parsed

    if subcmd == "push":
        non_flags: list[str] = []
        for tok in args:
            if (
                tok in {"--force", "--force-with-lease", "--force-if-includes"}
                or tok.startswith("--force-with-lease=")
                or _SHORT_FORCE_FLAG_RE.match(tok)
            ):
                return (
                    "destructive_git",
                    "Never force-push (git push --force / -f / --force-with-lease).",
                )
            if not tok.startswith("-"):
                non_flags.append(tok)
        for refspec in non_flags[1:] if len(non_flags) >= 2 else non_flags:
            if refspec.startswith("+"):
                return (
                    "destructive_git",
                    f"Never force-push using '+' refspec '{refspec}'.",
                )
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
            if tok == "--force" or _SHORT_FORCE_FLAG_RE.match(tok):
                return (
                    "destructive_git",
                    "Blocked destructive 'git clean -f'; inspect untracked files manually.",
                )

    if subcmd == "branch":
        flags: list[str] = []
        for tok in args:
            if tok == "--":
                break
            if tok.startswith("-"):
                flags.append(tok)
        if any(_SHORT_BRANCH_DELETE_FORCE_RE.match(tok) for tok in flags) or (
            "--delete" in flags and "--force" in flags
        ):
            return (
                "destructive_git",
                "Blocked destructive 'git branch -D'; "
                "use 'git branch -d' to safely delete merged branches.",
            )

    if subcmd == "checkout":
        after_double_dash = False
        for tok in args:
            if not after_double_dash and tok == "--":
                after_double_dash = True
                continue
            if not after_double_dash and tok.startswith("-"):
                if tok == "--force" or _SHORT_FORCE_FLAG_RE.match(tok):
                    return (
                        "destructive_git",
                        "Blocked destructive 'git checkout --force'; "
                        "discard or stash changes explicitly.",
                    )
                continue
            if tok in {".", "./"}:
                return (
                    "destructive_git",
                    "Blocked destructive 'git checkout .'; "
                    "discard specific files intentionally or stash changes.",
                )

    if subcmd == "restore":
        after_double_dash = False
        skip_next = False
        for tok in args:
            if skip_next:
                skip_next = False
                continue
            if not after_double_dash and tok == "--":
                after_double_dash = True
                continue
            if not after_double_dash and tok.startswith("-"):
                if tok in {"-s", "--source"}:
                    skip_next = True
                continue
            if tok in {".", "./"}:
                return (
                    "destructive_git",
                    "Blocked destructive 'git restore .'; restore specific paths instead.",
                )

    return None


def _check_secret_access(head: str, tokens: list[str]) -> tuple[str, str] | None:
    # Check input redirection (<.env, < .env, leading <.env cmd) on any command.
    next_is_redir_target = False
    for tok in tokens:
        if next_is_redir_target:
            next_is_redir_target = False
            cleaned = strip_redirection_syntax(tok)
            if cleaned and is_secret_env_name(cleaned):
                return (
                    "secret_file_read",
                    f"Never redirect secret env file '{cleaned}'; inspect .env.example instead.",
                )
        if tok.endswith("<>") or (tok.endswith("<") and not tok.endswith("<<")):
            next_is_redir_target = True
            continue
        if "<" in tok:
            for target in _ATTACHED_INPUT_REDIR_RE.findall(tok):
                if is_secret_env_name(target):
                    return (
                        "secret_file_read",
                        f"Never redirect secret env file '{target}'; inspect .env.example instead.",
                    )

    if head not in _SECRET_ACCESS_CMDS:
        return None
    for tok in tokens[1:]:
        if tok == "--":
            continue
        if tok.startswith("-"):
            continue
        cleaned = strip_redirection_syntax(tok)
        if cleaned and is_secret_env_name(cleaned):
            return (
                "secret_file_read",
                f"Never read or manipulate secret env file '{cleaned}'; "
                "inspect .env.example instead.",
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


def _extract_shell_wrapper_cmd(head: str, tokens: list[str]) -> str | None:
    if head not in _SHELL_WRAPPERS:
        return None
    for idx, tok in enumerate(tokens[1:], start=1):
        is_c_flag = tok == "-c" or (
            tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]
        )
        if is_c_flag and idx + 1 < len(tokens):
            return tokens[idx + 1]
    return None


def _check_segment(tokens: list[str]) -> tuple[str, str] | None:
    if not tokens:
        return None
    head = basename(tokens[0])

    if _PIP_BIN_RE.match(head):
        return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")

    if _PYTHON_BIN_RE.match(head) and len(tokens) >= 3 and tokens[1] == "-m" and tokens[2] == "pip":
        return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")

    if head == "uv" and len(tokens) >= 2:
        subcmd = tokens[1]
        if subcmd == "pip":
            return ("pip_forbidden", "Use uv exclusively (uv add / uv run). Never invoke pip.")
        if subcmd == "run" and len(tokens) >= 3:
            run_head = basename(tokens[2])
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


def _check_command(command: str, *, depth: int = 0) -> tuple[str, str, str] | None:
    """Return (rule_id, reason, offending_segment) recursively inspecting substitutions/wrappers."""
    if depth > 3:
        return None

    # Inspect substitutions on the full command BEFORE splitting on ; / && / || / |
    # so unquoted $(cmd1 | cmd2) and `cmd1; cmd2` cannot bypass inner checks.
    for sub_cmd in extract_command_substitutions(command):
        nested = _check_command(sub_cmd, depth=depth + 1)
        if nested is not None:
            return nested

    for segment in split_shell_segments(command):
        tokens = tokenize(segment)
        violation = _check_segment(tokens)
        if violation is not None:
            return (violation[0], violation[1], segment)

        if tokens:
            wrapper_cmd = _extract_shell_wrapper_cmd(basename(tokens[0]), tokens)
            if wrapper_cmd is not None:
                nested = _check_command(wrapper_cmd, depth=depth + 1)
                if nested is not None:
                    return nested

    return None


def _evaluate(payload: dict[str, Any]) -> dict[str, str]:
    command = extract_command(payload)
    if not command:
        return {"decision": "allow"}
    root = repo_root(payload)
    result = _check_command(command)
    if result is not None:
        rule_id, reason, segment = result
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
