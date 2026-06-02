# health_knowledge_system/collectors/semantic_scholar_collector.py

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

BASE_URL = "https://api.semanticscholar.org/graph/v1"
FIELDS   = "paperId,title,abstract,authors,year,journal,externalIds,openAccessPdf,fieldsOfStudy"


class SemanticScholarCollector:

    def __init__(self, delay: float = 0.5):
        self.delay    = delay
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "health-knowledge-bot/1.0"})

    def search(self, query: str, max_results: int = 20, topic: str = "") -> list[dict]:
        results = []
        try:
            params = {
                "query": query,
                "limit": min(max_results, 100),
                "fields": FIELDS,
            }
            logger.info(f"SemanticScholarCollector: {query!r}")
            resp = self._session.get(f"{BASE_URL}/paper/search", params=params, timeout=20)
            resp.raise_for_status()
            time.sleep(self.delay)

            papers = resp.json().get("data", [])
            for paper in papers[:max_results]:
                try:
                    abstract = paper.get("abstract") or ""
                    if not abstract:
                        continue

                    paper_id = paper.get("paperId") or ""
                    title    = paper.get("title") or ""
                    year     = paper.get("year")

                    journal_info = paper.get("journal") or {}
                    journal      = journal_info.get("name") or ""

                    raw_authors = paper.get("authors") or []
                    authors_list = [a.get("name", "") for a in raw_authors]
                    authors_str  = ", ".join(filter(None, authors_list))

                    fields_list = paper.get("fieldsOfStudy") or []
                    fields_str  = ", ".join(fields_list)

                    oa_pdf  = paper.get("openAccessPdf") or {}
                    pdf_url = oa_pdf.get("url") or ""

                    url = f"https://www.semanticscholar.org/paper/{paper_id}" if paper_id else ""

                    text = (
                        f"Title: {title}\n"
                        f"Authors: {authors_str}\n"
                        f"Journal: {journal} ({year})\n"
                        f"Fields: {fields_str}\n\n"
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
                            "semantic_id": paper_id,
                            "pdf_url": pdf_url,
                        },
                    })
                    logger.success(f"  SemanticScholarCollector → «{title[:60]}»")
                    time.sleep(self.delay)

                except Exception as e:
                    logger.error(f"SemanticScholarCollector paper parse error: {e}")
                    log_failure(
                        topic=topic,
                        source_type="semantic_scholar",
                        url=f"https://www.semanticscholar.org/paper/{paper.get('paperId', '')}",
                        name=paper.get("title", ""),
                        reason=str(e),
                        http_status=0,
                    )

        except Exception as e:
            http_status = 0
            if hasattr(e, "response") and e.response is not None:
                http_status = e.response.status_code
            logger.error(f"SemanticScholarCollector search error [{query}]: {e}")
            log_failure(
                topic=topic,
                source_type="semantic_scholar",
                url=f"{BASE_URL}/paper/search?query={query}",
                name=query,
                reason=str(e),
                http_status=http_status,
            )

        return results
