# health_knowledge_system/knowledge_base/triple_extractor.py
# Извлечение триплетов (субъект, предикат, объект) из текста для Knowledge Graph.
# Промпт оптимизирован под русский язык: сущности в именительном падеже.
# Триплеты хранятся в SQLite для персистентности графа.

import sys
import json
import re
import sqlite3
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loguru import logger
from core.config import SQLITE_PATH
from core.llm_router import get_router

# ─── Промпты ─────────────────────────────────────────────────────────────────

EXTRACT_SYSTEM = """Ты — экстрактор знаний. Извлекаешь структурированные факты из текста
в виде триплетов: субъект → предикат → объект.
Правила:
- Сущности пиши в именительном падеже (кто? что?)
- Предикаты — короткие глагольные фразы (влияет на, является, содержит, вызывает)
- Только факты из текста, не придумывай
- Ответ строго в формате JSON, без пояснений"""

EXTRACT_PROMPT = """Извлеки все значимые факты из текста в виде триплетов.

Текст:
{text}

Верни ТОЛЬКО валидный JSON-массив:
[
  {{"s": "Субъект", "p": "предикат", "o": "Объект"}},
  ...
]

Максимум 15 триплетов. Выбирай самые важные факты."""


@dataclass
class Triple:
    """Один триплет субъект-предикат-объект."""
    subject:   str
    predicate: str
    obj:       str
    doc_id:    str
    chunk_id:  str


class TripleExtractor:
    """
    Извлекает триплеты из текстовых чанков с помощью LLM.
    Хранит результаты в SQLite для построения Knowledge Graph.
    """

    def __init__(self, db_path: Path = SQLITE_PATH, model: str = "qwen3.5:9b"):
        self.db_path = db_path
        self.model   = model
        self.router  = get_router()
        self._init_db()

    def _init_db(self):
        """Создаёт таблицу триплетов если не существует."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS triples (
                    id        INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject   TEXT NOT NULL,
                    predicate TEXT NOT NULL,
                    object    TEXT NOT NULL,
                    doc_id    TEXT NOT NULL,
                    chunk_id  TEXT NOT NULL,
                    topic     TEXT DEFAULT '',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_triples_doc ON triples(doc_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_triples_subject ON triples(subject)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_triples_topic ON triples(topic)")
            conn.commit()

    def has_triples(self, doc_id: str) -> bool:
        """Проверяет, уже обработан ли документ."""
        with sqlite3.connect(self.db_path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM triples WHERE doc_id = ?", (doc_id,)
            ).fetchone()[0]
        return count > 0

    def extract(self, text: str, doc_id: str, chunk_id: str, topic: str = "") -> list[Triple]:
        """Извлекает триплеты из одного чанка через LLM."""
        if len(text.strip()) < 50:
            return []

        try:
            raw = self.router.complete_with_model(
                model_name=self.model,
                prompt=EXTRACT_PROMPT.format(text=text[:2000]),
                system_prompt=EXTRACT_SYSTEM,
                temperature=0.1,
                max_tokens=800,
            )

            match = re.search(r'\[.*\]', raw, re.DOTALL)
            if not match:
                return []

            data = json.loads(match.group())
            triples = []
            for item in data:
                if not all(k in item for k in ("s", "p", "o")):
                    continue
                s = str(item["s"]).strip()
                p = str(item["p"]).strip()
                o = str(item["o"]).strip()
                if s and p and o:
                    triples.append(Triple(
                        subject=s, predicate=p, obj=o,
                        doc_id=doc_id, chunk_id=chunk_id,
                    ))
            return triples

        except (json.JSONDecodeError, Exception) as e:
            logger.debug(f"Ошибка извлечения триплетов ({doc_id[:8]}): {e}")
            return []

    def save(self, triples: list[Triple], topic: str = ""):
        """Сохраняет триплеты в SQLite."""
        if not triples:
            return
        with sqlite3.connect(self.db_path) as conn:
            conn.executemany(
                "INSERT INTO triples (subject, predicate, object, doc_id, chunk_id, topic) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(t.subject, t.predicate, t.obj, t.doc_id, t.chunk_id, topic)
                 for t in triples],
            )
            conn.commit()

    def extract_and_save(self, text: str, doc_id: str, chunk_id: str, topic: str = "") -> int:
        """Извлекает и сохраняет триплеты. Возвращает количество добавленных."""
        triples = self.extract(text, doc_id, chunk_id, topic)
        self.save(triples, topic)
        return len(triples)

    def load_all(self, topic: Optional[str] = None) -> list[Triple]:
        """Загружает все триплеты из БД (опционально по теме)."""
        with sqlite3.connect(self.db_path) as conn:
            if topic:
                rows = conn.execute(
                    "SELECT subject, predicate, object, doc_id, chunk_id FROM triples WHERE topic = ?",
                    (topic,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT subject, predicate, object, doc_id, chunk_id FROM triples"
                ).fetchall()
        return [Triple(subject=r[0], predicate=r[1], obj=r[2],
                       doc_id=r[3], chunk_id=r[4]) for r in rows]

    def count(self, topic: Optional[str] = None) -> int:
        """Количество триплетов в БД."""
        with sqlite3.connect(self.db_path) as conn:
            if topic:
                return conn.execute(
                    "SELECT COUNT(*) FROM triples WHERE topic = ?", (topic,)
                ).fetchone()[0]
            return conn.execute("SELECT COUNT(*) FROM triples").fetchone()[0]


_extractor_instance: Optional[TripleExtractor] = None


def get_triple_extractor(model: str = "qwen3.5:9b") -> TripleExtractor:
    global _extractor_instance
    if _extractor_instance is None:
        _extractor_instance = TripleExtractor(model=model)
    return _extractor_instance
