"""Embedding-similarity semantic breakpoint chunker."""

import re
from collections.abc import Sequence

import numpy as np

from chunk_me.schemas.chunking import SemanticConfig
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers.base import (
    DEFAULT_SEPARATORS,
    ChunkDraft,
    count_tokens,
    resolve_page_number,
)
from chunk_me.services.chunkers.recursive import split_text_recursive_with_offsets
from chunk_me.services.embeddings import EmbeddingProvider

_SENTENCE_SPLIT_RE = re.compile(r"[^.!?\n]+(?:[.!?]+|\n+|$)")
_LARGE_DOC_SENTENCE_THRESHOLD = 80


def _split_sentences_with_offsets(text: str) -> list[tuple[str, int, int]]:
    """Extract non-empty sentence spans preserving exact character offsets."""
    sentences: list[tuple[str, int, int]] = []
    for match in _SENTENCE_SPLIT_RE.finditer(text):
        raw = match.group(0)
        stripped = raw.strip()
        if not stripped:
            continue
        leading = len(raw) - len(raw.lstrip())
        trailing = len(raw) - len(raw.rstrip())
        sentences.append((stripped, match.start() + leading, match.end() - trailing))
    return sentences


def _group_sentences_into_windows(
    sentences: Sequence[tuple[str, int, int]],
    text: str,
    *,
    target_tokens: int,
    threshold: int = _LARGE_DOC_SENTENCE_THRESHOLD,
) -> list[tuple[str, int, int]]:
    """Coalesce adjacent sentences into bounded probe windows for large documents."""
    if threshold == 0 or len(sentences) <= threshold:
        return list(sentences)

    windows: list[tuple[str, int, int]] = []
    win_start = sentences[0][1]
    win_end = sentences[0][2]

    for _sent_text, start, end in sentences[1:]:
        candidate = text[win_start:end].strip()
        if count_tokens(candidate) <= target_tokens:
            win_end = end
        else:
            windows.append((text[win_start:win_end].strip(), win_start, win_end))
            win_start = start
            win_end = end

    tail = text[win_start:win_end].strip()
    if tail:
        windows.append((tail, win_start, win_end))
    return windows


def _compute_adjacent_cosine_distances(vectors: Sequence[list[float]]) -> np.ndarray:
    """Compute cosine distances ``1 - cos(v_i, v_{i+1})`` for adjacent sentence vectors."""
    arr = np.asarray(vectors, dtype=np.float64)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    safe_norms = np.where(norms > 1e-12, norms, 1.0)
    unit = arr / safe_norms
    similarities = np.sum(unit[:-1] * unit[1:], axis=1)
    return 1.0 - np.clip(similarities, -1.0, 1.0)


class SemanticChunker:
    """Splits text where adjacent sentence embedding cosine distance exceeds a quantile."""

    def __init__(self, config: SemanticConfig, embedding_provider: EmbeddingProvider) -> None:
        self._config = config
        self._embedding_provider = embedding_provider

    async def chunk(
        self,
        text: str,
        *,
        page_map: Sequence[PageSpan] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` into semantically coherent chunks bounded by ``min_chunk_size``."""
        raw_sentences = _split_sentences_with_offsets(text)
        if not raw_sentences:
            return []

        probe_threshold = (
            _LARGE_DOC_SENTENCE_THRESHOLD
            if self._config.probe_window_threshold is None
            else self._config.probe_window_threshold
        )
        probe_target = (
            self._config.probe_window_tokens
            if self._config.probe_window_tokens is not None
            else max(48, min(96, self._config.min_chunk_size // 2))
        )
        sentences = _group_sentences_into_windows(
            raw_sentences,
            text,
            target_tokens=probe_target,
            threshold=probe_threshold,
        )
        if len(sentences) == 1:
            sent_text, start, end = sentences[0]
            return [
                ChunkDraft(
                    chunk_index=0,
                    content=sent_text,
                    token_count=count_tokens(sent_text),
                    chunk_level="standard",
                    page_number=resolve_page_number(start, page_map),
                    start_char=start,
                    end_char=end,
                )
            ]

        vectors = await self._embedding_provider.embed_texts(
            [sent for sent, _, _ in sentences],
            task_type="SEMANTIC_SIMILARITY",
        )
        distances = _compute_adjacent_cosine_distances(vectors)

        split_indices: set[int] = set()
        if float(np.ptp(distances)) > 1e-9:
            threshold = float(np.quantile(distances, self._config.breakpoint_threshold))
            for idx, dist in enumerate(distances):
                if float(dist) > threshold:
                    split_indices.add(idx)

        # Group sentence spans between semantic breakpoints.
        raw_groups: list[tuple[int, int]] = []
        group_start = sentences[0][1]
        for idx, (_, _, sent_end) in enumerate(sentences):
            if idx in split_indices:
                raw_groups.append((group_start, sent_end))
                group_start = sentences[idx + 1][1]
        raw_groups.append((group_start, sentences[-1][2]))

        # Merge undersized groups forward (or into the preceding group at tail).
        merged_groups: list[tuple[int, int]] = []
        pending_start: int | None = None
        for g_start, g_end in raw_groups:
            cur_start = pending_start if pending_start is not None else g_start
            cur_text = text[cur_start:g_end].strip()
            if count_tokens(cur_text) < self._config.min_chunk_size:
                pending_start = cur_start
                continue
            merged_groups.append((cur_start, g_end))
            pending_start = None

        if pending_start is not None:
            if merged_groups:
                prev_start, _ = merged_groups[-1]
                merged_groups[-1] = (prev_start, raw_groups[-1][1])
            else:
                merged_groups.append((pending_start, raw_groups[-1][1]))

        drafts: list[ChunkDraft] = []
        max_size = self._config.max_chunk_size
        for start, end in merged_groups:
            segment = text[start:end]
            stripped = segment.strip()
            if not stripped:
                continue
            leading = len(segment) - len(segment.lstrip())
            trailing = len(segment) - len(segment.rstrip())
            adj_start = start + leading
            adj_end = end - trailing
            token_count = count_tokens(stripped)
            if max_size is not None and token_count > max_size:
                fallback_overlap = (
                    self._config.chunk_overlap
                    if self._config.chunk_overlap is not None
                    else min(64, max_size // 8)
                )
                sub_spans = split_text_recursive_with_offsets(
                    stripped,
                    chunk_size=max_size,
                    chunk_overlap=min(fallback_overlap, max(0, max_size - 1)),
                    separators=DEFAULT_SEPARATORS,
                    base_offset=adj_start,
                )
                for sub_text, sub_start, sub_end in sub_spans:
                    drafts.append(
                        ChunkDraft(
                            chunk_index=len(drafts),
                            content=sub_text,
                            token_count=count_tokens(sub_text),
                            chunk_level="standard",
                            page_number=resolve_page_number(sub_start, page_map),
                            start_char=sub_start,
                            end_char=sub_end,
                        )
                    )
                continue

            drafts.append(
                ChunkDraft(
                    chunk_index=len(drafts),
                    content=stripped,
                    token_count=token_count,
                    chunk_level="standard",
                    page_number=resolve_page_number(adj_start, page_map),
                    start_char=adj_start,
                    end_char=adj_end,
                )
            )
        return drafts
