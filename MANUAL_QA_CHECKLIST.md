# Health RAG v6 — Manual QA Checklist

Run with v6 up: `bash start_v6.sh` → http://localhost:8006  
Optional: v5 on `:8005` for coexistence checks.

Mark each: ✅ pass / ❌ fail / ⚠️ acceptable with note

---

## Preflight

```bash
cd health_knowledge_system/health_rag_v6
.venv/bin/pytest tests/ -q
```

| Expected | Failure if |
|----------|------------|
| `19 passed` | Any test failure |

```bash
curl -s http://localhost:8006/api/health | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['app']['version']=='6.0.0-pr2', d['app']['version']"
```

| Expected | Failure if |
|----------|------------|
| No output (assert ok) | Version not `6.0.0-pr2` (stale server) |

---

## GET /api/health

```bash
curl -s http://localhost:8006/api/health | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 200 | 503 (Chroma down) or connection refused |
| `app.status` = `"ok"` | `"degraded"` without documented reason |
| `chroma.db_chunks` > 0 | 0 with reachable chroma |
| `port` = 8006 | Wrong port |

---

## GET /api/status

```bash
curl -s http://localhost:8006/api/status | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 200 | 5xx or timeout > 30s |
| `v6.tools` contains `get_status`, `list_topics` | Missing tools |
| `status.server_ok` = true | false without error field |
| `status.db_chunks` matches health | Mismatch |

---

## GET /api/tools

```bash
curl -s http://localhost:8006/api/tools | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 200 | Non-200 |
| Exactly 2 tools | Wrong count |
| Each tool has `name`, `description`, `parameters` | Missing fields |
| Tool names match `v6.tools` from `/api/status` | Mismatch |

```bash
# Consistency check
python3 <<'EOF'
import json, urllib.request
status = json.load(urllib.request.urlopen("http://localhost:8006/api/status"))
tools = json.load(urllib.request.urlopen("http://localhost:8006/api/tools"))
assert set(status["v6"]["tools"]) == {t["name"] for t in tools["tools"]}
print("tools/status consistent")
EOF
```

| Expected | Failure if |
|----------|------------|
| `tools/status consistent` | AssertionError |

---

## GET /api/topics

```bash
curl -s http://localhost:8006/api/topics | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 200 | 500 |
| `count` == len(`topics`) | Mismatch |
| Each topic has `key`, `name_ru` | Missing keys |
| `catalog_paths` non-empty (when catalog exists) | Empty with known catalog on disk |

---

## POST /api/chat — new session

```bash
curl -s -w "\nHTTP:%{http_code}\n" -X POST http://localhost:8006/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"QA test message"}' | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP **501** | 200 (silent success) or wrong code |
| `code` = `not_ready_for_chat` | Other code |
| `session_created` = true | false |
| `messages_count` = 1 | 0 |
| No top-level `detail` key | FastAPI wrapper used |
| `session_id` UUID present | Missing |

Save `session_id` as `$SID` for next checks.

---

## POST /api/chat — repeat session

```bash
curl -s -w "\nHTTP:%{http_code}\n" -X POST http://localhost:8006/api/chat \
  -H 'Content-Type: application/json' \
  -d "{\"message\":\"Second message\",\"session_id\":\"$SID\"}" | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 501 | 200 |
| `session_created` = false | true |
| `messages_count` = 2 | 1 |
| `updated_at` changed from first response | Same timestamp |

---

## GET session history (message persisted on 501)

```bash
curl -s "http://localhost:8006/api/session/$SID/history" | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 200 | 404 |
| 2 messages, both `role: user` | Missing messages |
| Contents match sent text | Wrong content |

---

## POST /api/chat — invalid inputs

```bash
# Blank message
curl -s -w "\nHTTP:%{http_code}\n" -X POST http://localhost:8006/api/chat \
  -H 'Content-Type: application/json' -d '{"message":"   "}'
```

| Expected | Failure if |
|----------|------------|
| HTTP 400, `code`: `message_required` | 501 or 200 |

```bash
# Unknown session
curl -s -w "\nHTTP:%{http_code}\n" -X POST http://localhost:8006/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"hi","session_id":"00000000-0000-0000-0000-000000000000"}'
```

| Expected | Failure if |
|----------|------------|
| HTTP 404, `code`: `session_not_found` | 501 or 500 |

```bash
# Empty session_id → new session (same as omitted)
curl -s -w "\nHTTP:%{http_code}\n" -X POST http://localhost:8006/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"empty sid test","session_id":""}'
```

| Expected | Failure if |
|----------|------------|
| HTTP 501, `session_created`: true | 404 |

---

## Session lifecycle

```bash
curl -s -X POST http://localhost:8006/api/session \
  -H 'Content-Type: application/json' -d '{"client":"manual-qa"}' | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 200, `session_id` returned | Error |

```bash
curl -s -X POST "http://localhost:8006/api/session/$SID/clear"
curl -s "http://localhost:8006/api/session/$SID/history" | python3 -c "import sys,json; assert json.load(sys.stdin)['messages']==[]"
```

| Expected | Failure if |
|----------|------------|
| Clear succeeds; messages empty | Messages remain |

---

## Parallel sessions

```bash
SID_A=$(curl -s -X POST http://localhost:8006/api/chat -H 'Content-Type: application/json' \
  -d '{"message":"parallel A"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['session_id'])")
SID_B=$(curl -s -X POST http://localhost:8006/api/chat -H 'Content-Type: application/json' \
  -d '{"message":"parallel B"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['session_id'])")
echo "A=$SID_A B=$SID_B"
test "$SID_A" != "$SID_B" && echo "distinct sessions OK"
```

| Expected | Failure if |
|----------|------------|
| Different UUIDs | Same session_id |

---

## Restart behavior

```bash
# Create session, restart v6, verify session gone
SID_R=$(curl -s -X POST http://localhost:8006/api/chat -H 'Content-Type: application/json' \
  -d '{"message":"before restart"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['session_id'])")
bash start_v6.sh
sleep 2
curl -s -w "HTTP:%{http_code}\n" "http://localhost:8006/api/session/$SID_R/history"
```

| Expected | Failure if |
|----------|------------|
| HTTP **404** after restart (in-memory store) | 200 with old data (unexpected persistence) |
| Server health 200 after restart | Won't start |

Document as known limitation, not regression.

---

## Coexistence v5 + v6

```bash
curl -s -o /dev/null -w "v5_status:%{http_code}\n" http://localhost:8005/api/status
curl -s -o /dev/null -w "v6_status:%{http_code}\n" http://localhost:8006/api/status
```

| Expected | Failure if |
|----------|------------|
| Both 200 | Either down unexpectedly |

```bash
curl -s -m 30 -X POST http://localhost:8005/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"v5 coexistence ping"}' | python3 -m json.tool
```

| Expected | Failure if |
|----------|------------|
| HTTP 200 with `answer` field | Timeout, 5xx, or empty answer |

```bash
lsof -i :8005 -i :8006 | grep LISTEN
```

| Expected | Failure if |
|----------|------------|
| Two distinct processes/ports | Port conflict |

---

## Performance smoke (informational)

```bash
time curl -s -o /dev/null http://localhost:8006/api/status
time curl -s -o /dev/null http://localhost:8006/api/topics
```

| Expected | Failure if |
|----------|------------|
| `/api/topics` < 1s | Multi-second hang |
| `/api/status` may be ~4–5s (full Chroma scan) | > 30s timeout |

Note slowness in report; not a functional fail for PR2.
