# Experiment Goal: Index Figures v2 (Full Margin Captions Fix) Apples-to-Apples Re-Run

- **Date:** `2026-12-24`
- **Slug:** `include-figures-v2-captions`
- **Document:** `../src_docs/RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf` (54 pages, 12 numbered figures)
- **Baseline Control Experiment (v1):** [`2026-12-24-include-figures-pico-sdk`](../2026-12-24-include-figures-pico-sdk/conclusions.md) (report `/results/include-figures-pico-sdk`)
- **Models & Rerankers:** Identical to v1 (`qwen/qwen3.7-flash` generator & `llm_listwise` reranker, `deepseek/deepseek-v4.1-flash` judge, `openai/text-embedding-3-small` embeddings, `ms-marco-MiniLM-L-12-v2` FlashRank ONNX)

## 1. Motivation

In v1 (`2026-12-24-include-figures-pico-sdk`), `figure_extractor.py:_find_nearby_caption()` only searched above/below figure bounding boxes and matched only the first wrapped line of Raspberry Pi's left-margin caption column — truncating every caption to 2–3 words (e.g., `"Figure 12. Wiring two"`, losing `"UART0 TX to UART1 RX and UART0 RX to UART1 TX"`). As a result:
- `b2/q8` abstained (`F=1.0, R=0.1`) even with `FIG-49-1` delivered at `rank 2`.
- `FIG-12-1` (Figure 2, page 12) had `caption=None` and lost its caption priority slot to uncaptioned code rectangles.

This experiment re-runs the **exact same 20-question / 6-batch suite** after fixing `_find_nearby_caption()` to:
1. Support left/right side-margin captions.
2. Stitch vertically consecutive wrapped lines in the same column (preserving intra-word hyphens like `Pico-series`).
3. Reject bare inline prose references (e.g., `"Figure 1."`).
4. Normalize `line_h` by line count inside multi-line PyMuPDF seed blocks.

The old uploaded document and stale `figure_caption:v1:*` Redis keys are cleared before indexing so Vision captioning also receives the full, untruncated `nearby_caption`.

## 2. Falsifiable Success Criteria (vs. v1)

1. **Full Caption Extraction:** All `10` unique numbered figures (`Fig. 1, 2, 3, 5, 6, 7, 8, 9, 11, 12`) persist full untruncated captions, including `Figure 2` (p. 12) and full `UART0 TX to UART1 RX` text on `Figure 12` (p. 49).
2. **Fix `b2/q8` Regression:** Eliminate the `b2/q8` false abstention (`F=1.0, R=1.0, abs=False`) where `FIG-49-1` is already delivered at top ranks.
3. **Equal or Better Quality Across `b1`–`b5`:** Match or beat v1 `Recall@5` and `Answer Relevancy` on `b1` (`0.9083 / 0.880`), `b2` (`0.9750 / 0.885`), `b3` (`0.9083 / 0.885`), `b4`, and `b5`.
4. **Abstention Safety Preserved (`b6`):** Maintain `100%` (`10/10`) abstention pass rate on both `baseline` and `recursive_figures`.

## 3. Planned Batches & Budget

Identical 6 batches × 10 queries = `60` queries (`50` answerable + `10` abstention probes), `--max-usd 0.25`. Expected actual spend: **`~$0.02`** (plus `~$0.002` one-time Vision re-captioning).
