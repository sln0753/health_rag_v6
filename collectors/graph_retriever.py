# health_knowledge_system/collectors/graph_retriever.py
# GraphRAG retriever: три режима поиска — local, global, hypergraph.
# Объединяет результаты векторного поиска ChromaDB с контекстом из графа знаний.
#
# Использование:
#   from collectors.graph_retriever import GraphRetriever
#   retriever = GraphRetriever()
#   retriever.load()
#   context = retriever.local_search("что такое инсулинорезистентность?")
#   context = retriever.global_search("какова роль митохондрий в метаболизме?")
#   context = retriever.hypergraph_search("связь между воспалением и диабетом")

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from loguru import logger

from collectors.graph_store import GraphStore
from collectors.hypergraph_builder import HyperGraphBuilder


# ── Настройки по умолчанию ────────────────────────────────────────────────────
_DEFAULT_CHROMA_PATH = str(
    Path(__file__).resolve().parent.parent / "data" / "chroma"
)
_DEFAULT_COLLECTION = "health_knowledge"
_MAX_CONTEXT_CHARS  = 8000   # лимит символов итогового контекста


@dataclass
class RetrievalResult:
    """Результат GraphRAG-поиска, готовый для передачи в LLM."""
    mode:          str             # "local" | "global" | "hypergraph" | "hybrid"
    query:         str
    chunks:        list[str]       = field(default_factory=list)   # тексты чанков
    chunk_ids:     list[str]       = field(default_factory=list)   # ID чанков
    graph_context: str             = ""    # описание подграфа / сообщества
    entities:      list[str]       = field(default_factory=list)   # найденные сущности
    communities:   list[int]       = field(default_factory=list)   # ID сообществ
    formatted:     str             = ""    # готовый текст для LLM


class GraphRetriever:
    """
    Три режима GraphRAG-поиска:

    LOCAL  — находит сущности в запросе → строит подграф соседей →
             возвращает чанки из узлов-соседей + граф как контекст.

    GLOBAL — определяет релевантные сообщества (communities) →
             возвращает агрегированный контекст по каждому сообществу.

    HYPERGRAPH — находит гиперрёбра, релевантные запросу →
                 возвращает чанки из всех документов гиперребра (multi-doc).

    HYBRID — local + hypergraph, объединение контекста (рекомендуется).

    Args:
        store:       GraphStore (создаётся автоматически если None)
        hgb:         HyperGraphBuilder (создаётся автоматически если None)
        chroma_path: Путь к ChromaDB
        collection:  Имя коллекции ChromaDB
        n_vector:    Сколько чанков брать из векторного поиска
        n_graph:     Сколько чанков брать из граф-поиска
    """

    def __init__(
        self,
        store:       Optional[GraphStore]        = None,
        hgb:         Optional[HyperGraphBuilder] = None,
        chroma_path: Optional[str]               = None,
        collection:  str                         = _DEFAULT_COLLECTION,
        n_vector:    int                         = 5,
        n_graph:     int                         = 5,
    ):
        self.store      = store or GraphStore()
        self.hgb        = hgb   or HyperGraphBuilder()
        self.collection = collection
        self.n_vector   = n_vector
        self.n_graph    = n_graph

        self._chroma_path   = chroma_path or os.environ.get("RAG_CHROMA_DIR", _DEFAULT_CHROMA_PATH)
        self._chroma_client = None
        self._chroma_col    = None
        self._loaded        = False

    # ── Инициализация ─────────────────────────────────────────────────────────

    def load(self) -> None:
        """Загружает граф и гипер-граф из файлов."""
        self.store.load()
        self.hgb.load()
        self._loaded = True
        logger.info(
            f"GraphRetriever: загружен граф {self.store.graph.number_of_nodes()} узлов, "
            f"{len(self.hgb._edges)} гиперрёбер"
        )

    # ── Публичный API ─────────────────────────────────────────────────────────

    def local_search(self, query: str, topic: Optional[str] = None) -> RetrievalResult:
        """
        LOCAL поиск: сущности запроса → подграф соседей → релевантные чанки.

        1. Ищем сущности в запросе через graph_store.search_entities()
        2. Для каждой — берём соседей depth=2
        3. Собираем chunk_ids из узлов-соседей
        4. Загружаем тексты чанков из ChromaDB
        5. Формируем граф-контекст (entities + edges)
        """
        self._ensure_loaded()
        logger.info(f"GraphRetriever LOCAL: «{query[:80]}»")

        # 1. Поиск сущностей
        entities = self.store.search_entities(query, top_k=5)
        if not entities:
            logger.info("  LOCAL: сущности не найдены, fallback → vector only")
            return self._vector_only(query, mode="local")

        # 2. Подграфы соседей
        all_chunk_ids: list[str] = []
        graph_parts: list[str]   = []
        found_entities: list[str]  = []
        found_communities: list[int] = []

        for ent in entities[:3]:
            subgraph = self.store.get_neighbors(ent["name"], depth=2, max_nodes=30)
            chunk_ids = self._collect_chunk_ids_from_subgraph(subgraph)
            all_chunk_ids.extend(chunk_ids)

            community_id = self.store.get_community_of(ent["name"])
            if community_id is not None:
                found_communities.append(community_id)

            found_entities.append(ent["name"])
            graph_parts.append(self._format_subgraph(subgraph))

        # 3. Добавляем vector-search чанки
        vector_chunks = self._vector_search(query, topic=topic, n=self.n_vector)
        vector_ids    = [c["id"] for c in vector_chunks]
        all_chunk_ids = list(dict.fromkeys(all_chunk_ids + vector_ids))  # дедупликация

        # 4. Загружаем тексты чанков
        chunk_texts = self._fetch_chunk_texts(all_chunk_ids[:self.n_graph + self.n_vector])

        graph_context = "\n\n".join(graph_parts[:2])

        result = RetrievalResult(
            mode="local",
            query=query,
            chunks=chunk_texts,
            chunk_ids=all_chunk_ids,
            graph_context=graph_context,
            entities=found_entities,
            communities=found_communities,
        )
        result.formatted = self._format_result(result)
        return result

    def global_search(self, query: str) -> RetrievalResult:
        """
        GLOBAL поиск: сообщества → агрегированный контекст.

        1. Определяем релевантные сообщества через vector-поиск
        2. Для каждого сообщества — берём все сущности
        3. Формируем сводку сообщества
        4. Добавляем vector-search чанки
        """
        self._ensure_loaded()
        logger.info(f"GraphRetriever GLOBAL: «{query[:80]}»")

        # 1. Vector поиск для определения релевантных чанков
        vector_chunks = self._vector_search(query, n=self.n_vector)
        if not vector_chunks:
            return self._vector_only(query, mode="global")

        # 2. Определяем сообщества через chunk_ids
        relevant_communities: dict[int, list] = {}
        for chunk in vector_chunks:
            cid     = chunk["id"]
            # Ищем сущности, ссылающиеся на этот чанк
            for node, data in self.store.graph.nodes(data=True):
                if cid in data.get("chunk_ids", []):
                    comm_id = self.store.get_community_of(node)
                    if comm_id is not None:
                        if comm_id not in relevant_communities:
                            relevant_communities[comm_id] = []
                        relevant_communities[comm_id].append(
                            data.get("label", node)
                        )

        # 3. Формируем контекст сообществ
        community_summaries = []
        for comm_id, members in list(relevant_communities.items())[:3]:
            all_members = self.store.get_community_members(comm_id)
            summary     = self._summarize_community(comm_id, all_members)
            community_summaries.append(summary)

        graph_context = "\n\n".join(community_summaries)

        result = RetrievalResult(
            mode="global",
            query=query,
            chunks=[c["text"] for c in vector_chunks],
            chunk_ids=[c["id"] for c in vector_chunks],
            graph_context=graph_context,
            communities=list(relevant_communities.keys()),
        )
        result.formatted = self._format_result(result)
        return result

    def hypergraph_search(self, query: str, topic: Optional[str] = None) -> RetrievalResult:
        """
        HYPERGRAPH поиск: гиперрёбра → multi-doc контекст.

        1. Ищем сущности запроса в гипер-графе
        2. Находим гиперрёбра с наибольшим пересечением
        3. Загружаем chunk_ids из этих рёбер (multi-document)
        4. Дополняем vector-search
        """
        self._ensure_loaded()
        logger.info(f"GraphRetriever HYPERGRAPH: «{query[:80]}»")

        # 1. Поиск гиперрёбер по сущностям
        words    = [w.strip() for w in query.split() if len(w) > 3]
        he_edges = []
        for word in words:
            edges = self.hgb.get_edges_for_entity(word)
            he_edges.extend(edges)

        # Дополняем top cross-topic рёбрами
        top_edges = self.hgb.get_top_edges(top_k=10, cross_topic_only=True)
        all_edges  = list({e.edge_id: e for e in he_edges + top_edges}.values())
        all_edges.sort(key=lambda e: e.weight, reverse=True)

        # 2. Собираем chunk_ids из рёбер
        hyper_chunk_ids: list[str] = []
        hyper_entities:  list[str] = []
        for edge in all_edges[:5]:
            hyper_chunk_ids.extend(edge.chunk_ids)
            hyper_entities.append(f"{edge.entity} ({edge.entity_type})")

        # 3. Vector search
        vector_chunks = self._vector_search(query, topic=topic, n=self.n_vector)
        vector_ids    = [c["id"] for c in vector_chunks]

        # Используем HyperGraph для поиска связей между vector и hyper чанками
        connecting = self.hgb.find_connecting_edges(hyper_chunk_ids, vector_ids)
        for edge in connecting:
            hyper_chunk_ids.extend(edge.chunk_ids)

        all_ids    = list(dict.fromkeys(hyper_chunk_ids + vector_ids))
        chunk_texts = self._fetch_chunk_texts(all_ids[:self.n_graph + self.n_vector])

        # Граф-контекст: описание гиперрёбер
        graph_context = self._format_hyperedges(all_edges[:5])

        result = RetrievalResult(
            mode="hypergraph",
            query=query,
            chunks=chunk_texts,
            chunk_ids=all_ids,
            graph_context=graph_context,
            entities=hyper_entities,
        )
        result.formatted = self._format_result(result)
        return result

    def hybrid_search(self, query: str, topic: Optional[str] = None) -> RetrievalResult:
        """
        HYBRID поиск: local + hypergraph, объединение контекста.
        Рекомендуется как основной режим.
        """
        self._ensure_loaded()
        logger.info(f"GraphRetriever HYBRID: «{query[:80]}»")

        local_res  = self.local_search(query, topic=topic)
        hyper_res  = self.hypergraph_search(query, topic=topic)

        # Объединяем чанки без дубликатов
        all_ids   = list(dict.fromkeys(local_res.chunk_ids + hyper_res.chunk_ids))
        all_texts = list(dict.fromkeys(local_res.chunks + hyper_res.chunks))

        graph_ctx = ""
        if local_res.graph_context:
            graph_ctx += "=== Graph Context ===\n" + local_res.graph_context
        if hyper_res.graph_context:
            graph_ctx += "\n\n=== HyperGraph Context ===\n" + hyper_res.graph_context

        result = RetrievalResult(
            mode="hybrid",
            query=query,
            chunks=all_texts[: self.n_vector + self.n_graph],
            chunk_ids=all_ids,
            graph_context=graph_ctx,
            entities=list(dict.fromkeys(local_res.entities + hyper_res.entities)),
            communities=local_res.communities,
        )
        result.formatted = self._format_result(result)
        return result

    # ── Вспомогательные методы ────────────────────────────────────────────────

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.load()

    def _get_collection(self):
        if self._chroma_col is not None:
            return self._chroma_col
        try:
            import chromadb
            self._chroma_client = chromadb.PersistentClient(path=self._chroma_path)
            self._chroma_col    = self._chroma_client.get_or_create_collection(self.collection)
            return self._chroma_col
        except Exception as e:
            logger.error(f"GraphRetriever: ChromaDB недоступна — {e}")
            return None

    def _vector_search(
        self, query: str, topic: Optional[str] = None, n: int = 5
    ) -> list[dict]:
        """Векторный поиск в ChromaDB. Возвращает [{"id": str, "text": str}]."""
        col = self._get_collection()
        if col is None:
            return []
        try:
            kwargs: dict = {"query_texts": [query], "n_results": n, "include": ["documents"]}
            if topic:
                kwargs["where"] = {"topic": topic}
            result    = col.query(**kwargs)
            ids       = result.get("ids",       [[]])[0] or []
            docs      = result.get("documents", [[]])[0] or []
            return [{"id": i, "text": d} for i, d in zip(ids, docs) if d]
        except Exception as e:
            logger.error(f"GraphRetriever: vector search error — {e}")
            return []

    def _fetch_chunk_texts(self, chunk_ids: list[str]) -> list[str]:
        """Загружает тексты чанков из ChromaDB по ID."""
        col = self._get_collection()
        if col is None or not chunk_ids:
            return []
        try:
            result = col.get(ids=chunk_ids, include=["documents"])
            return [d for d in (result.get("documents") or []) if d]
        except Exception as e:
            logger.error(f"GraphRetriever: fetch_chunk_texts error — {e}")
            return []

    def _collect_chunk_ids_from_subgraph(self, subgraph: dict) -> list[str]:
        """Извлекает chunk_ids из структуры подграфа."""
        ids = []
        for node in subgraph.get("nodes", []):
            key = node["name"].strip().lower()
            if self.store.graph.has_node(key):
                ids.extend(self.store.graph.nodes[key].get("chunk_ids", []))
        return ids

    def _vector_only(self, query: str, mode: str) -> RetrievalResult:
        """Fallback: только vector search без граф-контекста."""
        chunks = self._vector_search(query, n=self.n_vector + self.n_graph)
        result = RetrievalResult(
            mode=mode,
            query=query,
            chunks=[c["text"] for c in chunks],
            chunk_ids=[c["id"] for c in chunks],
        )
        result.formatted = self._format_result(result)
        return result

    # ── Форматирование контекста ──────────────────────────────────────────────

    def _format_subgraph(self, subgraph: dict) -> str:
        """Форматирует подграф как читаемый текст."""
        center = subgraph.get("center", "")
        nodes  = subgraph.get("nodes", [])
        edges  = subgraph.get("edges", [])

        lines = [f"Entity: {center}"]
        if nodes:
            node_list = ", ".join(
                f"{n['name']} ({n['type']})" for n in nodes[:8]
            )
            lines.append(f"Related: {node_list}")
        if edges:
            edge_list = "; ".join(
                f"{e['src']} {e['rel']} {e['tgt']}" for e in edges[:6]
            )
            lines.append(f"Relations: {edge_list}")
        return "\n".join(lines)

    def _summarize_community(self, comm_id: int, members: list[dict]) -> str:
        """Формирует текстовую сводку сообщества."""
        if not members:
            return ""
        by_type: dict[str, list] = {}
        for m in members:
            t = m.get("type", "OTHER")
            by_type.setdefault(t, []).append(m["name"])

        lines = [f"Community #{comm_id}:"]
        for etype, names in sorted(by_type.items()):
            lines.append(f"  {etype}: {', '.join(names[:5])}")
        return "\n".join(lines)

    def _format_hyperedges(self, edges) -> str:
        """Форматирует гиперрёбра как читаемый текст."""
        lines = []
        for e in edges:
            topics_str = ", ".join(e.topics[:3]) if e.topics else "—"
            lines.append(
                f"HyperEdge [{e.entity_type}] «{e.entity}»: "
                f"topics={topics_str}, docs={len(e.chunk_ids)}, weight={e.weight:.2f}"
            )
        return "\n".join(lines)

    def _format_result(self, result: RetrievalResult) -> str:
        """Формирует итоговый контекст для LLM."""
        parts = []

        if result.graph_context:
            parts.append(f"[Graph Context]\n{result.graph_context}")

        if result.chunks:
            chunk_block = "\n\n---\n\n".join(result.chunks)
            parts.append(f"[Retrieved Documents]\n{chunk_block}")

        formatted = "\n\n".join(parts)

        # Обрезаем до лимита
        if len(formatted) > _MAX_CONTEXT_CHARS:
            formatted = formatted[:_MAX_CONTEXT_CHARS] + "\n...[обрезано]"

        return formatted
