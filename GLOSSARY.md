# ChunkMe Glossary

Canonical domain vocabulary for ChunkMe. Keep this document free of implementation details, SQL schemas, and file paths.

## Language

**Document**:
An uploaded or pre-seeded file normalized into extracted text and structural page metadata for indexing and Arena evaluation.
_Avoid_: file (when referring to the domain entity), asset, upload

**Demo Document**:
A pre-seeded, read-only **Document** visible to every **Session** so ChunkMe works immediately on first load without uploads.
_Avoid_: sample file, public upload, default doc

**Session**:
An isolated user workspace identified by an authenticated bearer identity; owns private **Documents**, **Indexes**, **Arena Runs**, **Benchmark Reports**, and **Config Presets**.
_Avoid_: account, tenant, workspace cookie

**Index**:
A materialized set of **Chunks** built from one **Document** under a single **Strategy** and canonical **Config Hash**.
_Avoid_: collection, namespace, corpus, vector store

**Config Hash**:
A deterministic fingerprint of an **Index**'s complete chunking and ingestion configuration; uniquely pairs with a **Document** to guarantee reproducible reuse and prevent hidden pipeline drift.
_Avoid_: version id, fingerprint (unqualified), hash key

**Strategy**:
The chunking approach selected for an **Index** (for example, fixed-size, recursive, markdown/structure-aware, semantic, or parent-child).
_Avoid_: splitter mode, parser mode

**Baseline**:
The clean, default ingestion, chunking, and retrieval configuration with opt-in enhancements disabled; every **Document** and benchmark **Batch** remains testable against it as the control arm.
_Avoid_: legacy mode, raw mode, vanilla pipeline

**Chunk**:
A retrievable text segment belonging to an **Index**. Comes in three levels:
- **Standard Chunk**: Standalone searchable and deliverable segment.
- **Parent Chunk**: Broader context unit hydrated at answer time rather than directly retrieved by vector similarity.
- **Child Chunk**: Smaller searchable segment linked to a **Parent Chunk** for precise retrieval with expanded context.
_Avoid_: snippet, passage, node

**Arena Run**:
One single-turn evaluation of a user query across two **Sides** (either comparing two models, two **Indexes**, or an ablation of retrieval/pipeline options), capturing outputs, telemetry, and optional judge verdicts.
_Avoid_: chat turn, execution, job

**Side**:
One independent arm of an **Arena Run** (**Side A** or **Side B**), carrying its own model, **Index**, pipeline settings, latency/cost telemetry, and error isolation.
_Avoid_: lane, slot, column (when referring to domain evaluation arms)

**Batch**:
An ordered group of **Arena Runs** executed over a question set against a shared comparison hypothesis (typically **Baseline** vs. treatment).
_Avoid_: suite (unqualified), campaign

**Abstention Probe**:
An intentionally unanswerable question included in a benchmark question set to measure whether a **Side** properly refuses rather than hallucinating.
_Avoid_: negative query, trap question

**Near-Miss Chunk**:
A retrieved candidate **Chunk** ranked outside the final delivered cutoff (or demoted during reranking), surfaced to diagnose cutoff and reranker failures.
_Avoid_: dropped hit, rejected chunk

**Benchmark Report**:
A self-contained, persisted snapshot of **Batch** metrics, trial evidence, and grounded conclusions viewable on its own shareable report view.
_Avoid_: export, dashboard dump

**Config Preset**:
A reusable, document-agnostic saved bundle of chunking or pipeline settings that can be applied across **Documents** and **Sessions** (when marked public).
_Avoid_: template, profile (reserve "profiler" for ingestion analysis)

## Relationships

- A **Session** owns zero or more private **Documents**, **Arena Runs**, **Benchmark Reports**, and **Config Presets**; **Demo Documents** are shared read-only across every **Session**.
- A **Document** has zero or more **Indexes**, uniquely keyed by `(Document, Config Hash)`.
- An **Index** owns one or more **Chunks** (with **Child Chunks** optionally linked to a **Parent Chunk**).
- An **Arena Run** evaluates one query on a **Document** across **Side A** and **Side B**; a **Batch** groups related **Arena Runs** under a single comparison hypothesis.
- A **Benchmark Report** captures the distilled results and conclusions of one or more **Batches** alongside a declared **Baseline**.
