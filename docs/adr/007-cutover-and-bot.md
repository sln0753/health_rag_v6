# ADR 007 — Cutover plan and Telegram bot wiring

- Status: **accepted**
- Date: 2026-05-28
- Supersedes: —
- Superseded by: —

## Context

PR-A through PR-E built the modular `v5.1` release inside
`health_rag_v6/`. The remaining gap before we can retire the flat
`health_rag_v5_1/` deployment is:

1. A Telegram front-end equivalent to `agent_bot.py` that talks to the
   modular server (`:8006`) instead of the legacy combo
   (`agent_bot:8051` + `rag_server:8003`).
2. A live parity harness to compare both servers on a curated golden
   set so we can sign off the cutover with auditable numbers.
3. Operational docs that describe the cutover and the post-cutover
   rollback path.

## Decision

### 1. Bot split into formatters + client + wiring

`bot/` contains three modules:

- `formatters.py` — pure functions that turn API payloads and planner
  SSE events into Telegram-Markdown strings. **No** dependency on
  `python-telegram-bot`. Fully unit-tested in
  `tests/test_bot_formatters.py`.
- `v6_client.py` — thin HTTP/SSE client with injectable `http_get` /
  `http_post` callables, so tests use fake responses (no network).
  Tested in `tests/test_v6_client.py`.
- `bot_v5_1.py` — wiring only. `python-telegram-bot` is imported
  lazily inside `main()`, so the rest of the repo (CLI, parity script,
  pytest run) doesn't require the dependency to be installed.

### 2. Parity harness lives in `scripts/parity_check.py`

The harness reuses `V6Client` (same parser as the bot) and
`services.validation_service.build_citation_diff` (same citation guard
as the editor). Pure helpers (`compare_answers`, `aggregate_report`,
`load_golden`) are unit-tested in `tests/test_parity_check.py` with no
network access. The script CLI is invoked manually during the cutover
window and writes a JSON report.

### 3. Golden set is the curated baseline for cutover

`tests/golden/golden_rag.yaml` holds five canonical items spanning the
intents we care about most: RAG, collect, status, refusal. The same
file feeds both `scripts/parity_check.py` (live) and
`tests/test_golden_rag.py` (offline with mocked LLM, `@pytest.mark.golden`).

This means the cutover report and the offline regression suite share
the same source of truth — a divergence in either tells us something
real about the planner or the retrieval gate.

### 4. Cutover is operational, not destructive

`docs/CUTOVER.md` documents a **parallel-server + sequential-bot**
rollout:

- The modular HTTP server (`:8006`) runs alongside the legacy v5.1
  server (`:8051`) for as long as needed. Different ports, no
  conflict.
- The **same Telegram token** from `health_rag_v5_1/.env` is reused
  by `bot/bot_v5_1.py`. Telegram only allows one long-polling client
  per token, so the bot itself is switched sequentially: stop the
  legacy `agent_bot.py`, then start the modular bot.
- ChromaDB, `data/custom_topics.json`, and the shared collector layer
  are untouched. Nothing is deleted, renamed, or archived as part of
  this cutover — the legacy flat tree `health_rag_v5_1/` stays in
  place as a working fallback.

### 5. `version.py` is the single source of truth

The application version (`5.1.0`) is read from `version.py` by
`server_v6.py`, the bot greeter, the parity harness, and the tests.
The `git tag -a v5.1.0` step in the cutover doc is the only authority
on the release marker outside that file.

## Consequences

**Positive**

- Bot logic is unit-testable without `python-telegram-bot` installed.
- Parity harness and offline golden tests reuse the same YAML, so we
  catch contract drift early (e.g. if the mode router changes its
  classification for `collect_magnesium`).
- Cutover is reversible — both servers can run in parallel
  indefinitely.

**Negative**

- Bot switch is non-atomic: there is a short window (seconds, while
  one Python process exits and another starts polling) during which
  the bot is offline. Acceptable because no message is lost — users
  see a brief delay, not an error.
- The golden set is small (five items). Larger coverage will need
  ADR-009 with a versioned golden v2 file once we have curated
  reference answers.

## References

- ADR-001 — base directory choice (modular `v6/` scaffold)
- ADR-002 — single port + direct imports
- ADR-003 — single retrieval service (sufficiency gate, the source of
  the expected parity divergence for `refusal_obscure`)
- ADR-005 — editor citation guard (basis for the `build_citation_diff`
  metric used in parity)
- `docs/CUTOVER.md` — operator runbook
- `docs/MODULE_OVERVIEW.md` — module map
