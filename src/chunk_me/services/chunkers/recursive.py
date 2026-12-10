"""Token-bounded recursive character chunker preserving exact document offsets."""

from collections.abc import Sequence

from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers.base import (
    ChunkDraft,
    count_tokens,
    get_token_encoding,
    resolve_page_number,
)


def _trim_span(text: str, start: int, end: int) -> tuple[str, int, int] | None:
    """Trim outer whitespace while keeping character offsets accurate."""
    segment = text[start:end]
    stripped = segment.strip()
    if not stripped:
        return None
    leading = len(segment) - len(segment.lstrip())
    trailing = len(segment) - len(segment.rstrip())
    return stripped, start + leading, end - trailing


def _split_by_separator_with_offsets(
    text: str,
    start: int,
    end: int,
    separator: str,
) -> list[tuple[int, int]]:
    """Split ``text[start:end]`` by ``separator``, keeping separator attached on left."""
    spans: list[tuple[int, int]] = []
    cursor = start
    sep_len = len(separator)

    while cursor < end:
        idx = text.find(separator, cursor, end)
        if idx == -1:
            spans.append((cursor, end))
            break
        split_end = idx + sep_len
        spans.append((cursor, split_end))
        cursor = split_end

    return [(s, e) for s, e in spans if text[s:e].strip()]


def _split_by_tokens_with_offsets(
    text: str,
    start: int,
    end: int,
    chunk_size: int,
    chunk_overlap: int,
) -> list[tuple[int, int]]:
    """Fallback hard token-window splitter for unbroken text exceeding ``chunk_size``."""
    encoding = get_token_encoding()
    segment = text[start:end]
    tokens = encoding.encode(segment, disallowed_special=())
    if len(tokens) <= chunk_size:
        return [(start, end)]

    step = max(1, chunk_size - chunk_overlap)
    spans: list[tuple[int, int]] = []
    local_cursor = 0

    for tok_start in range(0, len(tokens), step):
        tok_end = min(tok_start + chunk_size, len(tokens))
        window_text = encoding.decode(tokens[tok_start:tok_end])
        if not window_text.strip():
            continue

        found = segment.find(window_text, local_cursor)
        if found != -1:
            spans.append((start + found, start + found + len(window_text)))
            if tok_end >= len(tokens):
                break
            overlap_prefix = encoding.decode(tokens[tok_start : tok_start + step])
            local_cursor = found + len(overlap_prefix)
        else:
            # Byte-level BPE boundary fallback when a multi-byte char straddles a token edge
            approx_start = int((tok_start / len(tokens)) * len(segment))
            approx_end = max(approx_start + 1, int((tok_end / len(tokens)) * len(segment)))
            spans.append((start + approx_start, min(end, start + approx_end)))
        if tok_end >= len(tokens):
            break

    return spans


def _collect_atomic_spans(
    text: str,
    start: int,
    end: int,
    separators: Sequence[str],
    chunk_size: int,
    chunk_overlap: int,
) -> list[tuple[int, int]]:
    """Recursively break ``text[start:end]`` into spans each <= ``chunk_size`` tokens."""
    trimmed = _trim_span(text, start, end)
    if trimmed is None:
        return []
    seg_text, seg_start, seg_end = trimmed

    if count_tokens(seg_text) <= chunk_size:
        return [(seg_start, seg_end)]

    for idx, separator in enumerate(separators):
        if separator == "":
            return _split_by_tokens_with_offsets(
                text,
                seg_start,
                seg_end,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        if separator in seg_text:
            pieces = _split_by_separator_with_offsets(text, seg_start, seg_end, separator)
            if len(pieces) <= 1:
                continue
            remaining_seps = separators[idx + 1 :]
            atomic: list[tuple[int, int]] = []
            for p_start, p_end in pieces:
                p_trimmed = _trim_span(text, p_start, p_end)
                if p_trimmed is None:
                    continue
                if count_tokens(p_trimmed[0]) <= chunk_size:
                    atomic.append((p_start, p_end))
                else:
                    atomic.extend(
                        _collect_atomic_spans(
                            text,
                            p_start,
                            p_end,
                            remaining_seps,
                            chunk_size=chunk_size,
                            chunk_overlap=chunk_overlap,
                        )
                    )
            return atomic

    return _split_by_tokens_with_offsets(
        text,
        seg_start,
        seg_end,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )


def split_text_recursive_with_offsets(
    text: str,
    *,
    chunk_size: int,
    chunk_overlap: int,
    separators: Sequence[str],
    base_offset: int = 0,
) -> list[tuple[str, int, int]]:
    """Split ``text`` recursively and return ``(chunk_text, start_char, end_char)`` tuples."""
    if not text.strip():
        return []

    atomic_spans = _collect_atomic_spans(
        text,
        0,
        len(text),
        separators,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    if not atomic_spans:
        return []

    results: list[tuple[str, int, int]] = []
    window: list[tuple[int, int]] = []

    for piece_start, piece_end in atomic_spans:
        if window:
            candidate = _trim_span(text, window[0][0], piece_end)
            if candidate is not None and count_tokens(candidate[0]) > chunk_size:
                emitted = _trim_span(text, window[0][0], window[-1][1])
                if emitted is not None:
                    results.append((emitted[0], base_offset + emitted[1], base_offset + emitted[2]))

                # Retain tail spans up to chunk_overlap tokens while guaranteeing progress.
                window.pop(0)
                while window:
                    overlap_slice = _trim_span(text, window[0][0], window[-1][1])
                    with_next = _trim_span(text, window[0][0], piece_end)
                    overlap_ok = (
                        overlap_slice is not None
                        and count_tokens(overlap_slice[0]) <= chunk_overlap
                    )
                    next_fits = with_next is not None and count_tokens(with_next[0]) <= chunk_size
                    if overlap_ok and next_fits:
                        break
                    window.pop(0)

        window.append((piece_start, piece_end))

    if window:
        emitted = _trim_span(text, window[0][0], window[-1][1])
        if emitted is not None:
            results.append((emitted[0], base_offset + emitted[1], base_offset + emitted[2]))

    return results


class RecursiveCharacterChunker:
    """Recursive separator splitter bounded by token count and overlap."""

    def __init__(self, config: RecursiveConfig) -> None:
        self._config = config

    async def chunk(
        self,
        text: str,
        *,
        page_map: Sequence[PageSpan] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` into standard overlapping recursive chunks."""
        spans = split_text_recursive_with_offsets(
            text,
            chunk_size=self._config.chunk_size,
            chunk_overlap=self._config.chunk_overlap,
            separators=self._config.separators,
        )
        return [
            ChunkDraft(
                chunk_index=idx,
                content=chunk_text,
                token_count=count_tokens(chunk_text),
                chunk_level="standard",
                page_number=resolve_page_number(start_char, page_map),
                start_char=start_char,
                end_char=end_char,
            )
            for idx, (chunk_text, start_char, end_char) in enumerate(spans)
        ]
