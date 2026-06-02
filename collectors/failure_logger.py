# health_knowledge_system/collectors/failure_logger.py
# Логирует неудачные попытки сбора статей в JSONL-файл.
# Каждая запись: timestamp, topic, source_type, url/query, name, reason, http_status.
# Файл: data/collect_failures.jsonl
#
# Использование:
#   from collectors.failure_logger import log_failure
#   log_failure(topic="yoga", source_type="web", url="https://...", reason="HTTP 403")

import json
import threading
from datetime import datetime
from pathlib import Path
import os

_FAILURES_FILE = Path(os.environ.get(
    "RAG_DATA_DIR",
    Path(__file__).resolve().parent.parent / "data"
)) / "collect_failures.jsonl"

_lock = threading.Lock()


def log_failure(
    *,
    topic:       str  = "",
    source_type: str  = "",
    url:         str  = "",
    name:        str  = "",
    reason:      str  = "",
    http_status: int  = 0,
) -> None:
    """
    Записывает одну неудачу в JSONL-файл.

    Args:
        topic:       Ключ темы (напр. "yoga")
        source_type: Тип источника ("web", "pubmed", "wikipedia", "youtube")
        url:         URL или поисковый запрос
        name:        Человекочитаемое название источника (из плана)
        reason:      Причина неудачи (текст исключения или описание)
        http_status: HTTP-код ответа (0 если не применимо)
    """
    entry = {
        "ts":          datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "topic":       topic,
        "source_type": source_type,
        "url":         url,
        "name":        name,
        "reason":      reason,
        "http_status": http_status,
    }
    try:
        _FAILURES_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            with open(_FAILURES_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass  # не должно ломать основной процесс


def read_failures(limit: int = 500) -> list[dict]:
    """Читает последние N записей из файла неудач."""
    if not _FAILURES_FILE.exists():
        return []
    try:
        with _lock:
            lines = _FAILURES_FILE.read_text(encoding="utf-8").splitlines()
        entries = []
        for line in lines:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return entries[-limit:]
    except Exception:
        return []


def clear_failures() -> int:
    """Очищает файл неудач. Возвращает количество удалённых записей."""
    if not _FAILURES_FILE.exists():
        return 0
    try:
        with _lock:
            lines = _FAILURES_FILE.read_text(encoding="utf-8").splitlines()
            count = sum(1 for l in lines if l.strip())
            _FAILURES_FILE.write_text("", encoding="utf-8")
        return count
    except Exception:
        return 0
