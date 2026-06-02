# ADR-005: Editor pipeline with citation guard and sufficiency-aware refusal

- **Status:** Accepted
- **Date:** 2026-05-28
- **PR:** PR-D (editor + validation)
- **Related:** ADR-003 (single retrieval_service), ADR-004 (planner + collect)

## Context

The v5.1 release needs a reliable text editor (`improve_text` in v5.1
`agent_tools.py`) that the planner can chain after `query_rag`. Two
quality risks must be addressed:

1. **Citation loss.** A RAG answer carries `[N]` numeric references that
   are pinned to the retrieved sources in `services.retrieval_service`
   (PR-B). Free-form LLM rewrites routinely drop these markers,
   producing prose that *looks* authoritative but lost its provenance.
2. **Silent refusal smoothing.** When retrieval falls below the
   sufficiency gate, `retrieval_service` returns a deterministic refusal
   message ("Недостаточно данных…"). An unconstrained editor will
   happily rewrite the refusal into confident-sounding text without
   knowing the underlying retrieval failed.

We also keep the LLM choice abstracted: `improve_text` must work
identically whether the backend is local (Ollama) or cloud (DeepSeek),
mirroring `retrieval_service` via `adapters.llm_adapter`.

## Decision

### 1. Two prompts, one entry point

- `prompts/editor.py` exposes `PROMPT_EDITOR` (verbatim from v5.1) and
  a new `PROMPT_EDITOR_STRICT_CITATIONS`. The strict variant carries
  hard, numbered constraints against deleting / inventing /
  renumbering `[N]`.
- `services/editor_service.improve_text` chooses the variant
  automatically: strict whenever the input contains `[N]` *and*
  `citation_guard=True` (the default), default variant otherwise.

### 2. Validation service

- A new module `services/validation_service.py` provides
  `extract_citations`, `build_citation_diff`,
  `validate_citations_preserved`, `has_citations`, and
  `detect_sufficiency_refusal`. The module is regex-only and free of
  external dependencies so it can be reused by PR-E (publish) and any
  future agent that needs citation accounting.
- Citations are matched with `\[(\d+)\]`. Repeated `[2]` references
  collapse to a single set element — the guard is about presence /
  absence, not exact frequency.

### 3. Editor service contract

- `improve_text` returns a typed `models.edit_result.EditResult` with
  `accepted` (bool), `reason` (stable code), `citation_diff`,
  `warnings`, `prompt_mode`, and elapsed timing.
- On guard failure, the **original text is returned untouched** and
  `accepted=False`. The planner LLM (and any HTTP caller) can branch on
  `reason` (`citations_dropped` / `citations_invented` /
  `retrieval_insufficient` / `empty_llm_response` / `llm_error`) without
  parsing prose.
- Sufficiency refusal is detected before the LLM is called — there is
  no point spending tokens to rewrite a refusal block.

### 4. Tool surface

- `orchestrator/tool_defs.py` advertises `improve_text` with parameters
  `text`, `instructions`, `model`, `citation_guard`,
  `allow_added_citations`.
- `orchestrator/tool_registry.py` dispatches to
  `services.editor_service.improve_text` and maps the
  `EditResult.reason` into a stable `error_code` (`edit_*`).

## Consequences

- **RAG → improve_text → save_draft** (PR-E) is now safe: the editor
  cannot silently break the chain of evidence.
- The planner LLM has a clear failure signal (`edit_citations_dropped`)
  and can retry with a clearer instruction without needing string
  matching.
- Editor latency picks up validation overhead (microseconds — pure
  regex), which is negligible compared to the LLM call.
- v5.1 parity test will compare `improve_text` outputs against v5.1
  results; for instructions that *do* drop citations, the new behaviour
  is intentionally different and treated as an *improvement* in the
  parity report.

## Alternatives considered

- **Pre-image diffing only (no strict prompt).** Rejected: the validator
  alone is too late — the LLM still wastes tokens. Putting the rules in
  the system prompt prevents most failures before they happen.
- **Repair pass (retry on guard fail).** Deferred to a future iteration;
  PR-D returns the original text and lets the planner decide whether to
  retry. This keeps the failure surface deterministic for tests.
- **Mandatory bibliography block reconciliation.** Out of scope for PR-D;
  PR-E will add YAML-front-matter provenance, but the editor stays
  agnostic of the bibliography format.

## Test coverage

- `tests/test_validation.py` — regex extraction, diff arithmetic,
  refusal detection.
- `tests/test_editor.py` — happy path, citation-dropped / invented
  rejections, sufficiency refusal short-circuit, empty input, LLM
  error propagation, mock-LLM determinism.
- `tests/test_tool_registry.py` — `improve_text` dispatch and validation
  failure paths.
