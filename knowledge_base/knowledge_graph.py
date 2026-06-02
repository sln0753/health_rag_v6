# health_knowledge_system/knowledge_base/knowledge_graph.py
# Граф знаний на NetworkX с Personalized PageRank для HippoRAG-поиска.
# Загружается из SQLite (triple_extractor), PPR находит связанные узлы по запросу.

import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loguru import logger

try:
    import networkx as nx
    HAS_NETWORKX = True
except ImportError:
    HAS_NETWORKX = False
    logger.warning("networkx не установлен: pip install networkx")

from knowledge_base.triple_extractor import get_triple_extractor, Triple


class KnowledgeGraph:
    """
    Граф знаний на базе NetworkX.
    Узлы — сущности (субъекты/объекты триплетов).
    Рёбра — предикаты с весами и ссылками на chunk_id.

    Personalized PageRank (PPR) находит наиболее связанные
    с запросом узлы, которые затем маппятся на чанки ChromaDB.
    """

    def __init__(self):
        if not HAS_NETWORKX:
            raise ImportError("Установи networkx: pip install networkx")
        self.graph: nx.DiGraph = nx.DiGraph()
        # Маппинг: entity_name → список chunk_id (из каких чанков упоминается)
        self._entity_chunks: dict[str, set[str]] = {}
        logger.info("KnowledgeGraph инициализирован")

    def build(self, topic: Optional[str] = None):
        """Строит граф из триплетов в SQLite."""
        extractor = get_triple_extractor()
        triples = extractor.load_all(topic=topic)

        self.graph.clear()
        self._entity_chunks.clear()

        for t in triples:
            s = t.subject.lower().strip()
            o = t.obj.lower().strip()
            p = t.predicate.lower().strip()

            # Добавляем узлы
            if s not in self.graph:
                self.graph.add_node(s, label=t.subject)
            if o not in self.graph:
                self.graph.add_node(o, label=t.obj)

            # Добавляем ребро (или увеличиваем вес если уже есть)
            if self.graph.has_edge(s, o):
                self.graph[s][o]["weight"] += 1
                self.graph[s][o]["predicates"].add(p)
            else:
                self.graph.add_edge(s, o, weight=1, predicates={p})

            # Привязываем сущности к чанкам
            self._entity_chunks.setdefault(s, set()).add(t.chunk_id)
            self._entity_chunks.setdefault(o, set()).add(t.chunk_id)

        logger.info(
            f"Граф построен: {self.graph.number_of_nodes()} узлов, "
            f"{self.graph.number_of_edges()} рёбер, "
            f"{len(triples)} триплетов"
        )

    def find_seed_nodes(self, query_entities: list[str], top_k: int = 5) -> list[str]:
        """Находит начальные узлы графа по совпадению с сущностями запроса."""
        seeds = []
        query_lower = [e.lower().strip() for e in query_entities]

        for node in self.graph.nodes():
            for qe in query_lower:
                # Точное совпадение или вхождение
                if qe == node or qe in node or node in qe:
                    seeds.append(node)
                    break

        return seeds[:top_k]

    def personalized_pagerank(
        self,
        seed_nodes: list[str],
        alpha: float = 0.85,
        top_k: int = 20,
    ) -> list[tuple[str, float]]:
        """
        Запускает Personalized PageRank от seed_nodes.
        Возвращает top_k узлов с их PPR-весами.
        """
        if not seed_nodes or self.graph.number_of_nodes() == 0:
            return []

        # Персонализированный вектор: равномерно по seed-узлам
        valid_seeds = [n for n in seed_nodes if n in self.graph]
        if not valid_seeds:
            return []

        personalization = {node: 0.0 for node in self.graph.nodes()}
        weight_per_seed = 1.0 / len(valid_seeds)
        for seed in valid_seeds:
            personalization[seed] = weight_per_seed

        try:
            ppr_scores = nx.pagerank(
                self.graph,
                alpha=alpha,
                personalization=personalization,
                weight="weight",
                max_iter=100,
            )
        except nx.PowerIterationFailedConvergence:
            logger.warning("PPR не сошёлся, используем базовый PageRank")
            ppr_scores = nx.pagerank(self.graph, alpha=alpha, weight="weight")

        # Сортируем по убыванию score
        sorted_nodes = sorted(ppr_scores.items(), key=lambda x: x[1], reverse=True)
        return sorted_nodes[:top_k]

    def get_chunks_for_nodes(self, nodes: list[tuple[str, float]]) -> list[tuple[str, float]]:
        """
        Маппит узлы графа → chunk_id с агрегированным PPR-весом.
        Возвращает список (chunk_id, score), отсортированный по score.
        """
        chunk_scores: dict[str, float] = {}
        for node_name, score in nodes:
            for chunk_id in self._entity_chunks.get(node_name, set()):
                chunk_scores[chunk_id] = chunk_scores.get(chunk_id, 0.0) + score

        return sorted(chunk_scores.items(), key=lambda x: x[1], reverse=True)

    @property
    def is_empty(self) -> bool:
        return self.graph.number_of_nodes() == 0


_kg_instance: Optional[KnowledgeGraph] = None


def get_knowledge_graph(topic: Optional[str] = None, rebuild: bool = False) -> KnowledgeGraph:
    """Возвращает глобальный экземпляр KnowledgeGraph, строит при первом вызове."""
    global _kg_instance
    if _kg_instance is None or rebuild:
        _kg_instance = KnowledgeGraph()
        _kg_instance.build(topic=topic)
    return _kg_instance
