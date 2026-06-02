# health_knowledge_system/collectors/econpapers_collector.py
# Collector for EconPapers / RePEC economics papers.
# Primary: RePEC API. Fallback: OAI-PMH via sickle library.

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

REPEC_API_URL = "https://api.repec.org/call.cgi"
OAI_BASE_URL  = "http://econpapers.repec.org/oai2"


class EconPapersCollector:
    """
    Searches EconPapers / RePEC for economics papers.
    Tries the RePEC JSON API first; falls back to OAI-PMH (sickle) if unavailable.
    """

    def __init__(self, delay: float = 0.5, timeout: int = 15):
        self.delay   = delay
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (compatible; HealthKnowledgeBot/1.0; "
                "mailto:sln0753@gmail.com)"
            )
        })

    # ------------------------------------------------------------------
    # Primary: RePEC JSON API
    # ------------------------------------------------------------------

    def _search_repec_api(self, query: str, max_results: int, topic: str) -> list[dict] | None:
        """
        Query the RePEC search API.
        Returns a list of records, or None on hard failure.
        """
        params = {
            "code":   "jmkwgmkw",
            "query":  query,
            "action": "search",
            "max":    max_results,
        }
        try:
            resp = self._session.get(REPEC_API_URL, params=params, timeout=self.timeout)
            resp.raise_for_status()
            time.sleep(self.delay)
            data = resp.json()
        except Exception as e:
            http_status = 0
            if hasattr(e, "response") and e.response is not None:
                http_status = e.response.status_code
            logger.warning(f"EconPapersCollector RePEC API failed: {e}")
            log_failure(
                topic=topic, source_type="econpapers",
                url=REPEC_API_URL, name=query,
                reason=f"RePEC API error: {e}", http_status=http_status,
            )
            return None

        items = data if isinstance(data, list) else data.get("items") or data.get("results") or []
        records: list[dict] = []

        for item in items[:max_results]:
            abstract = (item.get("abstract") or "").strip()
            title    = (item.get("title")    or "").strip()
            if not title:
                continue

            authors  = ""
            raw_auth = item.get("authors") or item.get("author") or []
            if isinstance(raw_auth, list):
                authors = ", ".join(str(a) for a in raw_auth)
            elif isinstance(raw_auth, str):
                authors = raw_auth

            date     = str(item.get("date") or item.get("year") or "")
            art_url  = (item.get("url") or "").strip()

            text = (
                f"Title: {title}\n"
                f"Authors: {authors}\n"
                f"Date: {date}\n\n"
                f"Abstract: {abstract}"
            )

            records.append({
                "text":  text,
                "title": title,
                "url":   art_url,
                "topic": topic,
                "extra": {
                    "date":    date,
                    "authors": authors,
                    "source":  "repec_api",
                },
            })

            logger.success(f"  + EconPapers (API): {title[:70]!r}")

        return records

    # ------------------------------------------------------------------
    # Fallback: OAI-PMH via sickle
    # ------------------------------------------------------------------

    def _search_oai(self, query: str, max_results: int, topic: str) -> list[dict]:
        """
        Harvest records from EconPapers OAI-PMH endpoint using sickle.
        Filters client-side by query keywords.
        """
        try:
            from sickle import Sickle
        except ImportError:
            logger.error("EconPapersCollector: sickle is not installed. Run: pip install sickle")
            log_failure(
                topic=topic, source_type="econpapers",
                url=OAI_BASE_URL, name=query,
                reason="sickle library not installed", http_status=0,
            )
            return []

        keywords = [kw.lower() for kw in query.split() if kw]
        records:  list[dict] = []

        try:
            sickle    = Sickle(OAI_BASE_URL)
            oai_recs  = sickle.ListRecords(metadataPrefix="oai_dc")
        except Exception as e:
            logger.error(f"EconPapersCollector OAI-PMH init failed: {e}")
            log_failure(
                topic=topic, source_type="econpapers",
                url=OAI_BASE_URL, name=query,
                reason=f"OAI-PMH error: {e}", http_status=0,
            )
            return []

        for rec in oai_recs:
            if len(records) >= max_results:
                break
            try:
                meta     = rec.metadata
                title    = " ".join(meta.get("title") or []).strip()
                abstract = " ".join(meta.get("description") or []).strip()
                authors  = ", ".join(meta.get("creator") or [])
                date     = " ".join(meta.get("date") or []).strip()
                art_url  = " ".join(meta.get("identifier") or []).strip()

                if not title:
                    continue

                combined = (title + " " + abstract).lower()
                if keywords and not all(kw in combined for kw in keywords):
                    continue

                text = (
                    f"Title: {title}\n"
                    f"Authors: {authors}\n"
                    f"Date: {date}\n\n"
                    f"Abstract: {abstract}"
                )

                records.append({
                    "text":  text,
                    "title": title,
                    "url":   art_url,
                    "topic": topic,
                    "extra": {
                        "date":    date,
                        "authors": authors,
                        "source":  "oai_pmh",
                    },
                })

                logger.success(f"  + EconPapers (OAI): {title[:70]!r}")
                time.sleep(self.delay)

            except Exception as e:
                logger.warning(f"EconPapersCollector OAI record error: {e}")
                continue

        return records

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def search(self, query: str, max_results: int = 20, topic: str = "") -> list[dict]:
        """
        Search EconPapers for papers matching query.

        Args:
            query:       Search query string.
            max_results: Maximum number of results to return.
            topic:       Topic label stored in every returned record.

        Returns:
            List of dicts with keys: text, title, url, topic, extra.
        """
        logger.info(f"EconPapersCollector: query={query!r}, max_results={max_results}")

        records = self._search_repec_api(query, max_results, topic)

        if records is None:
            logger.info("EconPapersCollector: falling back to OAI-PMH")
            records = self._search_oai(query, max_results, topic)
        elif not records:
            logger.info("EconPapersCollector: API returned no results, trying OAI-PMH")
            records = self._search_oai(query, max_results, topic)

        logger.info(f"EconPapersCollector: {len(records)} records returned for {query!r}")
        return records
