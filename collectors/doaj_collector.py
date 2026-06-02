# health_knowledge_system/collectors/doaj_collector.py
# Collector for DOAJ (Directory of Open Access Journals).
# Uses the DOAJ public article search API.

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

DOAJ_API_URL  = "https://doaj.org/api/search/articles/{query}"
DOAJ_BASE_URL = "https://doaj.org/article"


class DoajCollector:
    """
    Searches the DOAJ article index for open-access journal articles.
    Skips records without an abstract.
    """

    def __init__(self, delay: float = 0.3, timeout: int = 15):
        self.delay   = delay
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (compatible; HealthKnowledgeBot/1.0; "
                "mailto:sln0753@gmail.com)"
            ),
            "Accept": "application/json",
        })

    def search(self, query: str, max_results: int = 20, topic: str = "") -> list[dict]:
        """
        Search DOAJ articles and return up to max_results records.

        Args:
            query:       Search query string.
            max_results: Maximum number of results to return.
            topic:       Topic label stored in every returned record.

        Returns:
            List of dicts with keys: text, title, url, topic, extra.
        """
        logger.info(f"DoajCollector: query={query!r}, max_results={max_results}")

        url = DOAJ_API_URL.format(query=requests.utils.quote(query))
        params = {
            "page":     1,
            "pageSize": max_results,
        }

        try:
            resp = self._session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            time.sleep(self.delay)
        except Exception as e:
            http_status = 0
            if hasattr(e, "response") and e.response is not None:
                http_status = e.response.status_code
            logger.error(f"DoajCollector request failed: {e}")
            log_failure(
                topic=topic, source_type="doaj",
                url=url, name=query,
                reason=str(e), http_status=http_status,
            )
            return []

        try:
            data = resp.json()
        except Exception as e:
            logger.error(f"DoajCollector JSON parse error: {e}")
            log_failure(
                topic=topic, source_type="doaj",
                url=url, name=query,
                reason=f"JSON parse error: {e}", http_status=resp.status_code,
            )
            return []

        results_raw = data.get("results") or []
        records: list[dict] = []

        for item in results_raw:
            bibjson  = item.get("bibjson") or {}
            abstract = (bibjson.get("abstract") or "").strip()
            if not abstract:
                continue

            # Title
            title_raw = bibjson.get("title") or ""
            title = title_raw.strip() if isinstance(title_raw, str) else " ".join(title_raw).strip()

            # Authors
            author_list = bibjson.get("author") or []
            authors = ", ".join(
                a.get("name") or f"{a.get('firstname', '')} {a.get('lastname', '')}".strip()
                for a in author_list
                if isinstance(a, dict)
            )

            # Journal metadata
            journal_info = bibjson.get("journal") or {}
            journal = (journal_info.get("title") or "").strip()
            year    = str(bibjson.get("year") or "")

            # DOI
            doi = ""
            for id_entry in (bibjson.get("identifier") or []):
                if isinstance(id_entry, dict) and id_entry.get("type") == "doi":
                    doi = id_entry.get("id", "")
                    break

            # URL: prefer fulltext link, fall back to DOAJ article page
            art_url = ""
            for link in (bibjson.get("link") or []):
                if isinstance(link, dict) and link.get("type") == "fulltext":
                    art_url = link.get("url", "")
                    break
            if not art_url:
                item_id = item.get("id") or ""
                art_url = f"{DOAJ_BASE_URL}/{item_id}" if item_id else ""

            text = (
                f"Title: {title}\n"
                f"Authors: {authors}\n"
                f"Journal: {journal} ({year})\n\n"
                f"Abstract: {abstract}"
            )

            records.append({
                "text":  text,
                "title": title,
                "url":   art_url,
                "topic": topic,
                "extra": {
                    "year":    year,
                    "journal": journal,
                    "authors": authors,
                    "doi":     doi,
                },
            })

            logger.success(f"  + DOAJ: {title[:70]!r}")

        logger.info(f"DoajCollector: {len(records)} records returned for {query!r}")
        return records
