# E2E Manual Steps for User

Cursor executed all automatable checks. **3 optional manual steps** remain for full confidence on Telegram delivery and PDF readability.

No mandatory steps block PR3 planning.

---

## Step 1 — Telegram live reply (recommended)

**Why:** Bot process is running, but Cursor cannot read your Telegram chat.

**Action:** Send to your Health RAG bot:

```
Кратко: роль CoQ10 в митохондриях. Сохрани ответ в PDF с именем manual_e2e_test.
```

**Expected:**

1. «📩 Запрос принят…»
2. Status / `🔧 query_rag — …`
3. `✅ query_rag завершён` (snippet with answer)
4. `✅ save_result завершён` with `results/ → manual_e2e_test.pdf`
5. Final answer mentioning PDF path

**Failure if:**

- No response within ~2 min
- Error «DeepSeek недоступен»
- Bot silent / 409 conflict (duplicate bot instances)

**Send back:** ✅/❌ + last bot message text (copy/paste)

---

## Step 2 — Verify PDF on disk (recommended)

**Why:** Automated text extraction from PDF was not run (no pypdf in venv).

**Command:**

```bash
open health_knowledge_system/health_rag_v5/results/manual_e2e_test.pdf
# or if using automated test file:
open health_knowledge_system/health_rag_v5/results/e2e_sse_test.pdf
```

**Expected:**

- PDF opens
- Cyrillic readable
- Content about CoQ10 / mitochondria (not blank)

**Send back:** ✅/❌ + one-line note («кириллица ок», «пустой», etc.)

---

## Step 3 — Telegram PDF delivery expectation (informational)

**Why:** Code review shows bot does **not** attach PDF files — only text with path.

**Action:** After Step 1, check whether Telegram message includes:

- [ ] Text answer only + path `results/manual_e2e_test.pdf`
- [ ] Actual PDF file attachment

**Expected (current implementation):** text + path only, **no file attachment**.

**If you need PDF in Telegram:** that is a **product enhancement**, not validated in current code.

**Send back:** which you received (text-only vs file attached)

---

## Optional Step 4 — Full collect E2E (long-running)

**Why:** Only 1-article PubMed smoke was run (~10s). Full topic collect is 5–30 min.

**Command (only if you want full ingestion E2E):**

```bash
# via Telegram or HTTP SSE:
Собери статьи по теме breathing из pubmed, max 2 статьи
```

**Expected:** collect completes, chunk count increases, subsequent RAG uses new data.

**Send back:** collect result snippet + new chunk count from `GET :8005/api/status`

---

## What you do NOT need to do

- Restart PR3 work
- Change v5/shared code for validation
- Re-run v6 pytest (already 19/19 green)
- Test v6 E2E chat (known 501 — not a failure)

---

## Quick reference — files created during automated run

```
health_rag_v5/results/e2e_known_86dccd95.pdf
health_rag_v5/results/e2e_multi_*.pdf
health_rag_v5/results/e2e_sse_test.pdf
health_rag_v5/results/e2e_empty.pdf        ← bug artifact (empty input)
```

You may delete `e2e_empty*.pdf` test artifacts after review.
