# health_knowledge_system/collectors/europe_pmc_collector.py
# Collector for Europe PMC — open-access biomedical literature.
# Uses the Europe PMC REST search API.

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

BASE_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
ARTICLE_URL = "https://europepmc.org/article/{source}/{id}"


class EuropePMCCollector:
    """
    Searches Europe PMC for articles matching a query.
    Returns structured records with title, abstract, authors, journal metadata.
    """

    def __init__(self, delay: float = 0.4, timeout: int = 15):
        self.delay   = delay
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (compatible; HealthKnowledgeBot/1.0; "
                "mailto:sln0753@gmail.com)"
            )
        })

    def search(self, query: str, max_results: int = 20, topic: str = "") -> list[dict]:
        """
        Search Europe PMC and return up to max_results records.

        Args:
            query:       Search query string.
            max_results: Maximum number of results to return.
            topic:       Topic label stored in every returned record.

        Returns:
            List of dicts with keys: text, title, url, topic, extra.
        """
        url = BASE_URL
        params = {
            "query":      query,
            "format":     "json",
            "resultType": "core",
            "pageSize":   max_results,
        }

        logger.info(f"EuropePMCCollector: query={query!r}, max_results={max_results}")

        try:
            resp = self._session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            time.sleep(self.delay)
        except Exception as e:
            http_status = 0
            if hasattr(e, "response") and e.response is not None:
                http_status = e.response.status_code
            logger.error(f"EuropePMCCollector request failed: {e}")
            log_failure(
                topic=topic, source_type="europe_pmc",
                url=url, name=query,
                reason=str(e), http_status=http_status,
            )
            return []

        try:
            data = resp.json()
        except Exception as e:
            logger.error(f"EuropePMCCollector JSON parse error: {e}")
            log_failure(
                topic=topic, source_type="europe_pmc",
                url=url, name=query,
                reason=f"JSON parse error: {e}", http_status=resp.status_code,
            )
            return []

        results_raw = (
            data.get("resultList", {}).get("result") or []
        )

        records: list[dict] = []

        for item in results_raw:
            abstract = (item.get("abstractText") or "").strip()
            if not abstract:
                continue

            title   = (item.get("title") or "").strip().rstrip(".")
            pmid    = item.get("pmid", "")
            pmcid   = item.get("pmcid", "")
            source  = item.get("source", "MED")
            item_id = item.get("id", pmid or pmcid)
            year    = str(item.get("pubYear", ""))
            journal = (item.get("journalTitle") or item.get("journalInfo", {}).get("journal", {}).get("title", "")).strip()

            author_list = item.get("authorList", {}).get("author") or []
            authors = ", ".join(
                a.get("fullName") or f"{a.get('lastName', '')} {a.get('initials', '')}".strip()
                for a in author_list
            )

            article_url = ARTICLE_URL.format(source=source, id=item_id)

            text = (
                f"Title: {title}\n"
                f"Authors: {authors}\n"
                f"Journal: {journal} ({year})\n"
                f"PMID: {pmid}\n\n"
                f"Abstract: {abstract}"
            )

            records.append({
                "text":  text,
                "title": title,
                "url":   article_url,
                "topic": topic,
                "extra": {
                    "year":      year,
                    "journal":   journal,
                    "pmid":      pmid,
                    "pmcid":     pmcid,
                    "source_db": source,
                },
            })

            logger.success(f"  + Europe PMC: {title[:70]!r}")

        logger.info(f"EuropePMCCollector: {len(records)} records returned for {query!r}")
        return records
