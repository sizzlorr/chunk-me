---
trigger: glob
globs: "frontend/**/*"
description: "Frontend stack, fetch/ReadableStream SSE client, and Pydantic schema parity rules for frontend/."
---

# Frontend Constraints

- **Stack:** `frontend/` with Vite + React 19 + TypeScript (`strict: true`) + Tailwind CSS v4 + Lucide Icons.
- **SSE Client:** Native `fetch()` + `ReadableStream` SSE parsing with `AbortController` (never `EventSource`).
- **Schema Parity:** Mirror backend Pydantic response models and the `ChunkingConfig` discriminated union strictly in `frontend/src/api/types.ts`.
- **Verification:** Ensure `cd frontend && npm run lint:boundaries && npm run build` passes cleanly after any frontend change.
