# health_knowledge_system/collectors/hypergraph_builder.py
# Строит гипер-граф знаний: гиперрёбра = группы документов/чанков,
# связанных одной или несколькими общими сущностями.
# Персистентность: data/graph/hypergraph.json
#
# Использование:
#   from collectors.hypergraph_builder import HyperGraphBuilder
#   hgb = HyperGraphBuilder()
#   hgb.build_from_store(graph_store)
#   hgb.save()
#   edges = hgb.get_edges_for_entity("insulin resistance")

import json
import os
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

from loguru import logger

from collectors.graph_store import GraphStore


# ── Путь к файлам данных ──────────────────────────────────────────────────────
_DATA_DIR = Path(os.environ.get(
    "RAG_DATA_DIR",
    Path(__file__).resolve().parent.parent / "data"
)) / "graph"

_HYPERGRAPH_FILE = _DATA_DIR / "hypergraph.json"


@dataclass
class HyperEdge:
    """
    Гиперребро — множество документов (chunk_ids), объединённых
    общей сущностью или кластером сущностей.

    Attributes:
        edge_id:     Уникальный ID гиперребра
        entity:      Центральная сущность-связка
        entity_type: Тип сущности (DISEASE, DRUG, ...)
        chunk_ids:   Множество чанков, упоминающих эту сущность
        topics:      Темы, пересекающиеся в этом гиперребре
        weight:      Сила связи (количество чанков, нормированное)
        community:   ID сообщества (если известно)
    """
    edge_id:     str
    entity:      str
    entity_type: str        = "OTHER"
    chunk_ids:   list[str]  = field(default_factory=list)
    topics:      list[str]  = field(default_factory=list)
    weight:      float      = 1.0
    community:   int        = -1


class HyperGraphBuilder:
    """
    Строит гипер-граф из GraphStore:
    - Для каждой сущности → создаёт гиперребро из всех chunk_ids этой сущности
    - Фильтрует малозначимые гиперрёбра (min_chunks)
    - Вычисляет cross-topic рёбра (наиболее ценные для глобального поиска)
    - Сохраняет в data/graph/hypergraph.json

    Args:
        min_chunks:      Минимальное число чанков для создания гиперребра
        min_topics:      Минимальное число тем для "cross-topic" гиперребра
        hypergraph_file: Путь к файлу хранения
    """

    def __init__(
        self,
        min_chunks:      int  = 2,
        min_topics:      int  = 1,
        hypergraph_file: Path = _HYPERGRAPH_FILE,
    ):
        self.min_chunks      = min_chunks
        self.min_topics      = min_topics
        self.hypergraph_file = hypergraph_file
        self._edges: dict[str, HyperEdge] = {}   # edge_id → HyperEdge

    # ── Публичный API ─────────────────────────────────────────────────────────

    def build_from_store(self, store: GraphStore) -> int:
        """
        Строит гипер-граф из GraphStore.
        Возвращает количество созданных гиперрёбер.
        """
        logger.info("HyperGraphBuilder: начинаем построение гипер-графа...")
        self._edges = {}

        g     = store.graph
        total = g.number_of_nodes()

        for i, (node, data) in enumerate(g.nodes(data=True)):
            chunk_ids = data.get("chunk_ids", [])
            topics    = data.get("topics",    [])
            label     = data.get("label",      node)
            etype     = data.get("type",      "OTHER")
            community = store.get_community_of(node) or -1

            # Фильтр по минимуму чанков и тем
            if len(chunk_ids) < self.min_chunks:
                continue
            if len(topics) < self.min_topics:
                continue

            edge_id = f"he_{node}"
            weight  = self._compute_weight(chunk_ids, topics)

            self._edges[edge_id] = HyperEdge(
                edge_id=edge_id,
                entity=label,
                entity_type=etype,
                chunk_ids=list(set(chunk_ids)),
                topics=list(set(topics)),
                weight=weight,
                community=community,
            )

            if (i + 1) % 100 == 0:
                logger.debug(f"  HyperGraph: {i+1}/{total} узлов обработано")

        # Добавляем составные гиперрёбра (пересечения тем)
        cross_edges = self._build_cross_topic_edges(store)
        self._edges.update(cross_edges)

        n = len(self._edges)
        logger.info(f"HyperGraphBuilder: создано {n} гиперрёбер")
        return n

    def build_from_chromadb(
        self,
        store:      GraphStore,
        chroma_path: str,
        collection:  str = "health_knowledge",
    ) -> int:
        """
        Дополнительно обогащает гипер-граф данными из ChromaDB
        (добавляет chunk_ids из источника).
        """
        self.build_from_store(store)

        try:
            import chromadb
            client = chromadb.PersistentClient(path=chroma_path)
            col    = client.get_or_create_collection(collection)

            # Для каждого гиперребра пытаемся найти дополнительные чанки в ChromaDB
            enriched = 0
            for edge in self._edges.values():
                try:
                    result = col.query(
                        query_texts=[edge.entity],
                        n_results=10,
                        include=["documents", "metadatas"],
                    )
                    extra_ids = result.get("ids", [[]])[0] or []
                    existing  = set(edge.chunk_ids)
                    new_ids   = [cid for cid in extra_ids if cid not in existing]
                    if new_ids:
                        edge.chunk_ids.extend(new_ids)
                        enriched += 1
                except Exception:
                    pass

            logger.info(f"HyperGraphBuilder: {enriched} гиперрёбер обогащены из ChromaDB")

        except Exception as e:
            logger.warning(f"HyperGraphBuilder: ChromaDB недоступна — {e}")

        return len(self._edges)

    def save(self) -> None:
        """Сохраняет гипер-граф в JSON."""
        self.hypergraph_file.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "edges": [asdict(e) for e in self._edges.values()],
            "meta": {
                "total_edges":      len(self._edges),
                "min_chunks_filter": self.min_chunks,
                "min_topics_filter": self.min_topics,
            }
        }
        self.hypergraph_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info(f"HyperGraphBuilder: сохранено {len(self._edges)} рёбер → {self.hypergraph_file}")

    def load(self) -> bool:
        """Загружает гипер-граф из JSON. Возвращает True если успешно."""
        if not self.hypergraph_file.exists():
            logger.info(f"HyperGraphBuilder: файл не найден ({self.hypergraph_file})")
            return False
        try:
            data = json.loads(self.hypergraph_file.read_text(encoding="utf-8"))
            self._edges = {}
            for e in data.get("edges", []):
                edge = HyperEdge(**e)
                self._edges[edge.edge_id] = edge
            logger.info(f"HyperGraphBuilder: загружено {len(self._edges)} гиперрёбер")
            return True
        except Exception as ex:
            logger.error(f"HyperGraphBuilder: ошибка загрузки — {ex}")
            return False

    # ── Запросы ───────────────────────────────────────────────────────────────

    def get_edges_for_entity(self, entity_name: str) -> list[HyperEdge]:
        """Возвращает гиперрёбра, содержащие данную сущность."""
        q = entity_name.strip().lower()
        return [
            e for e in self._edges.values()
            if q in e.entity.lower()
        ]

    def get_edges_for_chunk(self, chunk_id: str) -> list[HyperEdge]:
        """Возвращает все гиперрёбра, включающие данный chunk_id."""
        return [
            e for e in self._edges.values()
            if chunk_id in e.chunk_ids
        ]

    def get_top_edges(self, top_k: int = 20, cross_topic_only: bool = False) -> list[HyperEdge]:
        """
        Возвращает наиболее значимые гиперрёбра (по weight).
        cross_topic_only: только те, что связывают ≥2 темы.
        """
        edges = list(self._edges.values())
        if cross_topic_only:
            edges = [e for e in edges if len(e.topics) >= 2]
        edges.sort(key=lambda e: e.weight, reverse=True)
        return edges[:top_k]

    def get_chunk_context(self, chunk_ids: list[str], top_k: int = 5) -> list[HyperEdge]:
        """
        Для набора chunk_ids возвращает гиперрёбра, наиболее релевантные
        этому набору (по пересечению chunk_ids).
        Используется graph_retriever для обогащения контекста.
        """
        query_set = set(chunk_ids)
        scored    = []
        for edge in self._edges.values():
            overlap = len(query_set & set(edge.chunk_ids))
            if overlap > 0:
                score = overlap / max(len(edge.chunk_ids), 1)
                scored.append((score * edge.weight, edge))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in scored[:top_k]]

    def search_by_topic(self, topic: str) -> list[HyperEdge]:
        """Возвращает гиперрёбра, пересекающиеся с данной темой."""
        return [e for e in self._edges.values() if topic in e.topics]

    def find_connecting_edges(
        self, chunk_ids_a: list[str], chunk_ids_b: list[str]
    ) -> list[HyperEdge]:
        """
        Находит гиперрёбра, соединяющие два набора чанков.
        Используется для поиска концептуальных мостов между документами.
        """
        set_a = set(chunk_ids_a)
        set_b = set(chunk_ids_b)
        return [
            e for e in self._edges.values()
            if set_a & set(e.chunk_ids) and set_b & set(e.chunk_ids)
        ]

    def stats(self) -> dict:
        """Базовая статистика гипер-графа."""
        all_chunks   = set()
        all_topics   = set()
        cross_topic  = 0
        type_counts: dict[str, int] = defaultdict(int)

        for e in self._edges.values():
            all_chunks.update(e.chunk_ids)
            all_topics.update(e.topics)
            type_counts[e.entity_type] += 1
            if len(e.topics) >= 2:
                cross_topic += 1

        return {
            "total_edges":       len(self._edges),
            "total_chunks":      len(all_chunks),
            "total_topics":      len(all_topics),
            "cross_topic_edges": cross_topic,
            "entity_types":      dict(type_counts),
            "avg_chunks_per_edge": round(
                sum(len(e.chunk_ids) for e in self._edges.values()) / max(len(self._edges), 1), 2
            ),
        }

    # ── Внутренние методы ─────────────────────────────────────────────────────

    def _compute_weight(self, chunk_ids: list[str], topics: list[str]) -> float:
        """
        Вес гиперребра: чем больше чанков и тем — тем важнее.
        Нормируем в [0, 1] логарифмически.
        """
        import math
        n_chunks = len(set(chunk_ids))
        n_topics = len(set(topics))
        chunk_score = math.log1p(n_chunks) / math.log1p(20)   # насыщение при ~20 чанках
        topic_score = math.log1p(n_topics) / math.log1p(5)    # насыщение при ~5 темах
        return round(min(1.0, 0.6 * chunk_score + 0.4 * topic_score), 3)

    def _build_cross_topic_edges(self, store: GraphStore) -> dict[str, "HyperEdge"]:
        """
        Строит составные гиперрёбра для пар тем, связанных через общие сущности.
        Такие рёбра наиболее ценны для global search.
        """
        # Собираем entity → {topics}
        entity_topics: dict[str, set] = defaultdict(set)
        entity_chunks: dict[str, set] = defaultdict(set)

        for node, data in store.graph.nodes(data=True):
            topics    = data.get("topics",    [])
            chunk_ids = data.get("chunk_ids", [])
            label     = data.get("label",      node)
            if len(topics) >= 2:
                entity_topics[label].update(topics)
                entity_chunks[label].update(chunk_ids)

        cross_edges = {}
        for entity, topics in entity_topics.items():
            if len(topics) < 2:
                continue
            edge_id = f"he_cross_{entity.lower().replace(' ', '_')}"
            chunk_ids = list(entity_chunks[entity])
            if len(chunk_ids) < self.min_chunks:
                continue
            weight = self._compute_weight(chunk_ids, list(topics))
            etype  = store.graph.nodes.get(entity.lower(), {}).get("type", "CONCEPT")
            cross_edges[edge_id] = HyperEdge(
                edge_id=edge_id,
                entity=entity,
                entity_type=etype,
                chunk_ids=chunk_ids,
                topics=list(topics),
                weight=weight + 0.1,   # бонус за cross-topic
                community=store.get_community_of(entity.lower()) or -1,
            )

        logger.debug(f"  HyperGraph: {len(cross_edges)} cross-topic рёбер создано")
        return cross_edges
