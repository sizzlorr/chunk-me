# Experiment Design Log — `2026-12-18-dot-leaders-tables`

This log records every step taken during the `rag-design` phase for `experiments/2026-12-18-dot-leaders-tables/` before spending Arena generation or LLM-judge budget.

---

## Step 1 — Empirical PDF Anatomy & Preprocessor Audit

Inspected `data-tests/tests-src/US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` directly through ChunkMe's `DocumentParser`, `count_dot_leader_stats`, `normalize_dot_leaders`, `compress_markdown_tables`, and chunkers:

- **Document Size & Structure:** `39` pages, `169,910` raw characters (`165,408` spatially cleaned chars, `63` header/footer blocks stripped), **32 Markdown pipe tables** detected by `pymupdf4llm`.
- **Dot-Leader Prevalence:** `816` lines contain dot-leader runs (`. . . .` / `....`), accounting for **25.19% of all raw characters**.
- **Built-in Clean-Prose vs. Heavy-Table Split:**
  - `0%` dot leaders on narrative/FAQ pages: Pages `1–3` (summary prose) and `6–10` (FAQs & Technical Note).
  - Heavy dot-leader concentration on table pages (`4–5` and `11–39`), peaking at:
    - **Page 5** (Summary Table B): `37` lines, **56.5%** char ratio
    - **Page 16** (Table A-5): `47` lines, **52.7%** char ratio
    - **Page 32** (Table B-2): `22` lines, **48.0%** char ratio (unspaced solid dots)
    - **Page 17** (Table A-6): `29` lines, **44.0%** char ratio
    - **Page 4** (Summary Table A): `35` lines, **39.3%** char ratio
- **Parser Quirk Observed:** `pymupdf4llm` occasionally splits the final two dots into the first numeric cell (`..<br>41`), which `_DOT_LEADER_RUN_RE` (`{4,}`) intentionally preserves. Running `normalize_dot_leaders` reduces `count_dot_leader_stats` from `(816, 0.2519)` to `(0, 0.0)` and removes `28,776` characters (`16.9%` raw char reduction).
- **Measured Chunk & Token Footprint (`cl100k_base`):**

| Index Config | Total Drafts | Embeddable Chunks | Total Embed Tokens | Table-Page Tokens |
|---|---:|---:|---:|---:|
| `baseline` (`recursive 512/64`, raw) | 141 | 141 | 67,068 | 60,601 |
| `recursive_norm` (`normalize_dot_leaders=true`) | 125 (`-11.3%`) | 125 | 60,090 (`-10.4%`) | 53,347 (`-12.0%`) |
| `recursive_norm_kv` (`+ table_format="key_value"`) | 226 | 226 | 89,766 (`+33.8%`) | 83,404 |

---

## Step 2 — Strategy Alignment & Hypotheses

Agreed with user on the following experiment scope:
1. **Batches (`1–3`):**
   - `b1-dot-norm` (**H1**): `baseline` vs `recursive_norm` (FlashRank ON) — isolates dot-leader removal + tighter chunk packing.
   - `b2-dot-norm-no-rerank` (**H2**): `baseline` vs `recursive_norm` (`use_reranker=false`) — isolates raw hybrid RRF/embedding gains from FlashRank `512`-token WordPiece truncation.
   - `b3-dot-norm-kv` (**H3**): `baseline` vs `recursive_norm_kv` — tests whether KV serialization + page-split table stitching resolves lost column headers in long BLS tables.
2. **Models (OpenRouter):** `openai/gpt-4.1-mini` for both `shared.model` and `shared.judge_model`.
3. **Directory Convention:** Dated `rag-design` folder `experiments/2026-12-18-dot-leaders-tables/` (leaving `experiments/dots-in-tables/` untouched).
4. **Pre-Run Verification:** Run offline `validate` + `dry-run` + zero-generation-cost `retrieve` probes before seeking `--max-usd` approval.

---

## Step 3 — Operational Adjustment: Embedding Provider Switch (`gemini` -> `openrouter`)

- **Initial Check:** Initially scaffolded with `"embedding_provider": "gemini"` (`gemini-embedding-001`, 768 dims).
- **Quota Failure Observed:** During the first retrieval probe (`baseline`), indexing the `67,068`-token PDF hit Gemini Free Tier's `30,000 tokens/minute` limit (`429 RESOURCE_EXHAUSTED: EmbedContentTokensPerMinutePerProjectPerModel-FreeTier, retryDelay: 57s`), failing index creation after `2m32s`.
- **Resolution:** Switched `"embedding_provider": "openrouter"` (`openai/text-embedding-3-small`, 768 dims) identically across all three indexes (`baseline`, `recursive_norm`, `recursive_norm_kv`) in `configs.json` and `goal.md`. This honors the user's OpenRouter preference, maintains a clean Baseline-First shared embedding space, avoids TPM throttling, and triggers zero `baseline_warnings`.

---

## Step 4 — Scaffolded Experiment Artifacts

Created in `experiments/2026-12-18-dot-leaders-tables/`:
1. `configs.json` — `ExperimentConfig` (`schema_version: 1`, `slug: "dot-leaders-tables"`, 3 indexes, 3 `strategy_comparison` batches, `Baseline-First` control explicitly marked).
2. `goal.md` — Hypotheses H1–H3, control/treatment matrix, falsifiable success criteria, and budget execution plan.
3. `questions.json` — 16 verified questions across 6 strata with exact `expected_pages` and `expected_facts` pulled from `DocumentParser` output:
   - `q1`–`q4`: Heavy dot-leader single-cell lookups (Pages `4`, `5`, `16`, `32`).
   - `q5`–`q7`: Deep-table / mid-split tail rows (Page `16` bottom, Page `28` bottom, Page `30` continued).
   - `q8`–`q10`: Prose-vs-table distractors (Pages `5`, `32`, `30` vs narrative Pages `1–3`).
   - `q11`–`q12`: Multi-row & cross-table numerical synthesis (Pages `4`, `5`, `32`).
   - `q13`–`q14`: Clean-prose negative controls (`0%` dot leaders: Page `6` FAQ #4, Page `8` Technical Note).
   - `q15`–`q16`: `abstention_probe` (`expect_abstention: true` — Dec 2026 figures & California state data).

---

## Step 5 — Offline `validate` & `dry-run` Results (`$0` Spend)

Commands executed:
```bash
uv run python scripts/rag_bench.py validate experiments/2026-12-18-dot-leaders-tables
uv run python scripts/rag_bench.py dry-run experiments/2026-12-18-dot-leaders-tables
```

Results:
- **`validate`:** `VALID` (`3` indexes, `16` questions, `3` batches × `16` queries = `48` total queries).
- **`baseline_warnings`:** `[]` (zero warnings).
- **`dry-run` Estimate:**
  - Total queries: `48` (`42` answerable, `6` abstention)
  - Required indexes: `["baseline", "recursive_norm", "recursive_norm_kv"]`
  - Estimated USD spend: **`$0.2112` – `$0.5030`** (`$0.0704` – `$0.1677` per batch)
  - Estimated wall-clock time: **`192s` – `720s`** (`3.2` – `12.0` minutes)

---

## Step 6 — Zero-Generation-Cost Retrieval Probes (`q2`, `q5`, `q8`)

Executed 12 `scripts/rag_bench.py retrieve` probes (`--top-k 5`) across `b1-dot-norm` (FlashRank `ms-marco-MiniLM-L-12-v2` ON) and `b2-dot-norm-no-rerank` (FlashRank OFF) after sequentially indexing `baseline` (`d8adb616-6fb9-48e2-800f-545c2c08c2c1`) and `recursive_norm` (`b9befcab-3209-4c1a-a91a-009840ce5a34`) on uploaded document `8df344c3-4c0b-420a-b7a3-cf594eb873de`:

| Query (Target Page) | Batch | Side | Hit@5 | Recall@5 | Target Page Rank(s) (`final` / `raw`) | Exact Fact Hits in Top-5 | Context Tokens |
|---|---|---|---:|---:|---|---|---:|
| `q2` (`P5`, temp help) | `b1-dot-norm` (FR ON) | A (`baseline`) | `True` | `0.25` | `r2 (raw=5, P5)` *(bottom footnote chunk)* | `0 / 3` | `2434` |
| `q2` (`P5`, temp help) | `b1-dot-norm` (FR ON) | B (`norm`) | `True` | `0.25` | `r5 (raw=6, P5)` *(diffusion index chunk)* | `0 / 3` | `2406` |
| `q2` (`P5`, temp help) | `b2-no-rerank` (FR OFF) | A (`baseline`) | `True` | `0.25` | `r5 (raw=5, P5)` | `0 / 3` *(1 in near-miss)* | `2402` |
| `q2` (`P5`, temp help) | `b2-no-rerank` (FR OFF) | B (`norm`) | `False` | `0.00` | `— (near-miss r6, raw=6, P5)` | `0 / 3` *(1 in near-miss)* | `2455` |
| `q5` (`P16`, nonveterans tail) | `b1-dot-norm` (FR ON) | A (`baseline`) | `True` | `0.50` | `r2 (raw=4, P16)` *(top header chunk only)* | `1 / 3` (`3.7` only) | `2426` |
| `q5` (`P16`, nonveterans tail) | `b1-dot-norm` (FR ON) | B (`norm`) | `True` | **`1.00`** | **`r3 (raw=18, P16)`** *(exact `NONVETERANS` chunk)* | **`3 / 3`** (`3.7`, `5,864`, `nonveterans`) | `2323` |
| `q5` (`P16`, nonveterans tail) | `b2-no-rerank` (FR OFF) | A (`baseline`) | `True` | `0.50` | `r4 (raw=4, P16)` *(top header chunk only)* | `1 / 3` (`3.7` only) | `2457` |
| `q5` (`P16`, nonveterans tail) | `b2-no-rerank` (FR OFF) | B (`norm`) | `True` | `0.25` | `—` *(page miss; `3.7` incidental)* | `1 / 3` (`3.7` only) | `2471` |
| `q8` (`P5`, retail trade) | `b1-dot-norm` (FR ON) | A (`baseline`) | `False` | `0.00` | `— (near-miss r6, raw=8, P5)` | `0 / 4` | `2460` |
| `q8` (`P5`, retail trade) | `b1-dot-norm` (FR ON) | B (`norm`) | `True` | `0.20` | `— (near-miss r6, raw=8, P5)` | `1 / 4` (`1.6` incidental) | `2427` |
| `q8` (`P5`, retail trade) | `b2-no-rerank` (FR OFF) | A (`baseline`) | `True` | `0.20` | `— (near-miss r8, raw=8, P5)` | `1 / 4` (`1.6` incidental) | `2428` |
| `q8` (`P5`, retail trade) | `b2-no-rerank` (FR OFF) | B (`norm`) | `False` | `0.00` | `— (near-miss r8, raw=8, P5)` | `0 / 4` | `2455` |

### Early Probe Takeaways
1. **Strong H1 + H2 Signal on `q5` (`NONVETERANS` tail row, Page 16):** With dot leaders intact (`baseline`), the bottom `NONVETERANS` chunk failed to surface in top-5 under either RRF or FlashRank (`Recall@5 = 0.50`, missing `5,864` and `nonveterans`). After `normalize_dot_leaders=true`, FlashRank promoted the exact `NONVETERANS` chunk from `raw_rank=18` to **`final_rank=3`** (`Recall@5 = 1.00`, `-103` context tokens) — whereas disabling FlashRank (`b2`) dropped `Recall@5` back to `0.25`, confirming the interaction between dot-leader removal and cross-encoder scoring.
2. **Strong Motivation for H3 (`b3-dot-norm-kv`) on `q2` and `q8` (Summary Table B, Page 5):** Both `baseline` and `recursive_norm` missed the mid-table `Temporary help services` (`q2`) and `Retail trade` (`q8`) rows on Page 5 in top-5, retrieving narrative distractors (`Pages 1–3, 9`) or adjacent establishment tables (`Pages 33, 35, 36`) instead. Because raw Markdown splitting detaches mid-table rows from `Summary table B` headers, `b3-dot-norm-kv` (`table_format="key_value"`) is well-positioned to test whether row-level header preservation solves `q2`/`q8`.

---

## Step 7 — Next Action (Pending User Approval)

No Arena generation or LLM-judge calls have been run. Once you have reviewed `goal.md`, `configs.json`, and `questions.json` and confirmed a `--max-usd` cap (recommended `--max-usd 1.00` to cover the `$0.21–$0.50` estimate comfortably), run via `rag-run`:

```bash
uv run python scripts/rag_bench.py run experiments/2026-12-18-dot-leaders-tables \
  --max-usd 1.00 \
  --delay 1.0
```
