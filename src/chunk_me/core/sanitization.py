"""Redaction and truncation helpers for user-facing and log error strings."""

import re

_SECRET_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
_SECRET_TOKEN_RE = re.compile(r"\b(?:sk-or-v1-|sk-or-|sk-|AIza)[A-Za-z0-9_\-]{8,}")
_SECRET_PARAM_RE = re.compile(r"((?:api_?key|token|secret)\s*[=:]\s*)[^\s,;\"']+", re.IGNORECASE)


def sanitize_fallback_reason(exc: BaseException | str, *, max_len: int = 240) -> str:
    """Format a concise, single-line fallback reason with API keys and tokens redacted."""
    if isinstance(exc, BaseException):
        raw = f"{type(exc).__name__}: {exc}" if str(exc).strip() else type(exc).__name__
    else:
        raw = exc
    collapsed = " ".join(raw.split())
    redacted = _SECRET_BEARER_RE.sub(r"\1[REDACTED]", collapsed)
    redacted = _SECRET_TOKEN_RE.sub("[REDACTED]", redacted)
    redacted = _SECRET_PARAM_RE.sub(r"\1[REDACTED]", redacted)
    if len(redacted) <= max_len:
        return redacted
    return redacted[: max_len - 3].rstrip() + "..."
