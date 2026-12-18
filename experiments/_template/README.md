# RAG Benchmark Experiment Template

Copy this folder to create a new reproducible, Baseline-First RAG benchmark under `experiments/`:

```bash
cp -r experiments/_template experiments/2026-12-18-my-experiment
```

## 1. Prepare Your Experiment Files
1. Put your test file (`.pdf`, `.md`, or `.txt`) into `experiments/2026-12-18-my-experiment/document.pdf` (all `experiments/**/*.pdf` are gitignored automatically) **or** set `"document": { "document_id": "<uuid>" }` in `configs.json`.
2. Update `shared.slug`, `shared.title`, `shared.document`, `shared.indexes`, and `batches` in `configs.json`.
3. Replace the placeholder queries in `questions.json` with real questions for your document (keep at least 1–2 `abstention_probe` questions with `"expect_abstention": true`), and update `goal.md`.

## 2. Run via CLI (`scripts/rag_bench.py`)
Ensure the ChunkMe backend is running (default `http://localhost:8000`) and `.env` contains `ADMIN_PASSCODE` or `DEMO_PASSCODE` (or pass `--passcode`).

```bash
# 1. Offline validation & cost/time estimate ($0 spend)
uv run python scripts/rag_bench.py validate experiments/2026-12-18-my-experiment
uv run python scripts/rag_bench.py dry-run experiments/2026-12-18-my-experiment

# 2. (Optional) Seed 5 AI-suggested questions into questions.json
uv run python scripts/rag_bench.py suggest-questions experiments/2026-12-18-my-experiment

# 3. (Optional) Low-cost retrieval-only probe (no LLM generation/judge cost)
uv run python scripts/rag_bench.py retrieve experiments/2026-12-18-my-experiment \
  --index baseline \
  --question-id q1 \
  --top-k 5

# 4. Execute full Arena batches with budget cap & per-query checkpoints
uv run python scripts/rag_bench.py run experiments/2026-12-18-my-experiment \
  --max-usd 1.50 \
  --delay 1.0

# 5. Distill offline summary into runs/analysis_summary.json
uv run python scripts/rag_bench.py analyze experiments/2026-12-18-my-experiment

# 6. After updating conclusions.md, publish report to /results/<slug>
uv run python scripts/rag_bench.py publish experiments/2026-12-18-my-experiment
```
