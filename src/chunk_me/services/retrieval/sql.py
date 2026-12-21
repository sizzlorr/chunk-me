"""PostgreSQL dense, sparse (with relaxed-OR fallback), and hybrid RRF SQL builders."""

import re

_SPARSE_OPERATORS = frozenset({"and", "or", "not"})


def build_relaxed_or_query(query_text: str) -> str:
    """Build an ``OR``-joined keyword query for fallback when strict FTS returns 0 hits."""
    raw_tokens = re.findall(r"[A-Za-z0-9_]+", query_text)
    filtered = [tok for tok in raw_tokens if tok.lower() not in _SPARSE_OPERATORS]
    long_tokens = [tok for tok in filtered if len(tok) >= 2]
    candidates = long_tokens if long_tokens else filtered

    deduped: list[str] = []
    seen: set[str] = set()
    for tok in candidates:
        lowered = tok.lower()
        if lowered not in seen:
            seen.add(lowered)
            deduped.append(tok)
            if len(deduped) >= 24:
                break
    return " OR ".join(deduped)


_DENSE_ONLY_SQL = """
WITH dense_candidates AS (
    SELECT
        id AS chunk_id,
        (1.0 - (embedding <=> CAST(:query_vec AS vector))) AS dense_score,
        ROW_NUMBER() OVER (
            ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
        ) AS dense_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
    ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
    LIMIT :candidate_k
)
SELECT
    c.id AS chunk_id,
    c.parent_chunk_id AS parent_chunk_id,
    c.chunk_level AS chunk_level,
    c.chunk_index AS chunk_index,
    c.content AS content,
    c.token_count AS token_count,
    c.page_number AS page_number,
    c.section_path AS section_path,
    c.metadata_json AS metadata_json,
    d.dense_score AS dense_score,
    CAST(NULL AS double precision) AS sparse_score,
    (CAST(:dense_weight AS double precision) / (:rrf_k + d.dense_rank)) AS rrf_score
FROM dense_candidates d
JOIN chunks c ON c.id = d.chunk_id
ORDER BY d.dense_score DESC, c.chunk_index ASC
"""

_SPARSE_ONLY_SQL = """
WITH strict_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND NOT CAST(:always_or AS boolean)
      AND tsv @@ websearch_to_tsquery('english', :query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
relaxed_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :relaxed_query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :relaxed_query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND (
          CAST(:always_or AS boolean)
          OR (
              CAST(:allow_or_fallback AS boolean)
              AND NOT EXISTS (SELECT 1 FROM strict_sparse)
          )
      )
      AND CAST(:relaxed_query_text AS text) <> ''
      AND tsv @@ websearch_to_tsquery('english', :relaxed_query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :relaxed_query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
sparse_candidates AS (
    SELECT chunk_id, sparse_score, sparse_rank FROM strict_sparse
    UNION ALL
    SELECT chunk_id, sparse_score, sparse_rank FROM relaxed_sparse
)
SELECT
    c.id AS chunk_id,
    c.parent_chunk_id AS parent_chunk_id,
    c.chunk_level AS chunk_level,
    c.chunk_index AS chunk_index,
    c.content AS content,
    c.token_count AS token_count,
    c.page_number AS page_number,
    c.section_path AS section_path,
    c.metadata_json AS metadata_json,
    CAST(NULL AS double precision) AS dense_score,
    s.sparse_score AS sparse_score,
    (CAST(:sparse_weight AS double precision) / (:rrf_k + s.sparse_rank)) AS rrf_score
FROM sparse_candidates s
JOIN chunks c ON c.id = s.chunk_id
ORDER BY s.sparse_score DESC, c.chunk_index ASC
"""

_HYBRID_RRF_SQL = """
WITH dense_candidates AS (
    SELECT
        id AS chunk_id,
        (1.0 - (embedding <=> CAST(:query_vec AS vector))) AS dense_score,
        ROW_NUMBER() OVER (
            ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
        ) AS dense_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
    ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
    LIMIT :candidate_k
),
strict_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND NOT CAST(:always_or AS boolean)
      AND tsv @@ websearch_to_tsquery('english', :query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
relaxed_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :relaxed_query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :relaxed_query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND (
          CAST(:always_or AS boolean)
          OR (
              CAST(:allow_or_fallback AS boolean)
              AND NOT EXISTS (SELECT 1 FROM strict_sparse)
          )
      )
      AND CAST(:relaxed_query_text AS text) <> ''
      AND tsv @@ websearch_to_tsquery('english', :relaxed_query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :relaxed_query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
sparse_candidates AS (
    SELECT chunk_id, sparse_score, sparse_rank FROM strict_sparse
    UNION ALL
    SELECT chunk_id, sparse_score, sparse_rank FROM relaxed_sparse
),
fused AS (
    SELECT
        COALESCE(d.chunk_id, s.chunk_id) AS chunk_id,
        d.dense_score AS dense_score,
        s.sparse_score AS sparse_score,
        (
            COALESCE(CAST(:dense_weight AS double precision) / (:rrf_k + d.dense_rank), 0.0)
            + COALESCE(CAST(:sparse_weight AS double precision) / (:rrf_k + s.sparse_rank), 0.0)
        ) AS rrf_score
    FROM dense_candidates d
    FULL OUTER JOIN sparse_candidates s ON d.chunk_id = s.chunk_id
)
SELECT
    c.id AS chunk_id,
    c.parent_chunk_id AS parent_chunk_id,
    c.chunk_level AS chunk_level,
    c.chunk_index AS chunk_index,
    c.content AS content,
    c.token_count AS token_count,
    c.page_number AS page_number,
    c.section_path AS section_path,
    c.metadata_json AS metadata_json,
    f.dense_score AS dense_score,
    f.sparse_score AS sparse_score,
    f.rrf_score AS rrf_score
FROM fused f
JOIN chunks c ON c.id = f.chunk_id
ORDER BY f.rrf_score DESC, COALESCE(f.dense_score, -1.0) DESC, c.chunk_index ASC
"""
