# ADR-001 — `health_rag_v6/` is the base directory for the modular v5.1 release

- **Status:** Accepted (2026-05-28)
- **Deciders:** project owner, AI engineering assistant
- **Supersedes:** none
- **Superseded by:** none

## Context

The Health RAG project has accumulated several directories that look like
"versions" but mean different things:

| Directory | Reality |
|---|---|
| `health_rag_v3/` | Submodule-as-folder; legacy code lives outside (shared stack at `health_knowledge_system/`) |
| `health_rag_v4/` | Empty placeholder |
| `health_rag_v5/` | Frozen production monolith (5 files, ~2900 LOC) |
| `health_rag_v5_1/` | Test-lane clone of v5 with autonomous-collect additions; still flat |
| `health_rag_v6/` | Modular scaffold (orchestrator/adapters/services/models/tests) + 19 pytest tests; `/api/chat` returns 501 |

The user request was to deliver a **"v5.1"** release with:

1. modular architecture,
2. tested modules,
3. documented modules.

Two implementations were possible:

- **A.** Rename `health_rag_v6/` → `health_rag_v5_1/` (with `server_v6.py` → `server_v5_1.py`, env var renames, port renumber).
- **B.** Keep `health_rag_v6/` as the deployment directory, expose `application_version: "5.1.0"` as the public contract.

## Decision

We choose **B**: the modular release **lives in `health_rag_v6/`** and is
published as **`application_version: "5.1.0"`**.

The flat `health_rag_v5_1/` directory becomes legacy: only its Telegram bot
and `.env` (token `@health_m1_ecg_bot`) are reused in PR-F, the rest is
archived.

## Rationale

| Aspect | A (rename) | B (keep v6 dir) |
|---|---|---|
| File renames | `server_v6.py → server_v5_1.py`, `start_v6.sh → start_v5_1.sh` | none |
| Env var renames | `V6_PORT → V5_1_PORT` etc. | none |
| Existing docs (8 × `V6_*.md`) | rewrite all "v6" mentions | unchanged |
| Open GitHub PR #1 (`feat(v6): scaffold`) | obsolete by title, must close+reopen | merges cleanly |
| Git history | noisy `git mv` chain | clean |
| Refactor risk (~40 string replacements across the package) | medium | minimal |

Semantically nothing is lost: directory name is a deployment artefact;
`application_version` is the contract. CUTOVER.md will explicitly explain
the mapping to avoid confusion.

## Consequences

### Positive

- Zero rename work, zero breakage risk in PR-A.
- Existing PR #1 (`feat(v6): scaffold`) becomes baseline as-is.
- Existing v6 planning docs (`V6_ROADMAP.md`, `V5_MODULE_REUSE_AUDIT.md`, ...)
  stay valid without rewrite.
- The user gets `curl :8006/api/status | jq .application_version` →
  `"5.1.0"` — the promised semantic version.

### Negative / risks

- Visual confusion between the directory name (`health_rag_v6/`) and the
  semantic version (`5.1.0`). Mitigated by:
  - `docs/README.md` explicitly explaining the mapping.
  - `docs/CUTOVER.md` (PR-F) with examples.
  - `version.py` as the single source of truth.

### Neutral

- Future "v6.x" releases (deeper architectural changes — LangGraph,
  Microsoft GraphRAG, RAGAS, multi-agent) will live in **another** directory
  (e.g. `health_rag_v6_next/` or a fresh top-level package); they will not
  conflict because they bump `application_version` to `6.x.y`.

## Implementation notes

- `health_rag_v6/version.py` defines `APPLICATION_VERSION = "5.1.0"`.
- `health_rag_v6/__init__.py` re-exports as `__version__`.
- `server_v6.py` reads `APPLICATION_VERSION` and surfaces it in `/api/status`
  and `/api/health`.
- `app_core/config.py` (`Settings.application_version`) holds the same
  constant so other modules can use it without circular imports. The package
  is named ``app_core`` rather than ``core`` to avoid a name collision with
  ``health_knowledge_system/core`` (the shared knowledge stack uses
  ``from core.config import CHROMA_DIR`` unconditionally).

## Related

- Plan: `health_rag_v6/V5_1_AUDIT_AND_PLAN.md`
- Plan file: `.cursor/plans/v5.1_modular_architecture_*.plan.md`
- Historical: `V6_MIGRATION_STRATEGY.md`, `V5_MODULE_REUSE_AUDIT.md`
