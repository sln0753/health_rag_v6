# health_knowledge_system/collectors/graph_builder.py
# Строит граф знаний из чанков ChromaDB: читает документы → извлекает сущности/связи →
# обновляет GraphStore → вычисляет сообщества → сохраняет на диск.
#
# Использование:
#   from collectors.graph_builder import GraphBuilder
#   builder = GraphBuilder()
#   builder.build_topic("mitochondria")   # одна тема
#   builder.build_all()                   # все темы в ChromaDB

import os
import time
from pathlib import Path
from typing import Optional

from loguru import logger

from collectors.graph_extractor import GraphExtractor
from collectors.graph_store import GraphStore


# ── Размер батча для ChromaDB ─────────────────────────────────────────────────
_BATCH_SIZE = 50    # сколько чанков за раз запрашиваем из ChromaDB
_MAX_CHUNKS = 500   # максимум чанков на тему (защита от зависания)


class GraphBuilder:
    """
    Оркестратор построения графа знаний.

    1. Читает чанки из ChromaDB (по теме или все)
    2. Прогоняет GraphExtractor (LLM) на каждом чанке
    3. Добавляет сущности/связи в GraphStore
    4. Вычисляет сообщества (Louvain)
    5. Сохраняет граф на диск

    Args:
        extractor:    GraphExtractor (создаётся автоматически если None)
        store:        GraphStore (создаётся автоматически если None)
        chroma_path:  Путь к ChromaDB (default: из env RAG_CHROMA_DIR)
        collection:   Имя коллекции ChromaDB (default: "health_knowledge")
        save_every:   Сохранять граф каждые N тем (0 = только в конце)
    """

    def __init__(
        self,
        extractor:       Optional[GraphExtractor] = None,
        store:           Optional[GraphStore]     = None,
        chroma_path:     Optional[str]            = None,
        collection:      str                      = "health_knowledge",
        save_every:      int                      = 5,
        extractor_model: Optional[str]            = None,
    ):
        self.extractor  = extractor  or GraphExtractor(model=extractor_model)
        self.store      = store      or GraphStore()
        self.collection = collection
        self.save_every = save_every

        # Путь к ChromaDB
        self._chroma_path = chroma_path or os.environ.get(
            "RAG_CHROMA_DIR",
            str(Path(__file__).resolve().parent.parent / "data" / "chroma"),
        )
        self._chroma_client = None
        self._chroma_col    = None

    # ── Публичный API ─────────────────────────────────────────────────────────

    def build_topic(self, topic: str, resume: bool = True) -> dict:
        """
        Строит/дополняет граф для одной темы.

        Args:
            topic:  Ключ темы (как в ChromaDB метаданных)
            resume: Если True — пропускает чанки, уже присутствующие в графе

        Returns:
            {"topic": str, "chunks_processed": int, "entities_added": int, "edges_added": int}
        """
        logger.info(f"GraphBuilder: обрабатываем тему «{topic}»")

        col    = self._get_collection()
        chunks = self._fetch_chunks(col, topic=topic, max_chunks=_MAX_CHUNKS)

        if not chunks:
            logger.warning(f"GraphBuilder: нет чанков для темы «{topic}»")
            return {"topic": topic, "chunks_processed": 0, "entities_added": 0, "edges_added": 0}

        # Загружаем граф (если не загружен)
        if self.store.graph.number_of_nodes() == 0:
            self.store.load()

        # Фильтруем уже обработанные чанки
        if resume:
            processed = self._already_processed_ids()
            chunks = [c for c in chunks if c["id"] not in processed]
            logger.info(f"  После фильтрации resume: {len(chunks)} новых чанков")

        if not chunks:
            logger.info(f"GraphBuilder: все чанки для «{topic}» уже в графе")
            return {"topic": topic, "chunks_processed": 0, "entities_added": 0, "edges_added": 0}

        # Извлекаем сущности батчами
        total_ent  = 0
        total_edge = 0
        n_proc     = 0

        for i in range(0, len(chunks), _BATCH_SIZE):
            batch = chunks[i: i + _BATCH_SIZE]
            results = self.extractor.extract_batch(batch, topic=topic, progress=False)

            all_entities  = []
            all_relations = []
            for r in results:
                if not r.error:
                    all_entities.extend(r.entities)
                    all_relations.extend(r.relations)

            new_n, new_e = self.store.add_extraction_batch(all_entities, all_relations)
            total_ent  += new_n
            total_edge += new_e
            n_proc     += len(batch)

            logger.info(
                f"  GraphBuilder [{topic}]: {n_proc}/{len(chunks)} чанков, "
                f"+{new_n} узлов, +{new_e} рёбер"
            )

        return {
            "topic":             topic,
            "chunks_processed":  n_proc,
            "entities_added":    total_ent,
            "edges_added":       total_edge,
        }

    def build_all(self, compute_communities: bool = True) -> list[dict]:
        """
        Строит граф по всем темам, найденным в ChromaDB.

        Args:
            compute_communities: Запустить Louvain после обработки всех тем

        Returns:
            Список результатов build_topic по каждой теме
        """
        logger.info("GraphBuilder: запуск build_all")

        # Загружаем граф один раз
        self.store.load()

        col    = self._get_collection()
        topics = self._get_all_topics(col)

        if not topics:
            logger.warning("GraphBuilder: в ChromaDB нет тем (метаданные 'topic' не найдены)")
            return []

        logger.info(f"GraphBuilder: найдено {len(topics)} тем: {topics}")

        results   = []
        processed = self._already_processed_ids()

        for i, topic in enumerate(topics):
            chunks = self._fetch_chunks(col, topic=topic, max_chunks=_MAX_CHUNKS)
            chunks = [c for c in chunks if c["id"] not in processed]

            if not chunks:
                logger.info(f"  [{topic}] пропускаем — все чанки уже обработаны")
                continue

            res = self.build_topic(topic, resume=False)  # resume уже применён выше
            results.append(res)

            # Периодически сохраняем
            if self.save_every > 0 and (i + 1) % self.save_every == 0:
                self.store.save()

        # Финальный расчёт сообществ
        if compute_communities:
            logger.info("GraphBuilder: вычисляем сообщества (Louvain)...")
            communities = self.store.compute_communities()
            logger.info(f"GraphBuilder: {len(communities)} сообществ обнаружено")

        # Финальное сохранение
        self.store.save()

        stats = self.store.stats()
        logger.info(
            f"GraphBuilder: завершено. Граф: {stats['nodes']} узлов, "
            f"{stats['edges']} рёбер, {stats['communities']} сообществ"
        )
        return results

    def rebuild(self) -> list[dict]:
        """
        Полное перестроение графа с нуля (игнорирует resume).
        Предупреждение: удаляет все существующие данные графа!
        """
        logger.warning("GraphBuilder: REBUILD — граф будет перестроен с нуля!")
        # Сбрасываем store
        from collectors.graph_store import GraphStore
        self.store = GraphStore()
        return self.build_all(compute_communities=True)

    # ── Работа с ChromaDB ─────────────────────────────────────────────────────

    def _get_collection(self):
        """Ленивое подключение к ChromaDB и получение коллекции."""
        if self._chroma_col is not None:
            return self._chroma_col
        try:
            import chromadb
            self._chroma_client = chromadb.PersistentClient(path=self._chroma_path)
            self._chroma_col    = self._chroma_client.get_or_create_collection(self.collection)
            logger.info(
                f"GraphBuilder: ChromaDB подключён, коллекция «{self.collection}», "
                f"{self._chroma_col.count()} документов"
            )
            return self._chroma_col
        except ImportError:
            raise ImportError("chromadb не установлен. Запустите: pip install chromadb")
        except Exception as e:
            raise RuntimeError(f"GraphBuilder: ошибка подключения ChromaDB — {e}")

    def _fetch_chunks(
        self, col, topic: Optional[str] = None, max_chunks: int = _MAX_CHUNKS
    ) -> list[dict]:
        """
        Читает чанки из ChromaDB (по теме или все).
        Возвращает [{"id": str, "text": str}, ...]
        """
        try:
            kwargs = {"include": ["documents", "metadatas"], "limit": max_chunks}
            if topic:
                kwargs["where"] = {"topic": topic}

            result = col.get(**kwargs)

            chunks = []
            ids    = result.get("ids", []) or []
            docs   = result.get("documents", []) or []

            for chunk_id, text in zip(ids, docs):
                if text and text.strip():
                    chunks.append({"id": chunk_id, "text": text})

            logger.debug(f"  ChromaDB: получено {len(chunks)} чанков (topic={topic})")
            return chunks

        except Exception as e:
            logger.error(f"GraphBuilder: ошибка чтения ChromaDB — {e}")
            return []

    def _get_all_topics(self, col) -> list[str]:
        """Возвращает уникальные темы из метаданных ChromaDB."""
        try:
            result = col.get(include=["metadatas"])
            topics = set()
            for meta in (result.get("metadatas") or []):
                if meta and "topic" in meta:
                    topics.add(meta["topic"])
            return sorted(topics)
        except Exception as e:
            logger.error(f"GraphBuilder: ошибка получения тем — {e}")
            return []

    def _already_processed_ids(self) -> set[str]:
        """
        Возвращает chunk_id, уже присутствующие в узлах графа.
        Используется для resume-режима.
        """
        ids = set()
        for _, data in self.store.graph.nodes(data=True):
            for cid in data.get("chunk_ids", []):
                ids.add(cid)
        return ids
