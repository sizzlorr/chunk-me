# Engineering Challenges & Production Post-Mortems

A living engineering log of real-world RAG failure modes, production bugs, and architectural trade-offs encountered while building **ChunkMe**.

### Entry Template
Each case follows a 5-part post-mortem structure:
1. **Context** — System components, data shape, and test/production conditions.
2. **Symptom** — User-visible or retrieval/evaluation failure observed.
3. **Root Cause** — Underlying mechanism verified in code and telemetry.
4. **Solution** — Targeted engineering changes across the pipeline.
5. **Verification / Impact** — Regression tests, static checks, and operational impact.

---

## Case #1: PDF Layout-Inferred Markdown Headers, Orphan Header Chunks & Profiler Strategy Skew

### Context
During live Model Arena testing on a multi-page PDF resume (`Ihor Vedmedenko - CV_P.pdf`), the ingestion pipeline converted PDF layout to Markdown via `pymupdf4llm`, analyzed structural metrics in `DocumentStructureAnalyzer`, selected a chunking strategy through the LangGraph `ProfilerAgent`, and indexed chunks for Hybrid Retrieval (dense `gemini-embedding-001` + PostgreSQL sparse FTS fused via RRF + local FlashRank reranking).

### Symptom
When querying the resume for commercial work history:
- Side runs using the Profiler-recommended `markdown` strategy returned incomplete or missing career details (missing earlier roles such as `Hotelfriend / STUDY.UA` or diluting `Trinetix` context).
- Side runs on the exact same PDF using `semantic` chunking separated individual job entries cleanly and answered accurately.

### Root Cause
Inspection of the parser, chunker, and profiler revealed three compounding failure modes:
1. **PDF-to-Markdown heading fidelity loss (`pymupdf4llm`):** Top-level section headings (`## Commercial Work Experience`) were converted into ATX headers, while bold sub-headings inside the section (`**Trinetix - Full-Stack Software Engineer**`, `**Earlier Experience ... (Hotelfriend, STUDY.UA)**`) remained plain bold text without `###`.
2. **Orphan header-only chunks & uncontextualized sub-splits (`../src/chunk_me/services/chunkers/markdown.py`):**
   - With `strip_headers=False`, an ATX header followed immediately by another ATX header or a page boundary emitted a ~3-token standalone chunk (`"## Commercial Work Experience"`). In hybrid retrieval, short exact lexical matches receive disproportionately high sparse (`ts_rank_cd`) and cosine scores, crowding out actual body chunks in top-$k$ / RRF.
   - When an oversized section exceeded `max_chunk_size`, `MarkdownHeaderChunker` called `split_text_recursive_with_offsets` with `chunk_overlap=0` and no section breadcrumb on sub-chunks `2..N`, severing later job entries from their section heading.
3. **PDF synthetic-header blindness in the Profiler (`../src/chunk_me/services/analyzer.py`, `src/chunk_me/agents/profiler.py`):**
   - `DocumentStructureAnalyzer` and `_PROFILER_SYSTEM_PROMPT` treated `pymupdf4llm`-inferred ATX headers identically to native `.md` documents, lacking any signal for standalone bold sub-headings (`bold_subheading_count`) or heavily skewed section token lengths (`max_section_tokens`).

### Solution
1. **Hardened `MarkdownHeaderChunker` ([src/chunk_me/services/chunkers/markdown.py](../src/chunk_me/services/chunkers/markdown.py)):**
   - Added `section_has_body` and `pending_header_lines` tracking so empty parent/ancestor headers merge forward into their first non-empty child section (preserving `Parent > Child` `section_path`), while empty sibling/trailing orphan headers produce zero standalone header-only chunks.
   - Updated oversized section sub-splitting to preserve bounded overlap (`min(64, max_chunk_size // 8)`) and prepend compact `[section_path]` breadcrumbs onto continuation chunks `2..N` while respecting the `max_chunk_size` token ceiling.
2. **Added PDF Structure-Skew Telemetry ([src/chunk_me/schemas/profiler.py](../src/chunk_me/schemas/profiler.py), [src/chunk_me/services/analyzer.py](../src/chunk_me/services/analyzer.py), [frontend/src/api/types.ts](../frontend/src/api/types.ts)):**
   - Extended `DocumentFeatures` with `bold_subheading_count` (standalone `**Title**` lines outside code fences, tables, and lists) and `max_section_tokens` (largest ATX-delimited section).
   - Updated `DocumentStructureAnalyzer.recommend_heuristic()` so PDFs with `bold_subheading_count >= 3` or skewed `max_section_tokens > 800` route to `SemanticConfig` instead of `MarkdownConfig`, while native `.md` files and cleanly structured PDFs retain `MarkdownConfig`.
3. **Calibrated Profiler Agent Prompt ([src/chunk_me/agents/profiler.py](../src/chunk_me/agents/profiler.py)):**
   - Updated `_PROFILER_SYSTEM_PROMPT` to warn the LLM that `detected_format == 'pdf'` ATX headers are layout-inferred and to prefer `'semantic'` when `bold_subheading_count >= 3` or `max_section_tokens > 800`.

### Verification / Impact
- Added targeted regression tests in [tests/unit/test_chunkers.py](../tests/unit/test_chunkers.py) (`test_markdown_chunker_eliminates_orphan_headers_and_preserves_hierarchy`, `test_markdown_chunker_oversized_section_adds_overlap_and_breadcrumbs`) and [tests/unit/test_analyzer.py](../tests/unit/test_analyzer.py) (`test_analyzer_detects_pdf_bold_subheadings_and_recommends_semantic`).
- Verified full backend/frontend suite (`ruff check`, `ruff format --check`, `mypy --strict`, `pytest`, `npm run build`).
- **Operational Note:** Existing PDF documents already stored in PostgreSQL should be re-indexed to regenerate chunks without orphan headers and evaluate the updated Profiler recommendation.
