# Cutover plan — v5.1 modular release

This document describes the operational steps to move from the
**legacy flat v5.1** (`health_rag_v5_1/`, running on port `:8051`,
calling the shared RAG server on `:8003`) to the **modular v5.1**
(`health_rag_v6/`, single port `:8006`, direct Python imports).

The semantic application version is the same — `5.1.0` — and both
servers expose the same conceptual API surface. The cutover is a
zero-data migration: ChromaDB and `data/custom_topics.json` are reused
in place.

---

## 0. Pre-flight checks

```bash
cd health_knowledge_system/health_rag_v6
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest -m "not live and not golden"
```

Expected: all tests green (current baseline: **190+ passed**, 1 skipped
when `fpdf` is missing, 1 deselected `@live`, several `@golden` deselected).

Optional, requires running services:

```bash
.venv/bin/pytest -m golden
```

---

## 1. Start the modular server in parallel

The new server uses a single port (`:8006`, ADR-002) and does not
require the legacy `:8003` RAG server. It can run **alongside** the
legacy v5.1 (`:8051`) for as long as the cutover takes.

```bash
cd health_knowledge_system/health_rag_v6
.venv/bin/python -m uvicorn server_v6:app --host 0.0.0.0 --port 8006
```

Smoke-test:

```bash
curl -s http://localhost:8006/api/health | jq .
curl -s http://localhost:8006/api/status | jq '.application_version'
```

Both endpoints must return `"5.1.0"` in `application_version`.

---

## 2. Parity check (live)

With both servers running, run the parity harness to compare answers
on the golden set:

```bash
cd health_knowledge_system/health_rag_v6
.venv/bin/python -m scripts.parity_check tests/golden/golden_rag.yaml \
    --legacy http://localhost:8051 \
    --modular http://localhost:8006 \
    --report parity_report.json
```

Acceptable signals:

- `answer_present_pct ≥ 80%` — both servers answer or refuse on most items.
- `intent_match_pct ≥ 80%` — planners agree on the top-level tool.
- `clean_citation_pct ≥ 80%` for the items where both sides answered.

Expected **divergence**:

- `refusal_obscure` — modular returns
  `retrieval_insufficient`; legacy may hallucinate. This is the
  intended guard (ADR-003).
- `improve_text` outputs may differ in wording even when citation
  diffs are clean. The PR-D citation guard (ADR-005) is what we trust,
  not character equality.

---

## 3. Telegram bot cutover

The legacy Telegram bot (`health_rag_v5_1/agent_bot.py`, port `:8051`)
will be replaced by the modular bot (`bot/bot_v5_1.py`, port `:8006`).
**The same Telegram token from `health_rag_v5_1/.env` is reused** —
the bot identity (`@…_bot`) does not change for end-users.

Because Telegram only allows one long-polling client per token at a
time, the cutover is **sequential, not parallel**:

```bash
# 1. Stop the legacy bot first.
pkill -f health_rag_v5_1/agent_bot.py     # or Ctrl-C in its terminal

# 2. Reuse the legacy token in the modular config.
cd health_knowledge_system/health_rag_v6
cp .env.example .env  # if not already present
# copy TELEGRAM_BOT_TOKEN from health_rag_v5_1/.env into health_rag_v6/.env

# 3. Start the modular bot.
.venv/bin/python -m bot.bot_v5_1
```

Manual checks once the modular bot is polling:

1. `/start` shows `application_version 5.1.0` and the topics list.
2. 📊 Статус / 📚 Темы buttons round-trip without errors.
3. A RAG question streams events (`mode → step → tool → final`).
4. A “собери статьи …” question routes to `collect_articles`.

The HTTP server `:8006` and the legacy v5.1 server `:8051` can keep
running in parallel for as long as you want (they hold different
ports); only the bot process must switch.

---

## 4. Versioning and tag

Tag the release once the bot is on the modular server:

```bash
cd health_knowledge_system/health_rag_v6
git tag -a v5.1.0 -m "v5.1 modular release (health_rag_v6/ scaffold)"
git push origin v5.1.0
```

The `version.py` module is the source of truth for `5.1.0` and is
imported by `server_v6.py`, the bot greeter, and tests.

---

## 5. Status of the legacy flat v5.1

After cutover the legacy directory `health_rag_v5_1/` is **kept in
place untouched**. Nothing is deleted, renamed, or archived as part of
this release. Reasons:

- It remains a working backup that can be re-started immediately if
  the modular release misbehaves.
- The shared modules (`collectors/`, `agents/`, `knowledge_base/`,
  `core/`, `data/`) are imported by both trees, so no migration is
  needed.
- ChromaDB and `data/custom_topics.json` are shared, so no data
  diverges while both trees coexist.

Re-evaluate whether to retire `health_rag_v5_1/` only when a future
release (e.g. `v5.2`) explicitly takes that decision via its own ADR.

---

## 6. Rollback

If parity drops below the thresholds or the modular bot misbehaves:

1. Stop the modular bot and server.
2. Restart the legacy v5.1 bot (`bash health_rag_v5_1/start_bot.sh`).
3. File the incident under `docs/INCIDENTS.md` (create the file on
   first use) with a link to the parity report.
4. No data rollback is necessary — both servers share ChromaDB and
   `data/`.

---

## 7. Post-cutover follow-ups

- ADR-008 (future): formal deprecation of the `:8003` RAG-server
  bridge. The modular `:8006` already runs without it; the bridge is
  only kept for the legacy flat v5.1 process during the parallel
  period.
- ADR-009 (future): canonicalise the `application_version` bump
  policy for `v5.2` and later modular releases.
