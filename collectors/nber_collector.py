# health_knowledge_system/collectors/nber_collector.py
# Collector for NBER Working Papers.
# Uses the NBER public search API.

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

NBER_API_URL  = (
    "https://www.nber.org/api/v1/working_page_listing"
    "/contentType/working_paper/_/_/search"
)
NBER_BASE_URL = "https://www.nber.org"


class NberCollector:
    """
    Searches NBER working papers via the public API.
    Skips records without an abstract.
    """

    def __init__(self, delay: float = 0.5, timeout: int = 15):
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
        Search NBER working papers for query and return up to max_results records.

        Args:
            query:       Search query string.
            max_results: Maximum number of results to return.
            topic:       Topic label stored in every returned record.

        Returns:
            List of dicts with keys: text, title, url, topic, extra.
        """
        logger.info(f"NberCollector: query={query!r}, max_results={max_results}")

        params = {
            "page":    1,
            "perPage": max_results,
            "q":       query,
        }

        try:
            resp = self._session.get(NBER_API_URL, params=params, timeout=self.timeout)
            resp.raise_for_status()
            time.sleep(self.delay)
        except Exception as e:
            http_status = 0
            if hasattr(e, "response") and e.response is not None:
                http_status = e.response.status_code
            logger.error(f"NberCollector request failed: {e}")
            log_failure(
                topic=topic, source_type="nber",
                url=NBER_API_URL, name=query,
                reason=str(e), http_status=http_status,
            )
            return []

        try:
            data = resp.json()
        except Exception as e:
            logger.error(f"NberCollector JSON parse error: {e}")
            log_failure(
                topic=topic, source_type="nber",
                url=NBER_API_URL, name=query,
                reason=f"JSON parse error: {e}", http_status=resp.status_code,
            )
            return []

        results_raw = data.get("results") or []
        records: list[dict] = []

        for item in results_raw:
            abstract = (item.get("abstract") or "").strip()
            if not abstract:
                continue

            title      = (item.get("title") or "").strip().rstrip(".")
            url_suffix = (item.get("url")   or "").strip()
            art_url    = f"{NBER_BASE_URL}{url_suffix}" if url_suffix else NBER_BASE_URL
            date       = (item.get("date")  or "").strip()
            year       = date[:4] if date else ""
            nber_id    = (item.get("id")    or url_suffix.split("/")[-1]).strip()

            # Authors
            raw_authors = item.get("authors") or []
            if isinstance(raw_authors, list):
                authors = ", ".join(
                    a.get("name") or f"{a.get('firstName', '')} {a.get('lastName', '')}".strip()
                    if isinstance(a, dict) else str(a)
                    for a in raw_authors
                )
            else:
                authors = str(raw_authors)

            # Programs
            raw_programs = item.get("programs") or []
            if isinstance(raw_programs, list):
                programs = ", ".join(
                    p.get("desc") or p.get("name") or str(p)
                    if isinstance(p, dict) else str(p)
                    for p in raw_programs
                )
            else:
                programs = str(raw_programs)

            text = (
                f"Title: {title}\n"
                f"Authors: {authors}\n"
                f"Programs: {programs}\n"
                f"Date: {date}\n"
                f"URL: {art_url}\n\n"
                f"Abstract: {abstract}"
            )

            records.append({
                "text":  text,
                "title": title,
                "url":   art_url,
                "topic": topic,
                "extra": {
                    "year":     year,
                    "programs": programs,
                    "nber_id":  nber_id,
                },
            })

            logger.success(f"  + NBER: {title[:70]!r}")

        logger.info(f"NberCollector: {len(records)} records returned for {query!r}")
        return records
