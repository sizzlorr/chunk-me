← [Master Plan](../PLAN.md) · [Prev: M15](milestone-15-figure-vision-indexing.md) · [Next: M18](milestone-18-benchmark-reports.md)

# Milestone 17: Permission-Aware RAG (RBAC & Pre-Retrieval Metadata Filtering)

> **Status: Needs Discussion** — High architectural complexity and security/recall risks. Do not start implementation until the open design decisions below are explicitly resolved and locked in.

### Goal & Scope (Exploratory / Opt-In)
Explore adding **Permission-Aware (RBAC) RAG** with **pre-retrieval metadata filtering** so developers can empirically test access-controlled retrieval, security/leakage invariants, and abstention behavior inside ChunkMe — while preserving the **Baseline-First & Opt-In Configurability** invariant (`acl_roles=None` by default leaves baseline ingestion, indexing, and retrieval completely untouched).

Planned empirical capabilities in **Arena `Pipeline Ablation`**:
- **Persona Comparison:** Same query run as e.g. `intern` vs `executive` (verifying zero unauthorized leakage and proper abstention on restricted facts).
- **Pre-Retrieval vs. Post-Retrieval Ablation:** Same simulated role run with `filter_mode="pre_retrieval"` vs `"post_retrieval"` to visually demonstrate `top_k` starvation when unauthorized chunks are dropped after vector/FTS retrieval rather than before/during candidate selection.

---

### Open Architectural Decisions (Must Resolve Before Moving to `Planned`)

1. **Corpus Scope — Option A (Single-Document Chunk/Section RBAC) vs. Option B (Multi-Document Collection RBAC):**
   - **Option A (Low Friction, Fits Current Architecture):** Tag chunks/sections within a single document with `allowed_roles` (via section/page rules, inline markers like `[ACL:hr]`, or a curated mixed-sensitivity demo handbook) and filter by `simulated_roles` at retrieval time. Keeps `RetrieveRequest(document_id, index_id)` and `ArenaStreamRequest` intact.
   - **Option B (Enterprise-Realistic, Large Refactor):** Introduce a `Collection` / multi-document index scope so one query searches across documents with distinct document-level ACLs (`Public`, `Engineering`, `HR`, `Finance`). Requires refactoring single-`document_id` contracts across DB, retrieval, Arena, and frontend.
2. **ACL Storage & Re-ACL Strategy:**
   - Dedicated `chunks.allowed_roles TEXT[]` with a GIN index (`&&` overlap predicate) vs. indexing `chunks.metadata_json` (`jsonb_path_ops`).
   - Decide whether ACL assignments participate in `DocumentIndex.config_hash` (immutable per index, requiring re-indexing on ACL rule edits) or act as mutable metadata attached to chunks.
3. **Filter Enforcement Modes:**
   - Lock `pre_retrieval` (enforced inside `_DENSE_ONLY_SQL`, `_SPARSE_ONLY_SQL`, `_HYBRID_RRF_SQL`) as the default whenever RBAC is enabled.
   - Decide whether to expose `post_retrieval` strictly as an explicit Arena ablation toggle to demonstrate `top_k` starvation and cutoff failures.
4. **Auth Boundary Separation (`SessionClaims.role` vs. `simulated_roles`):**
   - ChunkMe's Bearer JWT (`SessionClaims.role: demo | admin`) enforces **workspace/session isolation** (`is_demo=True OR session_id == current_session.session_id`).
   - Client-supplied `simulated_roles` must remain strictly a **sandboxed test persona** scoped inside documents/collections the caller's JWT already authorizes — never conflated with real authentication or privilege escalation.
5. **Parent-Child Hydration & Contextual Prefix Invariants:**
   - **Chunking boundaries:** A `parent` chunk must never merge paragraphs/sections with differing `allowed_roles`, and `Parent-Child` indexing must enforce ACL boundary splits.
   - **Hydration query:** `_fetch_parents()` must apply the same ACL predicate so a matched `public` child can never hydrate a restricted parent.
   - **Contextual prefixes:** Document-wide LLM summaries (`contextual_prefix`) risk leaking restricted themes into `public` chunks; must either be disabled on mixed-ACL documents or computed strictly within same-ACL segments.
6. **`pgvector` Selective Pre-Filtering Behavior:**
   - With `ix_chunks_embedding_hnsw`, selective filters (e.g., a role accessing 5–10% of chunks) can cause HNSW graph traversal (`ef_search=40`) to terminate with fewer than `candidate_k` — or zero — results.
   - Benchmark `pgvector >= 0.8` `SET LOCAL hnsw.iterative_scan = relaxed_order` on both local Postgres and Neon Postgres, plus evaluate exact-scan fallback thresholds for small single-document indexes.
7. **Telemetry, Near-Miss & Eval Contracts:**
   - Ensure zero unauthorized chunks ever enter `near_miss_chunks` or prompt context.
   - Decide whether `RetrievalTelemetry` surfaces filtered-out counts as a workbench-only diagnostic or omits them to avoid existence-oracle side channels.
   - Extend Batch Runner / `LLM-as-a-Judge` eval suites with explicit **leakage checks** (forbidden facts absent from response/citations) and **abstention checks** when all relevant chunks are filtered out.

---

### High-Risk Failure Modes & Required Mitigations

| Risk | Mechanism in ChunkMe | Required Mitigation |
| :--- | :--- | :--- |
| **Parent-Child Hydration Leakage** | `_fetch_parents()` fetches parent rows by `parent_chunk_id` without checking ACLs, exposing restricted sibling paragraphs. | Split parents along ACL boundaries during chunking **and** enforce the ACL predicate inside `_fetch_parents()`. |
| **`pgvector` HNSW Recall Collapse** | `ix_chunks_embedding_hnsw` filters during/after bounded graph traversal, returning `< candidate_k` or 0 hits under selective ACLs. | Enable/verify `hnsw.iterative_scan = relaxed_order` (`pgvector >= 0.8`) or exact-scan fallback below selective-row thresholds. |
| **Contextual Prefix / Header Leakage** | `contextual_prefix` or `section_path` summarizes restricted sections and gets prepended to `public` chunks. | Restrict `contextual_prefix` context to same-ACL text (or block document-wide summary injection on mixed-ACL indexes). |
| **Near-Miss & Telemetry Side Channels** | `near_miss_chunks` or `RetrievalTelemetry` exposes filtered chunks or candidate counts as an existence oracle. | Filter all candidate pools before populating `near_miss_chunks`; document any workbench-only redaction metrics explicitly. |
| **Simulated vs. Real Auth Confusion** | Test-only `simulated_roles` sent from UI gets mistaken for production RBAC or bypasses `session_id` / `is_demo` checks. | Keep `session_id` / `is_demo` authorization unconditional; validate `simulated_roles` only as a post-session-auth retrieval filter. |
| **Hallucination on 0-Hit Filtered Queries** | When RBAC drops every relevant chunk, the LLM answers from parametric memory instead of abstaining. | Enforce strict abstention prompting when filtered hits are empty/low-relevance and test via Batch Runner abstention probes. |

---

### Trade-Offs Summary

- **Advantages:**
  - Fits existing PostgreSQL CTE retrieval (`_DENSE_ONLY_SQL`, `_SPARSE_ONLY_SQL`, `_HYBRID_RRF_SQL`) and Arena `Pipeline Ablation` with zero new infrastructure dependencies.
  - Makes subtle enterprise RAG failure modes (post-retrieval `top_k` starvation, HNSW filter selectivity, parent-child leakage, abstention under denial) empirically observable and testable via Batch Runner + Judge evals.
  - Remains 100% opt-in (`acl_roles=None` preserves clean baseline runs).
- **Disadvantages:**
  - Single-document RBAC (Option A) is simpler to ship but less realistic than multi-document corpus search (Option B), which requires a broad cross-cutting refactor.
  - Every retrieval/inspection surface (hybrid SQL CTEs, `_fetch_parents`, future M10 Vector Map, M11 Query Generator, M15 Figures) must enforce the ACL filter uniformly — missing one surface breaks the security invariant.
  - Adds schema/config surface (`PipelineConfigDrawer`, `StrategyForm`, ACL labeling) and requires curated mixed-sensitivity demo data + ground-truth security test cases.
  - Static chunk role tags do not model dynamic enterprise ReBAC (group hierarchies, live external permission sync).

---

### Tentative Impact Surface (Subject to Decisions)
- **Database & Schemas:** Optional Alembic migration (`chunks.allowed_roles` + GIN index, optional `collections` table if Option B), `schemas/retrieval.py` (`simulated_roles`, `filter_mode`), `schemas/arena.py` (`SidePipelineConfig.retrieval_key()`).
- **Retrieval & Indexing:** `services/retrieval.py` (`_DENSE_ONLY_SQL`, `_SPARSE_ONLY_SQL`, `_HYBRID_RRF_SQL`, `_fetch_parents`, iterative scan setting), `services/chunkers/` (ACL boundary awareness), `services/arena.py` (Langfuse span metadata).
- **Frontend & Seed Data:** `frontend/src/api/types.ts`, `PipelineConfigDrawer.tsx`, `ArenaControls.tsx`, `RightTelemetryPane.tsx`, plus a curated mixed-sensitivity demo document in `scripts/seed_demo.py`.
- **Tests:** Unit & integration security suites verifying zero cross-role leakage across dense/sparse/hybrid/parent-child paths and pre- vs. post-retrieval `top_k` behavior.

---

### Exit Criteria to Move from `Needs Discussion` to `Planned`
- [ ] Decide **Option A** (single-doc chunk/section RBAC) vs. **Option B** (multi-doc corpus/collection RBAC).
- [ ] Lock ACL storage schema (`TEXT[]` + GIN vs. `JSONB`) and whether ACL rules affect `config_hash`.
- [ ] Confirm `pgvector` version & `hnsw.iterative_scan` support on local Docker Postgres and Neon Postgres.
- [ ] Lock parent-child splitting & `contextual_prefix` isolation rules for mixed-ACL documents.
- [ ] Approve exact File Tree, API/schema contracts, and Definition of Done in a finalized M17 plan before coding.
