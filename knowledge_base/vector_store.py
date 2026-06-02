# health_knowledge_system/knowledge_base/vector_store.py
# Векторное хранилище на базе ChromaDB.
# Хранит чанки текстов с эмбеддингами и метаданными (источник, тема, дата).

import hashlib
import uuid
from datetime import datetime
from typing import Optional
from loguru import logger
import chromadb
from chromadb.config import Settings

from core.config import (
    CHROMA_DIR,
    CHROMA_COLLECTION_NAME,
    CHROMA_DISTANCE_METRIC,
)
from .embedder import get_embedder


class VectorStore:
    """
    Обёртка над ChromaDB для хранения базы знаний по здоровью.

    Каждый документ хранится как:
    - id:         уникальный хеш (sha256 текста)
    - embedding:  вектор bge-m3
    - document:   текст чанка
    - metadata:   source, topic, url, date, chunk_type (small/large), doc_id
    """

    def __init__(
        self,
        collection_name: str = CHROMA_COLLECTION_NAME,
        persist_dir: str = str(CHROMA_DIR),
    ):
        self.embedder = get_embedder()

        # Постоянное хранилище на диске
        self.client = chromadb.PersistentClient(
            path=persist_dir,
            settings=Settings(anonymized_telemetry=False),
        )

        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": CHROMA_DISTANCE_METRIC},
        )

        logger.info(
            f"VectorStore готов: '{collection_name}' | "
            f"{self.collection.count()} документов"
        )

    # ─── Добавление документов ────────────────────────────────────────────────

    def add(
        self,
        text: str,
        metadata: Optional[dict] = None,
        doc_id: Optional[str] = None,
    ) -> str:
        """
        Добавляет один чанк текста в базу знаний.

        Args:
            text:     Текст чанка
            metadata: Словарь метаданных (source, topic, url, date, ...)
            doc_id:   ID родительского документа (для иерархии)

        Returns:
            ID добавленного чанка
        """
        # Дедупликация по хешу текста
        chunk_id = self._text_hash(text)

        # Проверяем дубли
        existing = self.collection.get(ids=[chunk_id])
        if existing["ids"]:
            logger.debug(f"Чанк уже существует: {chunk_id[:8]}...")
            return chunk_id

        embedding = self.embedder.embed(text)

        meta = {
            "date_added": datetime.now().isoformat(),
            "doc_id": doc_id or chunk_id,
            "chunk_type": "small",
        }
        if metadata:
            meta.update({k: str(v) for k, v in metadata.items()})

        self.collection.add(
            ids=[chunk_id],
            embeddings=[embedding],
            documents=[text],
            metadatas=[meta],
        )
        logger.debug(f"Добавлен чанк: {chunk_id[:8]}... | topic={meta.get('topic', '?')}")
        return chunk_id

    def add_batch(
        self,
        texts: list[str],
        metadatas: Optional[list[dict]] = None,
        doc_id: Optional[str] = None,
    ) -> list[str]:
        """
        Добавляет список чанков батчом (быстрее чем по одному).

        Returns:
            Список ID добавленных чанков
        """
        if not texts:
            return []

        metadatas = metadatas or [{}] * len(texts)
        ids, embeddings, docs, metas = [], [], [], []
        seen_in_batch: set[str] = set()  # дедупликация внутри батча

        for i, (text, meta) in enumerate(zip(texts, metadatas)):
            chunk_id = self._text_hash(text)

            # Пропускаем дубли внутри батча
            if chunk_id in seen_in_batch:
                continue
            seen_in_batch.add(chunk_id)

            # Пропускаем дубли в БД
            existing = self.collection.get(ids=[chunk_id])
            if existing["ids"]:
                continue

            embedding = self.embedder.embed(text)
            full_meta = {
                "date_added": datetime.now().isoformat(),
                "doc_id": doc_id or chunk_id,
                "chunk_type": "small",
            }
            full_meta.update({k: str(v) for k, v in meta.items()})

            ids.append(chunk_id)
            embeddings.append(embedding)
            docs.append(text)
            metas.append(full_meta)

        if ids:
            self.collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=docs,
                metadatas=metas,
            )
            logger.info(f"Добавлено/обновлено {len(ids)} чанков (пропущено дублей: {len(texts)-len(ids)})")

        return ids

    # ─── Поиск ────────────────────────────────────────────────────────────────

    def search(
        self,
        query: str,
        n_results: int = 5,
        topic_filter: Optional[str] = None,
        where: Optional[dict] = None,
    ) -> list[dict]:
        """
        Семантический поиск по базе знаний.

        Args:
            query:        Поисковый запрос
            n_results:    Количество результатов
            topic_filter: Фильтр по теме (yoga, mitochondria, ...)
            where:        Произвольный фильтр ChromaDB

        Returns:
            Список словарей: {text, score, metadata}
        """
        query_embedding = self.embedder.embed(query)

        # Составляем фильтр
        filter_dict = where or {}
        if topic_filter:
            filter_dict["topic"] = topic_filter

        # Считаем доступные документы с учётом фильтра
        if filter_dict:
            available = len(self.collection.get(where=filter_dict, include=[])["ids"])
        else:
            available = self.collection.count()
        safe_n = min(n_results, available or 1)

        kwargs = {
            "query_embeddings": [query_embedding],
            "n_results": safe_n,
            "include": ["documents", "metadatas", "distances"],
        }
        if filter_dict:
            kwargs["where"] = filter_dict

        results = self.collection.query(**kwargs)

        output = []
        for doc, meta, dist in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        ):
            output.append({
                "text":     doc,
                "score":    round(1 - dist, 4),  # косинусное сходство
                "metadata": meta,
            })

        logger.debug(f"Поиск: '{query[:50]}' → {len(output)} результатов")
        return output

    def get_context(self, query: str, n_results: int = 5, topic_filter: Optional[str] = None) -> str:
        """
        Возвращает найденные чанки как единый текст для RAG.

        Returns:
            Строка с пронумерованными контекстными блоками
        """
        results = self.search(query, n_results, topic_filter)
        if not results:
            return "Информация по данной теме не найдена в базе знаний."

        parts = []
        for i, r in enumerate(results, 1):
            source = r["metadata"].get("source", "неизвестный источник")
            topic  = r["metadata"].get("topic", "")
            parts.append(f"[{i}] ({source} | {topic})\n{r['text']}")

        return "\n\n".join(parts)

    # ─── Управление ───────────────────────────────────────────────────────────

    def delete_by_doc_id(self, doc_id: str) -> int:
        """Удаляет все чанки одного документа по doc_id.
        Батчинг по 500 ID — обход лимита SQLite (999 переменных).
        """
        results = self.collection.get(where={"doc_id": doc_id})
        ids = results["ids"]
        if not ids:
            return 0
        batch_size = 500
        for i in range(0, len(ids), batch_size):
            self.collection.delete(ids=ids[i : i + batch_size])
        logger.info(f"Удалено {len(ids)} чанков doc_id={doc_id}")
        return len(ids)

    def count(self) -> int:
        """Возвращает общее количество чанков в базе."""
        return self.collection.count()

    def stats(self) -> dict:
        """Статистика базы знаний по темам."""
        total = self.collection.count()
        stats = {"total": total, "topics": {}}

        from core.config import HEALTH_TOPICS
        for topic in HEALTH_TOPICS:
            try:
                res = self.collection.get(where={"topic": topic})
                stats["topics"][topic] = len(res["ids"])
            except Exception:
                stats["topics"][topic] = 0

        return stats

    # ─── Утилиты ──────────────────────────────────────────────────────────────

    @staticmethod
    def _text_hash(text: str) -> str:
        """SHA256-хеш текста для дедупликации."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


# Синглтон
_store_instance: Optional[VectorStore] = None


def get_vector_store() -> VectorStore:
    """Возвращает глобальный экземпляр VectorStore."""
    global _store_instance
    if _store_instance is None:
        _store_instance = VectorStore()
    return _store_instance
