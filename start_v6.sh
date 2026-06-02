#!/bin/bash
# health_rag_v6/start_v6.sh
# Запуск v6-сервера на порту 8006 (не трогает v5 :8005).

set -euo pipefail

cd "$(dirname "$0")"

VENV=".venv/bin/python"
PORT="${V6_PORT:-8006}"

# Путь к данным RAG (ChromaDB, custom_topics.json) — ./data в корне репо
# Или абсолютный путь к существующей базе: RAG_DATA_DIR=/path/to/data bash start_v6.sh
export RAG_DATA_DIR="${RAG_DATA_DIR:-$(pwd)/data}"
PID_FILE=".server_v6.pid"
LOG_DIR="logs"
mkdir -p "$LOG_DIR"

if [[ ! -x "$VENV" ]]; then
  echo "❌ Не найден $VENV"
  echo "   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

stop_v6() {
  if [[ -f "$PID_FILE" ]]; then
    pid="$(cat "$PID_FILE")"
    if kill -0 "$pid" 2>/dev/null; then
      echo "Останавливаю server_v6.py (pid $pid)..."
      kill "$pid" 2>/dev/null || true
      sleep 1
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
    rm -f "$PID_FILE"
  fi
  local port_pids
  port_pids="$(lsof -ti :"$PORT" 2>/dev/null || true)"
  if [[ -n "$port_pids" ]]; then
    echo "Порт $PORT занят (pid $port_pids). Освобождаю..."
    kill $port_pids 2>/dev/null || true
  fi
}

stop_v6

echo "🚀 Health RAG v6 → http://localhost:$PORT"
nohup "$VENV" server_v6.py > "$LOG_DIR/server_v6.log" 2>&1 &
echo $! > "$PID_FILE"
sleep 1

if kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "✅ server_v6 pid $(cat "$PID_FILE") | log: $LOG_DIR/server_v6.log"
else
  echo "❌ server_v6 не стартовал. Смотри $LOG_DIR/server_v6.log"
  exit 1
fi
