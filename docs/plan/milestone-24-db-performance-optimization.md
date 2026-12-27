← [Master Plan](../PLAN.md) · [Prev: M23](milestone-23-notebooklm-ui-redesign.md)

# Milestone 24: PostgreSQL Query, Index & Storage Optimization

### Goal & Scope
Resolve the highest-impact database performance, index utilization, TOAST amplification, and storage bloat issues surfaced by the live Neon PostgreSQL diagnostic across `production` and `dev`:

1. **HNSW Vector Index Eligibility & Recall Safety:** Remove `, id ASC` from the inner dense `ORDER BY` in retrieval SQL so `pgvector` can match `ix_chunks_embedding_hnsw`, and set `SET LOCAL hnsw.iterative_scan = relaxed_order` on dense/hybrid retrieval transactions to prevent post-filtering recall loss across multiple `index_id`s.
2. **Sparse FTS SQL Deduplication:** Compute `websearch_to_tsquery` and `ts_rank_cd` once per leg in CTEs instead of repeating them 3× inside `SELECT` / `ROW_NUMBER()` / `ORDER BY`.
3. **Single-Pass Arena Benchmarks SQL:** Collapse `query_arena_benchmarks`'s 4 separate SQL round-trips (6 table scans + repeated TOAST JSONB decompressions) into a single `MATERIALIZED` CTE query using `CROSS JOIN LATERAL (VALUES ...)`.
4. **Eliminate Cascading `raw_table_markdown` Snapshot Bloat:** Strip `raw_table_markdown` from `RetrievalSnapshot` payloads when snapshotting into `arena_runs` and `benchmark_reports` (and Langfuse trace outputs) while retaining it inside `chunks.metadata_json` per existing spec.
5. **Defer Heavy TOAST Columns:** Add persisted generated column `documents.has_cleaned_text` and `defer()` `raw_text`, `cleaned_raw_text`, `page_map`, and `cleaned_page_map` on metadata queries; `load_only(Document.id, Document.is_demo)` on index mutations; defer `DocumentFigure.image_bytes` for already-captioned figures; slice `func.left(Chunk.content, 512).label("content")` in 2D PCA projection.
6. **Alembic `0009` Index & FK Hygiene:** Add missing FK indexes (`arena_runs.index_a_id`, `arena_runs.index_b_id`), composite/partial hot-path indexes (`arena_runs_doc_session_created`, `chunks_index_id_chunk_index_embedded`, partial `ix_chunks_tsv_gin`, `ix_document_indexes_active_status_created_at`, `ix_documents_session_expires_at`, `ix_documents_is_demo_created_at`, `ix_benchmark_reports_public_created`, `ix_config_presets_kind_public_updated`), and drop redundant/unused indexes.
7. **LangGraph Checkpoint Bloat & Cleanup:** Compute `DocumentFeatures` before `graph.ainvoke(...)` so `raw_text` is never serialized into `checkpoints` / `checkpoint_blobs` / `checkpoint_writes`; delete checkpoint rows on approve/dismiss/delete and purge orphaned threads periodically in `SessionCleanupWorker`.
8. **Neon Observability:** Enable `pg_stat_statements` on both Neon `dev` and `production` branches.

### Guardrails
- Preserve Baseline-First & Opt-In Configurability invariants (zero hidden pipeline magic; `config_hash` unchanged).
- Preserve all API response shapes, Pydantic contracts, and existing test assertions without weakening tests.
- Avoid `MissingGreenlet` traps when deferring async SQLAlchemy columns (especially `Document.has_cleaned_text`).
- Do **not** apply Alembic `0009` directly against Neon `production` inside this milestone turn; run DDL migrations against local/dev DBs and verify cleanly.
