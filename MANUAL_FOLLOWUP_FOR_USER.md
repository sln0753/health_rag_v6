# Manual Follow-up for User

Items Cursor **could not or did not** fully verify in live production-like conditions.  
Everything else was executed autonomously — see `TEST_EXECUTION_LOG.md`.

**Current automated result:** 19/19 pytest, 36/36 live API scenarios — **no mandatory manual steps to unblock PR3.**

---

## Optional follow-ups (only if you want extra confidence)

### 1. Live missing-catalog behavior (optional)

**Why:** Cursor validated empty catalog via mock only. Your machine has a valid `data/custom_topics.json` (4 topics).

**Steps:**

```bash
# Backup catalog
cp health_knowledge_system/data/custom_topics.json /tmp/custom_topics.json.bak

# Temporarily hide catalog
mv health_knowledge_system/data/custom_topics.json /tmp/custom_topics.json.hidden

# Test v6
curl -s http://localhost:8006/api/topics | python3 -m json.tool

# Restore
mv /tmp/custom_topics.json.hidden health_knowledge_system/data/custom_topics.json
```

**Expected result:**

```json
{
  "topics": [],
  "count": 0,
  "catalog_paths": [],
  "warning": "custom_topics.json не найден"
}
```

HTTP **200** (not 500).

**Send back:** full JSON response or ✅/❌

---

### 2. Telegram v5 smoke (optional)

**Why:** Coexistence tested via v5 **HTTP** `/api/chat` only. Telegram bot path not exercised in this pass.

**Steps:**

1. Ensure v6 running: `bash health_rag_v6/start_v6.sh`
2. Send any message to your Health RAG Telegram bot

**Expected:** Bot responds normally (same as before v6).

**Send back:** screenshot or one-line confirmation.

---

### 3. Fresh-machine bootstrap (optional, before sharing v6 with others)

**Why:** Validation used existing `.venv`. New clone may hit setup issues.

**Steps:**

```bash
cd health_knowledge_system/health_rag_v6
python3 -m venv .venv.test
.venv.test/bin/pip install -r requirements.txt
.venv.test/bin/pytest tests/ -q
bash start_v6.sh   # with .venv, not .venv.test, unless you adapt
```

**Expected:** tests pass, server starts on `:8006`.

**Send back:** pytest output line + health curl status code.

---

## Nothing else required

If you skip all optional steps above, validation pass is **complete** for PR3 planning gate.

**Do not:**

- Start PR3 implementation
- Change v5 or shared stack for these checks
- Rename/move catalog unless doing optional step 1
