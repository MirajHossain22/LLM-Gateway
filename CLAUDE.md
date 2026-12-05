# Agent rules for this repository

Read `MASTER_PROMPT.md` (full rules and milestones), `docs/PROJECT_PLAN.md` and `docs/ARCHITECTURE.md` before changing code.

## Non-negotiable
- Never invent API fields, model IDs, prices, package versions or command output. Verify in official docs / installed source, or write `TODO(verify)` and tell the user.
- Every "it passes / it works" claim needs real command output from this session.
- Read a file before editing it. Minimal diffs. No unrelated refactors, renames or reformatting.
- Ask before adding a dependency. Do not weaken tests to make them pass.
- One milestone at a time; stop and report after each; no stretch goals unless the user names one.
- Never print, log or commit secrets. Config holds env var names only. `.env` stays git-ignored.

## Invariants
- OpenAI-compatible public API and OpenAI-shaped errors.
- Router policy: 5xx/timeout retry then fail over; 429 fail over immediately; 401/403/404 fail over; 400/413/422 go back to the client and never trip the breaker.
- Streaming fails over only before the first chunk.
- Prometheus labels stay bounded.

## Commands
`make install` | `make test` (pytest) | `ruff check .` | `make run` (memory store) | `make up` (docker compose) | `make demo` | `make load`

## Git
Branch `feat/m<N>-<slug>`, small Conventional Commits, no force-push, do not merge.
