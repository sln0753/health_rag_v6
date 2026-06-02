# health_knowledge_system/health_rag_v3/collectors/core_collector.py
# Сборщик научных статей из CORE (core.ac.uk) — 449 млн открытых публикаций.
# Преимущество перед PubMed: полные тексты статей, не только абстракты.
# API key: регистрация на core.ac.uk/services/api → CORE_API_KEY в .env

import os
import time
from typing import Optional
from loguru import logger
from collectors.failure_logger import log_failure

try:
    import requests
except ImportError:
    requests = None


BASE_URL = "https://api.core.ac.uk/v3"

# Минимальная длина текста чтобы считать документ полезным
MIN_TEXT_CHARS = 500


class CoreCollector:
    """
    Сборщик статей из CORE API v3.

    Приоритет контента:
    1. fullText (полный текст — когда есть)
    2. abstract (абстракт — fallback)

    Лимиты бесплатного API:
    - 500 запросов / месяц
    - до 100 результатов на запрос

    Использование:
        col = CoreCollector()
        docs = col.search("mitochondria aging", max_results=100, topic="mitochondria")
    """

    def __init__(
        self,
        api_key:  Optional[str] = None,
        delay:    float = 0.5,
        timeout:  int   = 20,
        min_text: int   = MIN_TEXT_CHARS,
    ):
        self.api_key  = api_key or os.getenv("CORE_API_KEY", "")
        self.delay    = delay
        self.timeout  = timeout
        self.min_text = min_text

        if not self.api_key:
            logger.warning("CoreCollector: CORE_API_KEY не задан — запросы будут отклонены")

        self._session = None

    def _get_session(self) -> "requests.Session":
        if self._session is None:
            import requests as req
            self._session = req.Session()
            self._session.headers.update({
                "Authorization": f"Bearer {self.api_key}",
                "User-Agent": "HealthKnowledgeBot/1.0 (mailto:sln0753@gmail.com)",
            })
        return self._session

    def search(
        self,
        query:       str,
        max_results: int = 100,
        topic:       str = "",
        full_text_only: bool = False,
    ) -> list[dict]:
        """
        Поиск статей в CORE.

        Args:
            query:          Поисковый запрос (на английском лучше)
            max_results:    Максимум результатов (до 100)
            topic:          Тема для метаданных
            full_text_only: Возвращать только статьи с полным текстом

        Returns:
            Список dict: text, title, url, extra
        """
        if not self.api_key:
            logger.error("CoreCollector: нет API ключа")
            return []

        session = self._get_session()
        params  = {
            "q":      query,
            "limit":  min(max_results, 100),
            "fields": "title,abstract,fullText,yearPublished,doi,authors,downloadUrl,sourceFulltextUrls,citationCount,enrichments",
        }

        try:
            resp = session.get(
                f"{BASE_URL}/search/works",
                params=params,
                timeout=self.timeout,
            )
            resp.raise_for_status()
        except Exception as e:
            logger.error(f"CoreCollector: HTTP ошибка для «{query}»: {e}")
            log_failure(source_type="core", url=query, reason=str(e))
            return []

        # Логируем заголовки квот
        quota_headers = {k: v for k, v in resp.headers.items()
                         if any(x in k.lower() for x in ["rate", "limit", "quota", "remaining"])}
        if quota_headers:
            logger.info(f"CoreCollector quota headers: {quota_headers}")

        data    = resp.json()
        results = data.get("results", [])
        total   = data.get("totalHits", 0)
        logger.debug(f"CoreCollector «{query}»: {total:,} всего, получено {len(results)}")

        docs = []
        for work in results:
            doc = self._parse_work(work, topic, full_text_only)
            if doc:
                docs.append(doc)
            time.sleep(self.delay)

        logger.info(f"CoreCollector «{query[:50]}»: {len(docs)}/{len(results)} документов")
        return docs

    def _parse_work(self, work: dict, topic: str, full_text_only: bool) -> Optional[dict]:
        """Преобразует запись CORE в унифицированный формат."""
        title      = (work.get("title") or "").strip()
        abstract   = (work.get("abstract") or "").strip()
        fulltext   = (work.get("fullText") or "").strip()
        year       = work.get("yearPublished") or ""
        doi        = work.get("doi") or ""
        dl_url     = work.get("downloadUrl") or ""
        citations  = work.get("citationCount") or work.get("enrichments", {}).get("citationCount") or ""

        # Авторы
        authors_raw = work.get("authors") or []
        authors = ", ".join(
            a.get("name", "") for a in authors_raw[:5] if a.get("name")
        )
        if len(authors_raw) > 5:
            authors += " et al."

        # URL: doi → downloadUrl → пустой
        url = f"https://doi.org/{doi}" if doi else dl_url

        # Выбираем лучший доступный текст
        if fulltext and len(fulltext) >= self.min_text:
            text = self._build_text(title, authors, year, abstract, fulltext)
            has_fulltext = True
        elif abstract and len(abstract) >= self.min_text:
            if full_text_only:
                return None
            text = self._build_text(title, authors, year, abstract, fulltext="")
            has_fulltext = False
        else:
            return None  # текст слишком короткий

        if not title:
            return None

        return {
            "text":  text,
            "title": title,
            "url":   url,
            "extra": {
                "year":           str(year),
                "journal":        "CORE",
                "authors":        authors,
                "doi":            doi,
                "has_fulltext":   str(has_fulltext),
                "citation_count": str(citations) if citations != "" else "",
                "abstract":       abstract[:1500],
                "source_type":    "core",
            },
        }

    @staticmethod
    def _build_text(
        title:    str,
        authors:  str,
        year:     str,
        abstract: str,
        fulltext: str,
    ) -> str:
        """Собирает текст документа для индексации."""
        parts = [f"Title: {title}"]
        if authors:
            parts.append(f"Authors: {authors}")
        if year:
            parts.append(f"Year: {year}")
        parts.append("")  # пустая строка
        if abstract:
            parts.append(f"Abstract:\n{abstract}")
        if fulltext:
            parts.append(f"\nFull text:\n{fulltext}")
        return "\n".join(parts)
