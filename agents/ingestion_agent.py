# health_knowledge_system/agents/ingestion_agent.py
# Агент загрузки данных в базу знаний.
# Принимает тексты из коллекторов, чанкует их и индексирует в ChromaDB.

import hashlib
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import Union
from loguru import logger

# Добавляем корень проекта в путь
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from knowledge_base.chunker import get_chunker
from knowledge_base.vector_store import get_vector_store
from knowledge_base.toc_extractor import get_toc_extractor, TOC_MODEL
from knowledge_base.triple_extractor import get_triple_extractor
from collectors.wikipedia_collector import WikiArticle
from collectors.pubmed_collector import PubMedArticle


@dataclass
class IngestionResult:
    """Результат загрузки одного документа."""
    doc_id:      str
    title:       str
    source:      str
    topic:       str
    chunks_added: int
    skipped:     bool = False


class IngestionAgent:
    """
    Агент загрузки документов в базу знаний.

    Принимает статьи из любых коллекторов,
    разбивает на чанки и сохраняет в ChromaDB с метаданными.
    Автоматически дедублирует — один и тот же документ
    не будет добавлен дважды.
    """

    def __init__(
        self,
        extract_triples: bool = True,
        extract_toc:     bool = True,
        toc_mode:        str = "llm",  # off | fast | llm
        toc_model:    str = TOC_MODEL,
        triple_model: str = "qwen3.5:9b",
    ):
        self.chunker          = get_chunker()
        self.store            = get_vector_store()
        self.extract_triples  = extract_triples
        self.extract_toc      = extract_toc and toc_mode != "off"
        self.toc_mode         = toc_mode if self.extract_toc else "off"
        self.toc_extractor    = (
            get_toc_extractor(model=toc_model) if self.extract_toc else None
        )
        self.triple_extractor = get_triple_extractor(model=triple_model) if extract_triples else None
        toc_log = "выкл" if not self.extract_toc else self.toc_mode
        logger.info(
            f"IngestionAgent готов (триплеты: {'вкл' if extract_triples else 'выкл'}, "
            f"toc={toc_log}, triple={triple_model if extract_triples else 'off'})"
        )

    def ingest_wikipedia(self, article: WikiArticle) -> IngestionResult:
        """Загружает статью из Wikipedia."""
        doc_id = self._make_doc_id("wiki", article.lang, article.title)

        metadata = {
            "source":   "wikipedia",
            "topic":    article.topic,
            "lang":     article.lang,
            "url":      article.url,
            "title":    article.title,
        }

        return self._ingest_text(
            text=article.text,
            doc_id=doc_id,
            title=article.title,
            metadata=metadata,
        )

    def ingest_pubmed(self, article: PubMedArticle) -> IngestionResult:
        """Загружает статью из PubMed."""
        doc_id = self._make_doc_id("pubmed", article.pmid)

        metadata = {
            "source":  "pubmed",
            "topic":   article.topic,
            "lang":    "en",
            "url":     article.url,
            "title":   article.title,
            "journal": article.journal,
            "year":    article.year,
            "pmid":    article.pmid,
        }

        return self._ingest_text(
            text=article.full_text,
            doc_id=doc_id,
            title=article.title,
            metadata=metadata,
        )

    def ingest_raw(
        self,
        text:     str,
        title:    str,
        source:   str,
        topic:    str,
        url:      str = "",
        extra:    dict = None,
    ) -> IngestionResult:
        """
        Загружает произвольный текст.
        Удобно для PDF, DOCX и других источников.
        """
        doc_id = self._make_doc_id(source, title)
        metadata = {
            "source": source,
            "topic":  topic,
            "title":  title,
            "url":    url,
            **(extra or {}),
        }
        return self._ingest_text(text, doc_id, title, metadata)

    def ingest_batch_wikipedia(
        self,
        articles: list[WikiArticle],
    ) -> list[IngestionResult]:
        """Пакетная загрузка статей Wikipedia."""
        results = []
        for i, article in enumerate(articles, 1):
            logger.info(f"[{i}/{len(articles)}] Wikipedia: {article.title}")
            result = self.ingest_wikipedia(article)
            results.append(result)
        self._print_summary(results, "Wikipedia")
        return results

    def ingest_batch_pubmed(
        self,
        articles: list[PubMedArticle],
    ) -> list[IngestionResult]:
        """Пакетная загрузка статей PubMed."""
        results = []
        for i, article in enumerate(articles, 1):
            logger.info(f"[{i}/{len(articles)}] PubMed: {article.title[:60]}")
            result = self.ingest_pubmed(article)
            results.append(result)
        self._print_summary(results, "PubMed")
        return results

    # ─── Внутренние методы ───────────────────────────────────────────────────

    def _ingest_text(
        self,
        text:     str,
        doc_id:   str,
        title:    str,
        metadata: dict,
    ) -> IngestionResult:
        """Общая логика чанкинга и индексации."""
        source = metadata.get("source", "unknown")
        topic  = metadata.get("topic", "unknown")

        if not text or len(text.strip()) < 100:
            logger.warning(f"Слишком короткий текст: '{title}'")
            return IngestionResult(doc_id, title, source, topic, 0, skipped=True)

        # Разбиваем на чанки
        chunks = self.chunker.chunk(text, doc_id=doc_id, metadata=metadata)

        if not chunks:
            return IngestionResult(doc_id, title, source, topic, 0, skipped=True)

        # Загружаем только маленькие чанки (small) в векторную базу.
        # Большие (large) используются как контекст при ответах.
        small_chunks = [c for c in chunks if c.chunk_type == "small"]
        large_chunks = [c for c in chunks if c.chunk_type == "large"]

        added_ids = self.store.add_batch(
            texts=[c.text for c in small_chunks],
            metadatas=[c.metadata for c in small_chunks],
            doc_id=doc_id,
        )

        # Большие чанки тоже сохраняем — как дополнительный контекст
        if large_chunks:
            large_meta = [{**c.metadata, "chunk_type": "large"} for c in large_chunks]
            self.store.add_batch(
                texts=[c.text for c in large_chunks],
                metadatas=large_meta,
                doc_id=doc_id,
            )

        # Извлекаем триплеты для Knowledge Graph (только small чанки)
        if self.extract_triples and self.triple_extractor:
            if not self.triple_extractor.has_triples(doc_id):
                total_triples = 0
                for chunk in small_chunks:
                    chunk_id = f"{doc_id}_{chunk.index}"
                    n = self.triple_extractor.extract_and_save(
                        text=chunk.text,
                        doc_id=doc_id,
                        chunk_id=chunk_id,
                        topic=topic,
                    )
                    total_triples += n
                logger.debug(f"  Триплеты для '{title[:40]}': {total_triples} извлечено")

        # Генерируем и сохраняем TOC — один раз при загрузке документа
        toc_text = ""
        if self.extract_toc and self.toc_extractor:
            title_for_toc = metadata.get("title", "")
            if self.toc_mode == "fast":
                toc_text = self.toc_extractor.extract_fast(text, title=title_for_toc)
            else:
                toc_text = self.toc_extractor.extract(text, title=title_for_toc)
        if toc_text:
            toc_meta = {
                **metadata,
                "chunk_type": "toc",
                "doc_id":     doc_id,
            }
            self.store.add(
                text=f"[TOC] {metadata.get('title', '')}\n{toc_text}",
                metadata=toc_meta,
                doc_id=doc_id,
            )
            logger.debug(f"TOC сохранён для '{title[:50]}'")

        total_added = len(added_ids)
        logger.debug(
            f"'{title[:50]}': {len(chunks)} чанков → {total_added} добавлено"
        )

        return IngestionResult(
            doc_id=doc_id,
            title=title,
            source=source,
            topic=topic,
            chunks_added=total_added,
        )

    @staticmethod
    def _make_doc_id(*parts: str) -> str:
        """Создаёт уникальный ID документа из набора строк."""
        combined = "_".join(str(p).lower().replace(" ", "_") for p in parts)
        return hashlib.md5(combined.encode()).hexdigest()

    @staticmethod
    def _print_summary(results: list[IngestionResult], label: str):
        """Выводит итог загрузки."""
        added   = sum(r.chunks_added for r in results)
        skipped = sum(1 for r in results if r.skipped)
        docs    = len(results) - skipped
        logger.info(
            f"=== {label}: загружено {docs} документов, "
            f"{added} чанков, пропущено {skipped} ==="
        )
