---
name: rag-design
description: >-
  Invoke only when explicitly requested by the user. Designs a reproducible,
  Baseline-First ChunkMe RAG benchmark experiment: aligns on hypothesis and
  baseline control, optionally runs low-cost retrieval-only probes, scaffolds
  experiments/<YYYY-MM-DD>-<slug>/ (goal.md, questions.json, configs.json), and
  runs offline validate + dry-run cost estimates before halting for user
  approval.
---

# RAG Experiment Design (`chunk_me`)

Turns an ad-hoc RAG idea into a reproducible, git-tracked, Baseline-First experiment folder under `experiments/<YYYY-MM-DD>-<slug>/` without spending full Arena generation/judge budget prematurely.

---

## Workflow Rules

- **Baseline-First Invariant:** Compare every batch against an explicit clean **Baseline** (`is_baseline: true`, `"baseline"` in `label`, or `baseline_index`) per [AGENTS.md](../../../AGENTS.md) and [GLOSSARY.md](../../../GLOSSARY.md); keep all opt-in enhancements off in the control arm.
- **No Unapproved Generation Spend:** Never run `scripts/rag_bench.py run` during `rag-design`. Only optional low-cost `retrieve` probes, `suggest-questions`, and offline `validate` / `dry-run` are permitted before user sign-off.
- **Git Hygiene:** Keep `goal.md`, `questions.json`, and `configs.json` clean and git-trackable; `*.pdf`, `runs/`, and `.state.json` are gitignored.

---

## Step 1 — Align on Hypothesis, Corpus & Baseline

Clarify and agree with the user on:
1. **Target Document:** Existing demo/session `document_id` or local `.pdf`/`.md`/`.txt` path.
2. **Hypothesis & Treatment Variable:** What single variable or pipeline axis is being isolated (`strategy_comparison`, `ablation`, or `model_comparison`) and what metric improvement defines success.
3. **Clean Baseline Control:** Exact baseline `ChunkingConfig` and `SidePipelineConfig` (default clean ingestion/retrieval settings unless explicitly testing a higher-tier baseline).

---

## Step 2 — Optional Low-Cost Retrieval Probes

If you need to inspect document anatomy or test whether a retrieval hypothesis is worth benchmarking:
- Run `retrieve` against an existing or candidate index (zero LLM generation/judge cost):
  ```bash
  uv run python scripts/rag_bench.py retrieve experiments/<date>-<slug> \
    --index baseline \
    --query "Your probe query" \
    --top-k 5
  ```
- Inspect returned `chunks`, `near_miss_chunks`, `raw_rank` vs `final_rank`, and `telemetry`.

---

## Step 3 — Scaffold `experiments/<YYYY-MM-DD>-<slug>/`

Create the experiment directory and author:

1. **`goal.md`:**
   - Experiment title, date, slug, and target document metadata.
   - Explicit hypothesis and falsifiable success criteria.
   - Baseline-First control declaration and isolated treatment variables.
   - Planned batches and budget expectation.

2. **`configs.json` (`ExperimentConfig`):**
   - `schema_version: 1`
   - `shared`: `slug` (URL-safe `^[a-z0-9][a-z0-9-]{2,79}$`), `title`, `document` (`path` and/or `document_id`), named `indexes` map (`ChunkingConfig`), `baseline_index`, `model`, optional `judge_model`, `run_eval: true`, and `pipeline_defaults` (`SidePipelineConfig`).
   - `batches`: ordered A/B comparisons (`id`, `label`, `mode`, `side_a`, `side_b`, optional `question_ids`), each explicitly marking a baseline side.

3. **`questions.json` (Hybrid Question Set):**
   - Combine **targeted** questions (authored from known document failure modes/sections, ideally with `expected_pages` and/or `expected_facts` for deterministic `Recall@K` and `Hit@K`) and optionally **suggested** questions seeded via:
     ```bash
     uv run python scripts/rag_bench.py suggest-questions experiments/<date>-<slug>
     ```
   - Include at least 1–2 `abstention_probe` questions (`"expect_abstention": true`) so unanswerable hallucinations are measured separately from answerable queries.

---

## Step 4 — Offline Validation & Dry-Run Estimate

Run both offline checks (zero API spend) and fix any schema, Baseline-First, or cross-reference errors:
```bash
uv run python scripts/rag_bench.py validate experiments/<date>-<slug>
uv run python scripts/rag_bench.py dry-run experiments/<date>-<slug>
```

---

## Step 5 — Stop for User Review

Present a concise review package and **stop** before running any Arena queries:
- Links to `goal.md`, `configs.json`, and `questions.json`.
- Summary of `validate` output (including any `baseline_warnings`).
- `dry-run` query counts, required indexes, estimated USD spend range, and wall-clock time.
- Next step: ask the user to review/edit the experiment files and confirm a `--max-usd` cap before invoking `rag-run`.
