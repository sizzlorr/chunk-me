"""KV table chunking orchestrator combining prose chunking with row-boundary table splitting."""

from collections.abc import Sequence
from dataclasses import replace

from chunk_me.schemas.chunking import (
    ChunkingConfig,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers.base import (
    ChunkDraft,
    Chunker,
    ChunkLevel,
    ContextAwareChunker,
    count_tokens,
    resolve_page_number,
)
from chunk_me.services.table_compressor import (
    KV_SUBSECTION_PREFIX,
    CompressedDocument,
    CompressedTableSegment,
)


def _is_subsection_line(line: str) -> bool:
    return line.startswith(KV_SUBSECTION_PREFIX)


def split_kv_table_row_groups(
    header_line: str,
    row_lines: Sequence[str],
    *,
    max_tokens: int,
) -> list[list[str]]:
    """Group KV rows on boundaries, avoiding orphan headers and propagating sub-sections."""
    if not row_lines:
        return []

    budget = max(16, max_tokens)
    groups: list[list[str]] = []
    current_rows: list[str] = []
    active_subsection: str | None = None

    for row in row_lines:
        candidate = f"{header_line}\n" + "\n".join([*current_rows, row])
        if current_rows and count_tokens(candidate) > budget:
            trailing: list[str] = []
            if len(current_rows) >= 2 and _is_subsection_line(current_rows[-1]):
                trailing = [current_rows.pop()]
            elif (
                len(current_rows) >= 3
                and _is_subsection_line(current_rows[-2])
                and not _is_subsection_line(current_rows[-1])
            ):
                carried_candidate = f"{header_line}\n" + "\n".join(
                    [current_rows[-2], current_rows[-1], row]
                )
                if count_tokens(carried_candidate) <= budget:
                    trailing = current_rows[-2:]
                    del current_rows[-2:]

            groups.append(current_rows)
            next_rows = [*trailing, row]
            if active_subsection is not None and not _is_subsection_line(next_rows[0]):
                with_sub = f"{header_line}\n" + "\n".join([active_subsection, *next_rows])
                if count_tokens(with_sub) <= budget:
                    next_rows = [active_subsection, *next_rows]
            current_rows = next_rows
        else:
            current_rows.append(row)

        if _is_subsection_line(row):
            active_subsection = row

    if current_rows:
        groups.append(current_rows)
    return groups


def split_kv_table_rows(
    header_line: str,
    row_lines: Sequence[str],
    *,
    max_tokens: int,
) -> list[str]:
    """Split Key-Value table rows strictly on row boundaries, repeating ``header_line``."""
    return [
        f"{header_line}\n" + "\n".join(group)
        for group in split_kv_table_row_groups(header_line, row_lines, max_tokens=max_tokens)
    ]


def _slice_local_page_map(
    page_map: Sequence[PageSpan],
    slice_start: int,
    slice_end: int,
) -> list[PageSpan]:
    local: list[PageSpan] = []
    for span in page_map:
        if span.end_char <= slice_start or span.start_char >= slice_end:
            continue
        local.append(
            PageSpan(
                page_number=span.page_number,
                start_char=max(0, span.start_char - slice_start),
                end_char=max(0, min(slice_end, span.end_char) - slice_start),
            )
        )
    return local


def _standard_table_token_cap(config: ChunkingConfig) -> int:
    match config:
        case RecursiveConfig():
            return config.chunk_size
        case MarkdownConfig():
            return config.max_chunk_size
        case SemanticConfig():
            return config.max_chunk_size if config.max_chunk_size is not None else 1024
        case ParentChildConfig():
            return config.parent_chunk_size


def _build_document_events(
    compressed: CompressedDocument,
) -> list[tuple[int, CompressedTableSegment | None, int]]:
    """Order non-empty prose slices and compressed KV table segments chronologically."""
    prose_slices: list[tuple[int, int]] = []
    cursor = 0
    for seg in compressed.table_segments:
        if seg.start_char > cursor:
            prose_slices.append((cursor, seg.start_char))
        cursor = seg.end_char
    if cursor < len(compressed.text):
        prose_slices.append((cursor, len(compressed.text)))

    events: list[tuple[int, CompressedTableSegment | None, int]] = []
    for p_start, p_end in prose_slices:
        if compressed.text[p_start:p_end].strip():
            events.append((p_start, None, p_end))
    for seg in compressed.table_segments:
        events.append((seg.start_char, seg, seg.end_char))
    events.sort(key=lambda item: item[0])
    return events


async def _chunk_prose_slice(
    text: str,
    page_map: Sequence[PageSpan],
    ev_start: int,
    ev_end: int,
    *,
    chunker: Chunker,
) -> list[ChunkDraft]:
    local_text = text[ev_start:ev_end]
    local_pages = _slice_local_page_map(page_map, ev_start, ev_end)
    if isinstance(chunker, ContextAwareChunker):
        return await chunker.chunk_with_context(
            local_text,
            preceding_text=text[:ev_start],
            page_map=local_pages,
        )
    return await chunker.chunk(local_text, page_map=local_pages)


def _shift_draft(
    draft: ChunkDraft,
    *,
    ev_start: int,
    chunk_index: int,
    page_map: Sequence[PageSpan],
    chunk_level: ChunkLevel | None = None,
    parent_temp_index: int | None = None,
) -> ChunkDraft:
    abs_start = ev_start + draft.start_char
    abs_end = ev_start + draft.end_char
    return replace(
        draft,
        chunk_index=chunk_index,
        chunk_level=chunk_level or draft.chunk_level,
        parent_temp_index=parent_temp_index,
        page_number=resolve_page_number(abs_start, page_map) or draft.page_number,
        start_char=abs_start,
        end_char=abs_end,
        metadata=dict(draft.metadata),
    )


def _append_kv_parent_child_table(
    ev_seg: CompressedTableSegment,
    *,
    config: ParentChildConfig,
    page_map: Sequence[PageSpan],
    parent_drafts: list[ChunkDraft],
    child_drafts: list[ChunkDraft],
) -> None:
    table_meta = {
        "raw_table_markdown": ev_seg.raw_table_markdown,
        "table_caption": ev_seg.caption,
    }
    table_page = resolve_page_number(ev_seg.start_char, page_map)
    parent_row_groups = split_kv_table_row_groups(
        ev_seg.header_line,
        ev_seg.row_lines,
        max_tokens=config.parent_chunk_size,
    )
    for parent_rows in parent_row_groups:
        p_idx = len(parent_drafts)
        p_content = f"{ev_seg.header_line}\n" + "\n".join(parent_rows)
        parent_drafts.append(
            ChunkDraft(
                chunk_index=p_idx,
                content=p_content,
                token_count=count_tokens(p_content),
                chunk_level="parent",
                parent_temp_index=None,
                page_number=table_page,
                section_path=ev_seg.section_path,
                start_char=ev_seg.start_char,
                end_char=ev_seg.end_char,
                metadata=dict(table_meta),
            )
        )
        for c_content in split_kv_table_rows(
            ev_seg.header_line,
            parent_rows,
            max_tokens=config.child_chunk_size,
        ):
            child_drafts.append(
                ChunkDraft(
                    chunk_index=len(child_drafts),
                    content=c_content,
                    token_count=count_tokens(c_content),
                    chunk_level="child",
                    parent_temp_index=p_idx,
                    page_number=table_page,
                    section_path=ev_seg.section_path,
                    start_char=ev_seg.start_char,
                    end_char=ev_seg.end_char,
                    metadata=dict(table_meta),
                )
            )


async def _chunk_parent_child_with_kv_tables(
    compressed: CompressedDocument,
    events: Sequence[tuple[int, CompressedTableSegment | None, int]],
    *,
    config: ParentChildConfig,
    chunker: Chunker,
) -> list[ChunkDraft]:
    parent_drafts: list[ChunkDraft] = []
    child_drafts: list[ChunkDraft] = []

    for ev_start, ev_seg, ev_end in events:
        if ev_seg is None:
            sub_drafts = await _chunk_prose_slice(
                compressed.text,
                compressed.page_map,
                ev_start,
                ev_end,
                chunker=chunker,
            )
            old_to_new_parent: dict[int, int] = {}
            for d in sub_drafts:
                if d.chunk_level == "parent":
                    new_p_idx = len(parent_drafts)
                    old_to_new_parent[d.chunk_index] = new_p_idx
                    parent_drafts.append(
                        _shift_draft(
                            d,
                            ev_start=ev_start,
                            chunk_index=new_p_idx,
                            page_map=compressed.page_map,
                            chunk_level="parent",
                            parent_temp_index=None,
                        )
                    )
            for d in sub_drafts:
                if d.chunk_level != "parent":
                    mapped_parent = (
                        old_to_new_parent.get(d.parent_temp_index)
                        if d.parent_temp_index is not None
                        else None
                    )
                    child_drafts.append(
                        _shift_draft(
                            d,
                            ev_start=ev_start,
                            chunk_index=len(child_drafts),
                            page_map=compressed.page_map,
                            parent_temp_index=mapped_parent,
                        )
                    )
        else:
            _append_kv_parent_child_table(
                ev_seg,
                config=config,
                page_map=compressed.page_map,
                parent_drafts=parent_drafts,
                child_drafts=child_drafts,
            )

    parent_count = len(parent_drafts)
    renumbered_children = [
        replace(d, chunk_index=parent_count + idx, metadata=dict(d.metadata))
        for idx, d in enumerate(child_drafts)
    ]
    return [*parent_drafts, *renumbered_children]


async def _chunk_standard_with_kv_tables(
    compressed: CompressedDocument,
    events: Sequence[tuple[int, CompressedTableSegment | None, int]],
    *,
    config: ChunkingConfig,
    chunker: Chunker,
) -> list[ChunkDraft]:
    standard_drafts: list[ChunkDraft] = []
    cap = _standard_table_token_cap(config)
    for ev_start, ev_seg, ev_end in events:
        if ev_seg is None:
            sub_drafts = await _chunk_prose_slice(
                compressed.text,
                compressed.page_map,
                ev_start,
                ev_end,
                chunker=chunker,
            )
            for d in sub_drafts:
                standard_drafts.append(
                    _shift_draft(
                        d,
                        ev_start=ev_start,
                        chunk_index=len(standard_drafts),
                        page_map=compressed.page_map,
                        chunk_level="standard",
                    )
                )
        else:
            table_meta = {
                "raw_table_markdown": ev_seg.raw_table_markdown,
                "table_caption": ev_seg.caption,
            }
            table_page = resolve_page_number(ev_seg.start_char, compressed.page_map)
            for t_content in split_kv_table_rows(
                ev_seg.header_line,
                ev_seg.row_lines,
                max_tokens=cap,
            ):
                standard_drafts.append(
                    ChunkDraft(
                        chunk_index=len(standard_drafts),
                        content=t_content,
                        token_count=count_tokens(t_content),
                        chunk_level="standard",
                        page_number=table_page,
                        section_path=ev_seg.section_path,
                        start_char=ev_seg.start_char,
                        end_char=ev_seg.end_char,
                        metadata=dict(table_meta),
                    )
                )
    return standard_drafts


async def chunk_with_kv_tables(
    compressed: CompressedDocument,
    *,
    config: ChunkingConfig,
    chunker: Chunker,
) -> list[ChunkDraft]:
    """Chunk prose via ``chunker`` while splitting KV tables strictly on row boundaries."""
    if not compressed.table_segments:
        return await chunker.chunk(compressed.text, page_map=compressed.page_map)

    events = _build_document_events(compressed)
    if isinstance(config, ParentChildConfig):
        return await _chunk_parent_child_with_kv_tables(
            compressed,
            events,
            config=config,
            chunker=chunker,
        )
    return await _chunk_standard_with_kv_tables(
        compressed,
        events,
        config=config,
        chunker=chunker,
    )
