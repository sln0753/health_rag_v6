# health_knowledge_system/collectors/openalex_collector.py

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

BASE_URL = "https://api.openalex.org"
MAILTO   = "sln0753@gmail.com"


class OpenAlexCollector:

    def __init__(self, delay: float = 0.5):
        self.delay   = delay
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": f"health-knowledge-bot/1.0 (mailto:{MAILTO})"})

    def search(self, query: str, max_results: int = 20, topic: str = "") -> list[dict]:
        results = []
        try:
            params = {
                "search": query,
                "filter": "open_access.is_oa:true",
                "per-page": min(max_results, 200),
                "mailto": MAILTO,
            }
            logger.info(f"OpenAlexCollector: {query!r}")
            resp = self._session.get(f"{BASE_URL}/works", params=params, timeout=20)
            resp.raise_for_status()
            time.sleep(self.delay)

            works = resp.json().get("results", [])
            for work in works[:max_results]:
                try:
                    abstract_index = work.get("abstract_inverted_index")
                    if not abstract_index:
                        continue

                    abstract = _reconstruct_abstract(abstract_index)
                    if not abstract:
                        continue

                    title   = work.get("title") or ""
                    year    = work.get("publication_year")
                    doi     = work.get("doi") or ""
                    is_oa   = work.get("open_access", {}).get("is_oa", False)
                    oa_url  = work.get("open_access", {}).get("oa_url") or ""

                    primary_location = work.get("primary_location") or {}
                    source  = primary_location.get("source") or {}
                    journal = source.get("display_name") or ""

                    raw_authors = work.get("authorships", [])[:3]
                    authors_list = [
                        a.get("author", {}).get("display_name", "") for a in raw_authors
                    ]
                    authors_str = ", ".join(filter(None, authors_list))

                    url = work.get("id") or doi or ""

                    text = (
                        f"Title: {title}\n"
                        f"Authors: {authors_str}\n"
                        f"Journal: {journal}\n"
                        f"Year: {year}\n\n"
                        f"Abstract: {abstract}"
                    )

                    results.append({
                        "text": text,
                        "title": title,
                        "url": url,
                        "topic": topic,
                        "extra": {
                            "year": year,
                            "journal": journal,
                            "authors": authors_str,
                            "doi": doi,
                            "is_oa": is_oa,
                            "oa_url": oa_url,
                        },
                    })
                    logger.success(f"  OpenAlexCollector → «{title[:60]}»")

                except Exception as e:
                    logger.error(f"OpenAlexCollector work parse error: {e}")
                    log_failure(
                        topic=topic,
                        source_type="openalex",
                        url=work.get("id", ""),
                        name=work.get("title", ""),
                        reason=str(e),
                        http_status=0,
                    )

        except Exception as e:
            http_status = 0
            if hasattr(e, "response") and e.response is not None:
                http_status = e.response.status_code
            logger.error(f"OpenAlexCollector search error [{query}]: {e}")
            log_failure(
                topic=topic,
                source_type="openalex",
                url=f"{BASE_URL}/works?search={query}",
                name=query,
                reason=str(e),
                http_status=http_status,
            )

        return results


def _reconstruct_abstract(inverted_index: dict) -> str:
    if not inverted_index:
        return ""
    position_word = {}
    for word, positions in inverted_index.items():
        for pos in positions:
            position_word[pos] = word
    return " ".join(position_word[i] for i in sorted(position_word))
