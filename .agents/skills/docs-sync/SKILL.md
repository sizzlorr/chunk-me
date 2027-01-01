---
name: docs-sync
description: >-
  Invoke explicitly (or automatically during ship Step 4) to audit code and
  config diffs against ChunkMe's living project documentation (README.md,
  docs/SPEC.md, docs/RAG_CONFIG_SPEC.md, docs/DEPLOYMENT.md, GLOSSARY.md,
  docs/ENGINEERING_CHALLENGES.md, docs/OUT_OF_SCOPE.md) and apply grounded,
  minimal updates without bloat or drift.
---

# Docs Sync (`chunk_me`)

Audits code and configuration changes against ChunkMe's living project documentation, reads only the docs whose trigger surfaces actually changed, and applies minimal, source-verified updates.

---

## Step 1 — Determine Audit Scope

Select the mode based on context:

1. **Feature-branch / `ship` mode (default when on `feat/*`):**
   ```bash
   git diff --name-only main...HEAD
   git status --porcelain
   ```
   Audit strictly the files changed on the active feature branch (plus uncommitted working-tree changes).

2. **Repo-audit mode (when invoked directly on `main` or with an explicit commit range):**
   - If the user passed a range (e.g., `<base>..HEAD`), run `git diff --name-only <base>..HEAD`.
   - Otherwise, check each living doc's last modification commit and diff forward:
     ```bash
     git log -1 --format=%h -- <doc>
     git diff --name-only <sha>..HEAD
     ```

---

## Step 2 — Route Changed Surfaces to Target Docs

Read **only** the docs whose trigger surface appears in the Step 1 diff:

| Changed Surface | Target Living Doc(s) | What to Sync |
| :--- | :--- | :--- |
| `src/chunk_me/schemas/{chunking,documents,presets,retrieval,arena,evals,query_generator}.py`, `src/chunk_me/core/model_catalog.py`, `src/chunk_me/services/llm/catalog.py`, `frontend/src/utils/pipelineConfig.ts`, `frontend/src/components/center-pane/pipeline-config/*`, `frontend/src/components/left-pane/strategy-form/*` | [docs/RAG_CONFIG_SPEC.md](../../../docs/RAG_CONFIG_SPEC.md) | Field names, types, ranges, defaults, Clean Baseline anchors, model catalog, UI labels, `config_hash` inclusion rules |
| `src/chunk_me/api/v1/*`, `src/chunk_me/agents/*`, `src/chunk_me/services/*`, `src/chunk_me/db/models.py`, `alembic/versions/*`, major user-facing `frontend/src/components/*` changes | [docs/SPEC.md](../../../docs/SPEC.md), [README.md](../../../README.md) | Milestone alignment header (`Milestones 1–N`), capabilities, endpoints, model list, architecture/stack table |
| `Dockerfile`, `docker-compose.yml`, `render.yaml`, `.env.example`, `.env.prod.example`, `scripts/entrypoint.sh`, `src/chunk_me/core/config.py`, `src/chunk_me/lifespan.py` | [docs/DEPLOYMENT.md](../../../docs/DEPLOYMENT.md), [README.md](../../../README.md) | Env vars, defaults/validation bounds, ports, Neon/Upstash/Cloud Run/Render settings, health checks |
| New domain entities or renamed canonical terms | [GLOSSARY.md](../../../GLOSSARY.md) | Canonical definitions and `_Avoid_` list (keep strictly free of SQL schemas and file paths) |
| Permanently rejected architecture/product decision *(explicitly confirmed by user)* | [docs/OUT_OF_SCOPE.md](../../../docs/OUT_OF_SCOPE.md) | Concise decision + rationale (never add speculative rejections) |
| Major production bug, RAG failure mode, or DB/async race post-mortem | [docs/ENGINEERING_CHALLENGES.md](../../../docs/ENGINEERING_CHALLENGES.md) | 5-part post-mortem: `Context`, `Symptom`, `Root Cause`, `Solution`, `Verification / Impact` (skip routine features) |
| `.agents/hooks*`, `.agents/rules/*`, `.agents/skills/*`, `scripts/agent_metrics*.py` | [README.md](../../../README.md) *(only if user-facing workflows/CLI changed)* | Concise CLI/workflow pointer only — never bloat `AGENTS.md` (must stay strictly `< 3000` bytes) |

If no trigger surface matches a doc, skip reading and editing it.

---

## Step 3 — Grounding & Anti-Bloat Rules

- **Verify every fact in source code first:** Every field name, default, constraint range, route path, env var, model ID, or milestone count must be confirmed directly from the code before editing documentation.
- **Skip cleanly on no drift:** Never make cosmetic rewording edits just to touch a file; record `NO_DOC_DRIFT` instead.
- **Canonical vocabulary & secret safety:** Use terms from [GLOSSARY.md](../../../GLOSSARY.md). Never read `.env` or print secret values — reference `.env.example` / `.env.prod.example` only.
- **No overlap with bookkeeping skills:** Leave `docs/DEV_LOG.md` to `ship` Step 4 and `docs/PLAN.md` milestone registration/status updates to `plan-milestone` / `ship` Step 4.
- **Opt-in boundary for decision/post-mortem logs:** Keep `docs/OUT_OF_SCOPE.md` and `docs/ENGINEERING_CHALLENGES.md` strictly evidence-triggered. When running standalone and proposing a new rejected decision or post-mortem, confirm with the user unless explicitly requested.

---

## Step 4 — Verify & Report

1. Confirm every relative Markdown link added or modified resolves to an existing repository path.
2. If `AGENTS.md` was touched (normally avoid), verify `wc -c AGENTS.md` stays strictly `< 3000`.
3. Output a concise report with:
   - **Scope Audited:** branch name or commit range + matched trigger surfaces
   - **Updated Docs:** file links with 1-line summaries grounded in the source files checked
   - **No Drift / Skipped Docs:** unaffected docs or explicit `NO_DOC_DRIFT`
