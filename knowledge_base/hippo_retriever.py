# health_knowledge_system/knowledge_base/hippo_retriever.py
# HippoRAG-ретривер: гибридный поиск вектор + Personalized PageRank.
#
# Алгоритм:
# 1. Векторный поиск → топ-K чанков (стандартный RAG)
# 2. Извлечение сущностей из запроса через LLM
# 3. Поиск seed-узлов в Knowledge Graph
# 4. PPR распространяется по графу → находит связанные чанки
# 5. Слияние результатов вектора и PPR с взвешенным ранжированием

import sys
import json
import re
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loguru import logger
from core.llm_router import get_router
from knowledge_base.vector_store import get_vector_store
from knowledge_base.knowledge_graph import get_knowledge_graph

# ─── Промпт извлечения сущностей из запроса ──────────────────────────────────

ENTITY_SYSTEM = """Ты — экстрактор именованных сущностей. Извлекаешь ключевые
концепты из вопроса в именительном падеже. Отвечай только JSON-массивом строк."""

ENTITY_PROMPT = """Извлеки ключевые концепты и именованные сущности из запроса.
Сущности в именительном падеже (кто? что?).

Запрос: {query}

Ответь ТОЛЬКО JSON-массивом (максимум 8 сущностей):
["Сущность 1", "Сущность 2", ...]"""


class HippoRetriever:
    """
    Ретривер в стиле HippoRAG:
    комбинирует векторный поиск с Personalized PageRank по графу знаний.
    """

    def __init__(
        self,
        model: str = "qwen3.5:9b",
        vector_weight: float = 0.4,
        graph_weight: float = 0.6,
        topic: Optional[str] = None,
    ):
        self.model         = model
        self.vector_weight = vector_weight
        self.graph_weight  = graph_weight
        self.topic         = topic
        self.router        = get_router()
        self.store         = get_vector_store()

    def _extract_query_entities(self, query: str) -> list[str]:
        """Извлекает сущности из запроса через LLM."""
        try:
            raw = self.router.complete_with_model(
                model_name=self.model,
                prompt=ENTITY_PROMPT.format(query=query),
                system_prompt=ENTITY_SYSTEM,
                temperature=0.1,
                max_tokens=200,
            )
            match = re.search(r'\[.*?\]', raw, re.DOTALL)
            if match:
                entities = json.loads(match.group())
                return [str(e).strip() for e in entities if e]
        except Exception as e:
            logger.debug(f"Ошибка извлечения сущностей: {e}")
        return []

    def retrieve(
        self,
        query: str,
        n_results: int = 6,
        ppr_top_k: int = 20,
        alpha: float = 0.85,
    ) -> list[dict]:
        """
        Гибридный поиск: вектор + PPR.

        Returns:
            Список чанков {text, score, metadata} отсортированный по релевантности.
        """
        # ── Шаг 1: Векторный поиск ───────────────────────────────────────────
        vector_results = self.store.search(
            query, n_results=n_results, topic_filter=self.topic
        )
        vector_chunk_ids = {
            r["metadata"].get("chunk_id", r["metadata"].get("doc_id", "")): r["score"]
            for r in vector_results
        }

        # ── Шаг 2: PPR по графу знаний ───────────────────────────────────────
        kg = get_knowledge_graph(topic=self.topic)

        if kg.is_empty:
            logger.debug("Граф знаний пуст — используем только векторный поиск")
            return vector_results

        # Извлекаем сущности из запроса
        query_entities = self._extract_query_entities(query)
        logger.debug(f"Сущности запроса: {query_entities}")

        # Находим seed-узлы в графе
        seeds = kg.find_seed_nodes(query_entities, top_k=5)

        # Если seed не найдены — добавляем узлы из векторного поиска
        if not seeds:
            # Берём ключевые слова запроса как запасные seed
            words = [w.lower() for w in re.findall(r'\w{4,}', query)]
            seeds = kg.find_seed_nodes(words, top_k=5)

        ppr_chunk_scores: dict[str, float] = {}
        if seeds:
            ppr_nodes = kg.personalized_pagerank(seeds, alpha=alpha, top_k=ppr_top_k)
            ppr_chunks = kg.get_chunks_for_nodes(ppr_nodes)
            # Нормализуем PPR-скоры
            if ppr_chunks:
                max_ppr = ppr_chunks[0][1]
                ppr_chunk_scores = {
                    cid: score / max_ppr
                    for cid, score in ppr_chunks
                }
            logger.debug(f"PPR: {len(seeds)} seeds → {len(ppr_chunk_scores)} чанков")

        # ── Шаг 3: Слияние и ранжирование ────────────────────────────────────
        all_chunk_ids = set(vector_chunk_ids.keys()) | set(ppr_chunk_scores.keys())
        combined: dict[str, float] = {}
        for cid in all_chunk_ids:
            v_score = vector_chunk_ids.get(cid, 0.0)
            p_score = ppr_chunk_scores.get(cid, 0.0)
            combined[cid] = self.vector_weight * v_score + self.graph_weight * p_score

        # Сортируем по комбинированному скору
        ranked = sorted(combined.items(), key=lambda x: x[1], reverse=True)

        # ── Шаг 4: Собираем финальные чанки из ChromaDB ──────────────────────
        # Сначала берём уже загруженные из vector_results
        result_map = {
            r["metadata"].get("chunk_id", r["metadata"].get("doc_id", "")): r
            for r in vector_results
        }

        # Для PPR-чанков которых нет в vector_results — загружаем из ChromaDB
        missing_ids = [cid for cid, _ in ranked[:n_results] if cid not in result_map]
        if missing_ids:
            try:
                fetched = self.store.collection.get(
                    ids=missing_ids,
                    include=["documents", "metadatas"],
                )
                for fid, doc, meta in zip(
                    fetched["ids"], fetched["documents"], fetched["metadatas"]
                ):
                    result_map[fid] = {"text": doc, "score": combined.get(fid, 0.0), "metadata": meta}
            except Exception as e:
                logger.debug(f"Ошибка загрузки PPR-чанков: {e}")

        # Финальный список
        final = []
        for cid, score in ranked[:n_results]:
            if cid in result_map:
                item = dict(result_map[cid])
                item["score"] = round(score, 4)
                final.append(item)

        logger.info(
            f"HippoRetriever: вектор={len(vector_results)}, "
            f"PPR-seeds={len(seeds)}, итого={len(final)}"
        )
        return final

    def get_context(self, query: str, n_results: int = 6) -> str:
        """Возвращает контекст для LLM в текстовом виде."""
        results = self.retrieve(query, n_results=n_results)
        if not results:
            return "Информация по данной теме не найдена в базе знаний."
        parts = []
        for i, r in enumerate(results, 1):
            source = r["metadata"].get("source", "?")
            topic  = r["metadata"].get("topic", "")
            parts.append(f"[{i}] ({source} | {topic})\n{r['text']}")
        return "\n\n".join(parts)


_retriever_instance: Optional[HippoRetriever] = None


def get_hippo_retriever(
    model: str = "qwen3.5:9b",
    topic: Optional[str] = None,
    rebuild_graph: bool = False,
) -> HippoRetriever:
    """Возвращает глобальный HippoRetriever с актуальным графом."""
    global _retriever_instance
    if _retriever_instance is None or rebuild_graph or _retriever_instance.topic != topic:
        # Пересобираем граф для новой темы
        get_knowledge_graph(topic=topic, rebuild=True)
        _retriever_instance = HippoRetriever(model=model, topic=topic)
    return _retriever_instance
