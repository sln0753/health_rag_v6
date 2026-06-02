# health_knowledge_system/collectors/biorxiv_collector.py
# Collector for bioRxiv preprints.
# Uses the bioRxiv REST API with client-side keyword filtering.

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

# Date range wide enough to cover all relevant preprints
DATE_FROM = "2020-01-01"
DATE_TO   = "2026-12-31"
API_BASE  = "https://api.biorxiv.org/details/biorxiv"
PAGE_SIZE = 100  # max per API call


class BiorxivCollector:
    """
    Fetches recent bioRxiv preprints and filters them client-side by query terms.
    The API does not support free-text search; we paginate through results and
    match the query against title and abstract locally.
    """

    def __init__(self, delay: float = 0.3, timeout: int = 20, max_pages: int = 30):
        self.delay     = delay
        self.timeout   = timeout
        self.max_pages = max_pages  # макс. страниц по 100 записей = 3000 препринтов
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (compatible; HealthKnowledgeBot/1.0; "
                "mailto:sln0753@gmail.com)"
            )
        })

    def _fetch_page(self, cursor: int, topic: str, query: str) -> list[dict] | None:
        """Fetch a single page of results from the bioRxiv API."""
        url = f"{API_BASE}/{DATE_FROM}/{DATE_TO}/{cursor}/json"
        try:
            resp = self._session.get(url, timeout=self.timeout)
            resp.raise_for_status()
            time.sleep(self.delay)
            return resp.json().get("collection") or []
        except Exception as e:
            http_status = 0
            if hasattr(e, "response") and e.response is not None:
                http_status = e.response.status_code
            logger.error(f"BiorxivCollector page fetch failed (cursor={cursor}): {e}")
            log_failure(
                topic=topic, source_type="biorxiv",
                url=url, name=query,
                reason=str(e), http_status=http_status,
            )
            return None

    def search(self, query: str, max_results: int = 20, topic: str = "") -> list[dict]:
        """
        Search bioRxiv preprints by filtering title/abstract against query terms.

        Args:
            query:       Search query string (space-separated keywords).
            max_results: Maximum number of matching records to return.
            topic:       Topic label stored in every returned record.

        Returns:
            List of dicts with keys: text, title, url, topic, extra.
        """
        logger.info(f"BiorxivCollector: query={query!r}, max_results={max_results}")

        keywords = [kw.lower() for kw in query.split() if kw]
        records:  list[dict] = []
        cursor = 0
        pages_fetched = 0

        while len(records) < max_results and pages_fetched < self.max_pages:
            page = self._fetch_page(cursor, topic=topic, query=query)

            if page is None:
                break
            if not page:
                logger.debug("BiorxivCollector: no more pages")
                break

            for item in page:
                abstract = (item.get("abstract") or "").strip()
                title    = (item.get("title")    or "").strip()

                if not abstract:
                    continue

                combined = (title + " " + abstract).lower()
                if not all(kw in combined for kw in keywords):
                    continue

                doi      = (item.get("doi")      or "").strip()
                authors  = (item.get("authors")  or "").strip()
                category = (item.get("category") or "").strip()
                date     = (item.get("date")     or "").strip()
                art_url  = f"https://www.biorxiv.org/content/{doi}" if doi else ""

                text = (
                    f"Title: {title}\n"
                    f"Authors: {authors}\n"
                    f"Category: {category}\n"
                    f"Date: {date}\n"
                    f"DOI: {doi}\n\n"
                    f"Abstract: {abstract}"
                )

                records.append({
                    "text":  text,
                    "title": title,
                    "url":   art_url,
                    "topic": topic,
                    "extra": {
                        "doi":      doi,
                        "category": category,
                        "date":     date,
                        "authors":  authors,
                    },
                })

                logger.success(f"  + bioRxiv: {title[:70]!r}")

                if len(records) >= max_results:
                    break

            cursor += PAGE_SIZE
            pages_fetched += 1
            if pages_fetched >= self.max_pages:
                logger.warning(
                    f"BiorxivCollector: достигнут лимит {self.max_pages} страниц "
                    f"({self.max_pages * PAGE_SIZE} препринтов) для запроса {query!r}"
                )

        logger.info(f"BiorxivCollector: {len(records)} records returned for {query!r} "
                    f"(просмотрено {pages_fetched} страниц)")
        return records
