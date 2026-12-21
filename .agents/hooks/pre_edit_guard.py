"""PreToolUse hook blocking forbidden code/config patterns before file edits."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

_OS_ENV_RE = re.compile(r"\bos\.(?:environ|getenv)\b")
_EVENT_SOURCE_RE = re.compile(r"\bnew\s+EventSource\s*\(")
_MYPY_STRICT_FALSE_RE = re.compile(r"(?i)\bstrict\s*=\s*false\b")
_MYPY_IGNORE_ERRORS_RE = re.compile(r"(?i)\bignore_errors\s*=\s*true\b")
_MYPY_CHUNK_ME_OVERRIDE_RE = re.compile(r"(?i)module\s*=\s*\[[^\]]*chunk_me")
_FORBIDDEN_PYPROJECT_DEP_RE = re.compile(
    r"""(?i)["'](?:litellm|torch|sentence-transformers|cohere)(?:[<>=!~;\[\s"']|$)"""
)


def _repo_root(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd).resolve()
    return Path(__file__).resolve().parents[2]


def _extract_target_path(args: dict[str, Any]) -> str:
    for key in ("Path", "TargetFile"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _collect_new_texts(args: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for key in ("Content", "CodeContent", "Replacement", "ReplacementContent"):
        value = args.get(key)
        if isinstance(value, str):
            texts.append(value)

    for list_key in ("Edits", "ReplacementChunks"):
        items = args.get(list_key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    for key in ("Replacement", "ReplacementContent"):
                        value = item.get(key)
                        if isinstance(value, str):
                            texts.append(value)
    return texts


def _to_rel_posix(raw_path: str, root: Path) -> str | None:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        return candidate.as_posix().lstrip("./")
    try:
        return candidate.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def _strip_comment_lines(text: str, *, prefixes: tuple[str, ...]) -> str:
    kept = [line for line in text.splitlines() if not line.lstrip().startswith(prefixes)]
    return "\n".join(kept)


def _check_python_app(texts: list[str]) -> str | None:
    for text in texts:
        code = _strip_comment_lines(text, prefixes=("#",))
        if _OS_ENV_RE.search(code):
            return (
                "Never access os.environ / os.getenv directly in src/chunk_me/; "
                "use pydantic-settings (Settings)."
            )
    return None


def _check_frontend_ts(texts: list[str]) -> str | None:
    for text in texts:
        code = _strip_comment_lines(text, prefixes=("//", "/*", "*"))
        if _EVENT_SOURCE_RE.search(code):
            return (
                "Never use browser EventSource in frontend/src/; "
                "use native fetch() + ReadableStream SSE with AbortController."
            )
    return None


def _check_pyproject(texts: list[str]) -> str | None:
    for text in texts:
        code = _strip_comment_lines(text, prefixes=("#",))
        if (
            _MYPY_STRICT_FALSE_RE.search(code)
            or _MYPY_IGNORE_ERRORS_RE.search(code)
            or _MYPY_CHUNK_ME_OVERRIDE_RE.search(code)
        ):
            return "Never weaken mypy --strict on src/chunk_me/ in pyproject.toml."
        if _FORBIDDEN_PYPROJECT_DEP_RE.search(code):
            return (
                "Forbidden dependency in pyproject.toml: "
                "do not add litellm, torch, sentence-transformers, or cohere."
            )
    return None


def _evaluate(payload: dict[str, Any]) -> dict[str, str]:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {"decision": "allow"}
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return {"decision": "allow"}

    raw_path = _extract_target_path(args)
    if not raw_path:
        return {"decision": "allow"}

    rel_path = _to_rel_posix(raw_path, _repo_root(payload))
    if rel_path is None:
        return {"decision": "allow"}

    texts = _collect_new_texts(args)
    if not texts:
        return {"decision": "allow"}

    reason: str | None = None
    if rel_path.startswith("src/chunk_me/") and rel_path.endswith(".py"):
        reason = _check_python_app(texts)
    elif rel_path.startswith("frontend/src/") and rel_path.endswith((".ts", ".tsx")):
        reason = _check_frontend_ts(texts)
    elif rel_path == "pyproject.toml":
        reason = _check_pyproject(texts)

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
