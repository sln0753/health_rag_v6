# health_knowledge_system/collectors/graph_store.py
# NetworkX-граф знаний с персистентностью в JSON и обнаружением сообществ (Louvain).
# Хранит сущности как узлы, связи как рёбра.
# Файлы данных: data/graph/graph.json, data/graph/communities.json
#
# Использование:
#   from collectors.graph_store import GraphStore
#   store = GraphStore()
#   store.load()
#   store.add_entity(entity)
#   store.add_relation(relation)
#   store.save()
#   communities = store.get_communities()

import json
import os
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Optional

import networkx as nx
from loguru import logger

from collectors.graph_extractor import Entity, Relation


# ── Путь к файлам данных ──────────────────────────────────────────────────────
_DATA_DIR = Path(os.environ.get(
    "RAG_DATA_DIR",
    Path(__file__).resolve().parent.parent / "data"
)) / "graph"

_GRAPH_FILE       = _DATA_DIR / "graph.json"
_COMMUNITIES_FILE = _DATA_DIR / "communities.json"


class GraphStore:
    """
    Персистентный граф знаний на базе NetworkX.

    - Узлы: сущности (Entity) с атрибутами type, description, topics, chunk_ids
    - Рёбра: связи (Relation) с атрибутами relation, weight, chunk_ids
    - Сохранение/загрузка: JSON (node-link формат)
    - Обнаружение сообществ: алгоритм Louvain (python-louvain)

    Дедупликация:
    - Если узел уже есть — объединяем chunk_ids и topics
    - Если ребро уже есть — усредняем weight, объединяем chunk_ids
    """

    def __init__(self, graph_file: Path = _GRAPH_FILE):
        self.graph_file       = graph_file
        self.communities_file = graph_file.parent / "communities.json"
        self._graph: nx.DiGraph = nx.DiGraph()
        self._communities: dict[str, int] = {}   # node_name → community_id

    # ── Загрузка / сохранение ────────────────────────────────────────────────

    def load(self) -> bool:
        """Загружает граф из JSON. Возвращает True если файл найден."""
        if not self.graph_file.exists():
            logger.info(f"GraphStore: файл не найден, начинаем с чистого графа ({self.graph_file})")
            return False
        try:
            data = json.loads(self.graph_file.read_text(encoding="utf-8"))
            self._graph = nx.node_link_graph(data, directed=True, multigraph=False)
            logger.info(
                f"GraphStore: загружен граф {self._graph.number_of_nodes()} узлов, "
                f"{self._graph.number_of_edges()} рёбер"
            )
            # Загружаем сообщества если есть
            if self.communities_file.exists():
                self._communities = json.loads(
                    self.communities_file.read_text(encoding="utf-8")
                )
                logger.info(f"GraphStore: {len(self._communities)} сообществ загружено")
            return True
        except Exception as e:
            logger.error(f"GraphStore: ошибка загрузки — {e}")
            self._graph = nx.DiGraph()
            return False

    def save(self) -> None:
        """Сохраняет граф и сообщества в JSON."""
        self.graph_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = nx.node_link_data(self._graph, edges="links")
            self.graph_file.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            logger.info(
                f"GraphStore: сохранён граф {self._graph.number_of_nodes()} узлов, "
                f"{self._graph.number_of_edges()} рёбер → {self.graph_file}"
            )
            if self._communities:
                self.communities_file.write_text(
                    json.dumps(self._communities, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        except Exception as e:
            logger.error(f"GraphStore: ошибка сохранения — {e}")

    # ── Добавление данных ────────────────────────────────────────────────────

    def add_entity(self, entity: Entity) -> None:
        """
        Добавляет сущность как узел. Если узел уже существует — мержит атрибуты.
        Ключ узла: нормализованное имя сущности (lowercase, без лишних пробелов).
        """
        key = _normalize(entity.name)
        if not key:
            return

        if self._graph.has_node(key):
            # Обновляем существующий узел
            node = self._graph.nodes[key]
            existing_chunks = set(node.get("chunk_ids", []))
            existing_topics = set(node.get("topics", []))
            existing_chunks.add(entity.chunk_id)
            existing_topics.add(entity.topic)
            node["chunk_ids"] = list(existing_chunks)
            node["topics"]    = list(existing_topics)
            # Дополняем description если был пустым
            if not node.get("description") and entity.description:
                node["description"] = entity.description
        else:
            self._graph.add_node(
                key,
                label=entity.name,          # оригинальное написание
                type=entity.type,
                description=entity.description,
                chunk_ids=[entity.chunk_id] if entity.chunk_id else [],
                topics=[entity.topic]       if entity.topic    else [],
            )

    def add_relation(self, relation: Relation) -> None:
        """
        Добавляет связь как ребро. Если ребро уже существует — усредняет weight.
        Узлы-источники и цели должны существовать (иначе пропускается).
        """
        src = _normalize(relation.source)
        tgt = _normalize(relation.target)
        if not src or not tgt or src == tgt:
            return
        if not self._graph.has_node(src) or not self._graph.has_node(tgt):
            return

        if self._graph.has_edge(src, tgt):
            edge = self._graph.edges[src, tgt]
            # Усредняем weight
            old_w = edge.get("weight", 0.7)
            edge["weight"] = round((old_w + relation.weight) / 2, 3)
            # Добавляем тип связи если отличается
            existing_rels = set(edge.get("relations", [edge.get("relation", "")]))
            existing_rels.add(relation.relation)
            edge["relations"] = list(existing_rels)
            # Мержим chunk_ids
            cids = set(edge.get("chunk_ids", []))
            if relation.chunk_id:
                cids.add(relation.chunk_id)
            edge["chunk_ids"] = list(cids)
        else:
            self._graph.add_edge(
                src, tgt,
                relation=relation.relation,
                relations=[relation.relation],
                weight=relation.weight,
                chunk_ids=[relation.chunk_id] if relation.chunk_id else [],
            )

    def add_extraction_batch(
        self,
        entities:  list[Entity],
        relations: list[Relation],
    ) -> tuple[int, int]:
        """
        Пакетное добавление сущностей и связей.
        Возвращает (добавлено_узлов, добавлено_рёбер).
        """
        nodes_before = self._graph.number_of_nodes()
        edges_before = self._graph.number_of_edges()

        for e in entities:
            self.add_entity(e)
        for r in relations:
            self.add_relation(r)

        new_nodes = self._graph.number_of_nodes() - nodes_before
        new_edges = self._graph.number_of_edges() - edges_before
        return new_nodes, new_edges

    # ── Запросы к графу ──────────────────────────────────────────────────────

    def get_neighbors(
        self,
        entity_name: str,
        depth:       int = 2,
        max_nodes:   int = 50,
    ) -> dict:
        """
        Возвращает подграф вокруг сущности (BFS до указанной глубины).

        Returns:
            {
              "center": str,
              "nodes": [{"name": str, "type": str, "description": str}, ...],
              "edges": [{"src": str, "rel": str, "tgt": str, "weight": float}, ...]
            }
        """
        key = _normalize(entity_name)
        if not self._graph.has_node(key):
            # Попробуем частичное совпадение
            key = self._find_closest(entity_name)
            if not key:
                return {"center": entity_name, "nodes": [], "edges": []}

        # BFS
        visited = {key}
        frontier = {key}
        for _ in range(depth):
            next_frontier = set()
            for n in frontier:
                next_frontier.update(self._graph.successors(n))
                next_frontier.update(self._graph.predecessors(n))
            next_frontier -= visited
            visited.update(next_frontier)
            frontier = next_frontier
            if len(visited) >= max_nodes:
                break

        visited = list(visited)[:max_nodes]
        subgraph = self._graph.subgraph(visited)

        nodes = []
        for n in subgraph.nodes():
            d = subgraph.nodes[n]
            nodes.append({
                "name":        d.get("label", n),
                "type":        d.get("type", "OTHER"),
                "description": d.get("description", ""),
                "topics":      d.get("topics", []),
            })

        edges = []
        for src, tgt, d in subgraph.edges(data=True):
            edges.append({
                "src":    self._graph.nodes[src].get("label", src),
                "rel":    d.get("relation", ""),
                "tgt":    self._graph.nodes[tgt].get("label", tgt),
                "weight": d.get("weight", 0.7),
            })

        return {"center": entity_name, "nodes": nodes, "edges": edges}

    def find_entity(self, name: str) -> Optional[dict]:
        """Находит сущность по имени (точное или частичное совпадение)."""
        key = _normalize(name)
        if self._graph.has_node(key):
            d = self._graph.nodes[key]
            return {"name": d.get("label", key), **d}
        close = self._find_closest(name)
        if close:
            d = self._graph.nodes[close]
            return {"name": d.get("label", close), **d}
        return None

    def search_entities(self, query: str, top_k: int = 10) -> list[dict]:
        """Простой текстовый поиск сущностей по имени и описанию."""
        q = query.lower()
        results = []
        for node, data in self._graph.nodes(data=True):
            label = data.get("label", node).lower()
            desc  = data.get("description", "").lower()
            score = 0.0
            if q in label:
                score += 1.0 if label == q else 0.7
            if q in desc:
                score += 0.3
            if score > 0:
                results.append({"name": data.get("label", node), "score": score, **data})
        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:top_k]

    # ── Сообщества ──────────────────────────────────────────────────────────

    def compute_communities(self) -> dict[int, list[str]]:
        """
        Запускает алгоритм Louvain для обнаружения сообществ.
        Требует: pip install python-louvain

        Returns:
            {community_id: [node_name, ...]}
        """
        if self._graph.number_of_nodes() < 2:
            logger.warning("GraphStore: граф слишком мал для обнаружения сообществ")
            return {}

        try:
            import community as community_louvain  # python-louvain
            undirected = self._graph.to_undirected()
            partition  = community_louvain.best_partition(undirected)
            self._communities = {
                node: comm_id for node, comm_id in partition.items()
            }
            # Группируем по community_id
            grouped: dict[int, list[str]] = defaultdict(list)
            for node, comm_id in partition.items():
                label = self._graph.nodes[node].get("label", node)
                grouped[comm_id].append(label)
            logger.info(f"GraphStore: обнаружено {len(grouped)} сообществ")
            return dict(grouped)

        except ImportError:
            # Fallback: weakly connected components
            logger.warning("python-louvain не установлен, используем connected components")
            grouped = defaultdict(list)
            undirected = self._graph.to_undirected()
            for i, comp in enumerate(nx.connected_components(undirected)):
                for node in comp:
                    label = self._graph.nodes[node].get("label", node)
                    grouped[i].append(label)
                    self._communities[node] = i
            return dict(grouped)

    def get_community_of(self, entity_name: str) -> Optional[int]:
        """Возвращает ID сообщества для сущности (или None если не вычислено)."""
        key = _normalize(entity_name)
        return self._communities.get(key)

    def get_community_members(self, community_id: int) -> list[dict]:
        """Возвращает все сущности в сообществе."""
        members = []
        for node, comm_id in self._communities.items():
            if comm_id == community_id and self._graph.has_node(node):
                d = self._graph.nodes[node]
                members.append({
                    "name":        d.get("label", node),
                    "type":        d.get("type", "OTHER"),
                    "description": d.get("description", ""),
                })
        return members

    # ── Статистика ───────────────────────────────────────────────────────────

    def stats(self) -> dict:
        """Возвращает базовую статистику графа."""
        type_counts: dict[str, int] = defaultdict(int)
        for _, d in self._graph.nodes(data=True):
            type_counts[d.get("type", "OTHER")] += 1

        return {
            "nodes":       self._graph.number_of_nodes(),
            "edges":       self._graph.number_of_edges(),
            "communities": len(set(self._communities.values())),
            "node_types":  dict(type_counts),
            "is_dag":      nx.is_directed_acyclic_graph(self._graph),
            "density":     round(nx.density(self._graph), 4),
        }

    # ── Вспомогательные ─────────────────────────────────────────────────────

    def _find_closest(self, name: str) -> Optional[str]:
        """Ищет узел по частичному совпадению имени."""
        q = _normalize(name)
        for node in self._graph.nodes():
            if q in node or node in q:
                return node
        return None

    @property
    def graph(self) -> nx.DiGraph:
        """Прямой доступ к NetworkX графу (для сложных запросов)."""
        return self._graph


# ── Утилиты ───────────────────────────────────────────────────────────────────

def _normalize(name: str) -> str:
    """Нормализует имя сущности: lowercase, strip, заменяет пробелы."""
    return name.strip().lower().replace("  ", " ")
