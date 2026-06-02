# health_knowledge_system/collectors/pubmed_collector.py
# Сбор научных абстрактов из PubMed по теме митохондрий.
# Использует NCBI E-utilities API — бесплатно, без ключей (лимит 3 запроса/сек).

import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Optional
from loguru import logger
import requests
from collectors.failure_logger import log_failure


@dataclass
class PubMedArticle:
    """Научная статья из PubMed."""
    pmid:     str
    title:    str
    abstract: str
    authors:  list[str]
    year:     str
    journal:  str
    url:      str
    topic:    str = "mitochondria"
    source:   str = "pubmed"

    @property
    def full_text(self) -> str:
        """Заголовок + абстракт для индексации."""
        authors_str = ", ".join(self.authors[:3])
        if len(self.authors) > 3:
            authors_str += " et al."
        return (
            f"Title: {self.title}\n"
            f"Authors: {authors_str}\n"
            f"Journal: {self.journal} ({self.year})\n\n"
            f"{self.abstract}"
        )


class PubMedCollector:
    """
    Сборщик научных абстрактов из PubMed.

    Использует NCBI E-utilities (esearch + efetch).
    Бесплатно, без регистрации, лимит 3 запроса/сек без ключа.

    Запросы подобраны для практической медицины митохондрий:
    связь с усталостью, спортом, старением, питанием.
    """

    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    # Поисковые запросы по теме митохондрий и здоровья
    HEALTH_QUERIES = [
        "mitochondria exercise health",
        "mitochondrial biogenesis physical activity",
        "mitochondria aging longevity",
        "mitochondrial dysfunction fatigue",
        "mitochondria nutrition diet",
        "CoQ10 mitochondria health",
        "NAD mitochondria aging",
        "mitochondria breathing meditation",
        "PGC1alpha exercise mitochondria",
        "mitochondria sleep recovery",
    ]

    def __init__(self, delay: float = 0.4, api_key: Optional[str] = None):
        """
        Args:
            delay:   Пауза между запросами (0.4s = безопасно без ключа)
            api_key: NCBI API ключ (опционально, увеличивает лимит до 10/сек)
        """
        self.delay = delay
        self.api_key = api_key
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "HealthKnowledgeBot/1.0 (educational)"
        })

    def _base_params(self) -> dict:
        params = {}
        if self.api_key:
            params["api_key"] = self.api_key
        return params

    def search_pmids(self, query: str, max_results: int = 10) -> list[str]:
        """
        Поиск PMID по запросу через esearch.

        Args:
            query:       Поисковый запрос
            max_results: Максимум результатов

        Returns:
            Список PMID
        """
        params = {
            **self._base_params(),
            "db":      "pubmed",
            "term":    query,
            "retmax":  max_results,
            "retmode": "json",
            "sort":    "relevance",
        }

        try:
            resp = self.session.get(
                f"{self.BASE_URL}/esearch.fcgi",
                params=params,
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            pmids = data.get("esearchresult", {}).get("idlist", [])
            logger.debug(f"PubMed '{query}': найдено {len(pmids)} статей")
            return pmids
        except Exception as e:
            logger.error(f"Ошибка поиска PubMed '{query}': {e}")
            log_failure(source_type="pubmed", url=query,
                        reason=f"esearch error: {e}")
            return []

    def fetch_article(self, pmid: str) -> Optional[PubMedArticle]:
        """
        Загружает абстракт одной статьи по PMID через efetch.

        Args:
            pmid: PubMed ID статьи

        Returns:
            PubMedArticle или None при ошибке
        """
        params = {
            **self._base_params(),
            "db":      "pubmed",
            "id":      pmid,
            "retmode": "xml",
            "rettype": "abstract",
        }

        try:
            resp = self.session.get(
                f"{self.BASE_URL}/efetch.fcgi",
                params=params,
                timeout=15,
            )
            resp.raise_for_status()
            return self._parse_xml(pmid, resp.text)
        except Exception as e:
            logger.error(f"Ошибка загрузки PMID {pmid}: {e}")
            log_failure(source_type="pubmed",
                        url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        reason=f"efetch error: {e}")
            return None

    def _parse_xml(self, pmid: str, xml_text: str) -> Optional[PubMedArticle]:
        """Парсинг XML ответа PubMed."""
        try:
            root = ET.fromstring(xml_text)
            article = root.find(".//PubmedArticle")
            if article is None:
                return None

            # Заголовок
            title_el = article.find(".//ArticleTitle")
            title = title_el.text or "" if title_el is not None else ""

            # Абстракт (может состоять из нескольких секций)
            abstract_texts = article.findall(".//AbstractText")
            abstract_parts = []
            for ab in abstract_texts:
                label = ab.get("Label", "")
                text  = ab.text or ""
                if label:
                    abstract_parts.append(f"{label}: {text}")
                else:
                    abstract_parts.append(text)
            abstract = " ".join(abstract_parts).strip()

            if not abstract:
                log_failure(source_type="pubmed",
                            url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                            name=title,
                            reason="нет абстракта")
                return None  # без абстракта статья бесполезна для RAG

            # Авторы
            authors = []
            for author in article.findall(".//Author"):
                last  = author.findtext("LastName", "")
                first = author.findtext("ForeName", "")
                if last:
                    authors.append(f"{last} {first}".strip())

            # Журнал и год
            journal = article.findtext(".//Journal/Title", "Unknown Journal")
            year_el = article.find(".//PubDate/Year")
            year = year_el.text if year_el is not None else "?"

            return PubMedArticle(
                pmid=pmid,
                title=title,
                abstract=abstract,
                authors=authors,
                year=year,
                journal=journal,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            )

        except ET.ParseError as e:
            logger.error(f"XML parse error PMID {pmid}: {e}")
            return None

    def collect_mitochondria(
        self,
        queries: Optional[list[str]] = None,
        max_per_query: int = 5,
    ) -> list[PubMedArticle]:
        """
        Собирает статьи по всем запросам о митохондриях.

        Args:
            queries:       Список запросов (по умолчанию HEALTH_QUERIES)
            max_per_query: Максимум статей на запрос

        Returns:
            Список уникальных статей (дедупликация по PMID)
        """
        queries = queries or self.HEALTH_QUERIES
        seen_pmids: set[str] = set()
        articles: list[PubMedArticle] = []

        for query in queries:
            pmids = self.search_pmids(query, max_per_query)
            time.sleep(self.delay)

            for pmid in pmids:
                if pmid in seen_pmids:
                    continue
                seen_pmids.add(pmid)

                article = self.fetch_article(pmid)
                if article:
                    articles.append(article)
                    logger.info(f"PubMed [{pmid}] '{article.title[:60]}...'")
                time.sleep(self.delay)

        logger.info(f"PubMed: собрано {len(articles)} уникальных статей")
        return articles
