"""PreToolUse hook blocking forbidden code/config, secret, and anti-cheat patterns."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from _common import FORBIDDEN_PACKAGES, is_secret_env_name, repo_root

try:
    from _metrics import emit_event
except ImportError:

    def emit_event(**kwargs: Any) -> None:
        return


_OS_ENV_RE = re.compile(r"\bos\.(?:environ|getenv)\b")
_EVENT_SOURCE_RE = re.compile(r"\bnew\s+EventSource\s*\(")
_MYPY_STRICT_FALSE_RE = re.compile(r"(?i)\bstrict\s*=\s*false\b")
_MYPY_IGNORE_ERRORS_RE = re.compile(r"(?i)\bignore_errors\s*=\s*true\b")
_MYPY_CHUNK_ME_OVERRIDE_RE = re.compile(r"(?i)module\s*=\s*\[[^\]]*chunk_me")
_FORBIDDEN_DEP_ALTERNATION = "|".join(
    re.escape(pkg).replace(r"\-", "[-_]") for pkg in sorted(FORBIDDEN_PACKAGES)
)
_FORBIDDEN_PYPROJECT_DEP_RE = re.compile(
    rf"""(?i)["'](?:{_FORBIDDEN_DEP_ALTERNATION})(?:[<>=!~;\[\s"']|$)"""
)

_PY_NOQA_RE = re.compile(r"#\s*noqa\b", re.IGNORECASE)
_PY_SKIP_RE = re.compile(r"@pytest\.mark\.skip(?:if)?\b")
_PY_EMPTY_EXCEPT_RE = re.compile(
    r"(?m)^\s*except(?:\s+Exception(?:\s+as\s+[A-Za-z_]\w*)?)?\s*:\s*(?:#[^\n]*)?(?:\n\s+)?pass\b"
)

_TS_SUPPRESS_RE = re.compile(r"@ts-(?:ignore|nocheck)\b")
_TS_ESLINT_DISABLE_RE = re.compile(r"\beslint-disable(?:-next-line|-line)?\b")
_TS_AS_ANY_RE = re.compile(r"\bas\s+any\b")
_TS_SKIP_ONLY_RE = re.compile(r"\b(?:it|test|describe)\.(?:skip|only)\s*\(")
_TS_STALE_PALETTE_RE = re.compile(
    r"\b(?:bg|text|border|ring|from|to|via|divide|placeholder|decoration|outline|shadow)"
    r"-(?:slate|cyan|indigo|violet|emerald|amber|rose)-\d{2,3}\b"
)
_TS_PROSE_INVERT_RE = re.compile(r"\bprose-invert\b")

_HOOK_TEST_EXEMPT_PATHS = frozenset({"tests/unit/test_agent_hooks.py"})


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
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError:
        return None


def _strip_comment_lines(text: str, *, prefixes: tuple[str, ...]) -> str:
    kept = [line for line in text.splitlines() if not line.lstrip().startswith(prefixes)]
    return "\n".join(kept)


def _check_python_app(texts: list[str]) -> tuple[str, str] | None:
    for text in texts:
        code = _strip_comment_lines(text, prefixes=("#",))
        if _OS_ENV_RE.search(code):
            return (
                "os_environ",
                "Never access os.environ / os.getenv directly in src/chunk_me/; "
                "use pydantic-settings (Settings).",
            )
    return None


def _check_python_anti_cheat(texts: list[str]) -> tuple[str, str] | None:
    for text in texts:
        if _PY_NOQA_RE.search(text):
            return (
                "anti_cheat_noqa",
                "Do not add '# noqa' suppressions; fix the underlying lint issue instead.",
            )
        code = _strip_comment_lines(text, prefixes=("#",))
        if _PY_SKIP_RE.search(code):
            return (
                "anti_cheat_skip",
                "Do not skip tests with @pytest.mark.skip/skipif without explicit approval.",
            )
        if _PY_EMPTY_EXCEPT_RE.search(code):
            return (
                "anti_cheat_empty_except",
                "Do not swallow errors with bare 'except: pass' or 'except Exception: pass'.",
            )
    return None


def _check_frontend_ts(texts: list[str]) -> tuple[str, str] | None:
    for text in texts:
        if _TS_SUPPRESS_RE.search(text):
            return (
                "anti_cheat_ts_suppress",
                "Do not suppress TypeScript checks with @ts-ignore / @ts-nocheck.",
            )
        if _TS_ESLINT_DISABLE_RE.search(text):
            return (
                "anti_cheat_eslint_disable",
                "Do not add eslint-disable directives; fix the underlying issue instead.",
            )
        code = _strip_comment_lines(text, prefixes=("//", "/*", "*"))
        if _EVENT_SOURCE_RE.search(code):
            return (
                "event_source",
                "Never use browser EventSource in frontend/src/; "
                "use native fetch() + ReadableStream SSE with AbortController.",
            )
        if _TS_AS_ANY_RE.search(code):
            return (
                "anti_cheat_as_any",
                "Do not bypass strict TypeScript typing with 'as any'.",
            )
        if _TS_SKIP_ONLY_RE.search(code):
            return (
                "anti_cheat_skip",
                "Do not leave .skip() or .only() in frontend tests without explicit approval.",
            )
        if _TS_STALE_PALETTE_RE.search(code) or _TS_PROSE_INVERT_RE.search(code):
            return (
                "stale_tailwind_token",
                "Do not use hardcoded Tailwind palette classes "
                "(slate/cyan/indigo/violet/emerald/amber/rose) or 'prose-invert' in "
                "frontend/src/; use semantic CSS variables from index.css and '.chunkme-prose'.",
            )
    return None


def _check_pyproject(texts: list[str]) -> tuple[str, str] | None:
    for text in texts:
        code = _strip_comment_lines(text, prefixes=("#",))
        if (
            _MYPY_STRICT_FALSE_RE.search(code)
            or _MYPY_IGNORE_ERRORS_RE.search(code)
            or _MYPY_CHUNK_ME_OVERRIDE_RE.search(code)
        ):
            return (
                "mypy_weaken",
                "Never weaken mypy --strict on src/chunk_me/ in pyproject.toml.",
            )
        if _FORBIDDEN_PYPROJECT_DEP_RE.search(code):
            banned = ", ".join(sorted(FORBIDDEN_PACKAGES))
            return (
                "forbidden_dep",
                f"Forbidden dependency in pyproject.toml: do not add {banned}.",
            )
    return None


def _deny(root: Path, rule_id: str, reason: str, target: str) -> dict[str, str]:
    emit_event(
        repo_root=root,
        event_type="hook_deny",
        hook="pre_edit_guard",
        rule_id=rule_id,
        target=target,
    )
    return {"decision": "deny", "reason": reason}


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

    root = repo_root(payload)
    rel_path = _to_rel_posix(raw_path, root)

    # Block secret env edits both inside and outside repo_root.
    if is_secret_env_name(rel_path if rel_path is not None else raw_path):
        return _deny(
            root,
            "secret_file_edit",
            "Never edit secret environment files (.env / .env.prod / .env.local); "
            "update .env.example instead.",
            rel_path if rel_path is not None else Path(raw_path).name,
        )

    if rel_path is None:
        return {"decision": "allow"}

    texts = _collect_new_texts(args)
    if not texts:
        return {"decision": "allow"}

    violation: tuple[str, str] | None = None
    if rel_path.startswith("src/chunk_me/") and rel_path.endswith(".py"):
        violation = _check_python_app(texts) or _check_python_anti_cheat(texts)
    elif (
        rel_path.startswith(("scripts/", "tests/"))
        and rel_path.endswith(".py")
        and rel_path not in _HOOK_TEST_EXEMPT_PATHS
    ):
        violation = _check_python_anti_cheat(texts)
    elif rel_path.startswith("frontend/src/") and rel_path.endswith((".ts", ".tsx")):
        violation = _check_frontend_ts(texts)
    elif rel_path == "pyproject.toml":
        violation = _check_pyproject(texts)

    if violation is not None:
        rule_id, reason = violation
        return _deny(root, rule_id, reason, rel_path)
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
