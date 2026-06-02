# health_knowledge_system/collectors/arxiv_collector.py

import time
import arxiv
from loguru import logger
from collectors.failure_logger import log_failure


class ArxivCollector:

    def __init__(self, delay: float = 0.4):
        self.delay = delay
        self._client = arxiv.Client()

    def search(self, query: str, max_results: int = 10, topic: str = "") -> list[dict]:
        results = []
        try:
            search = arxiv.Search(query=query, max_results=max_results)
            for paper in self._client.results(search):
                try:
                    title = paper.title or ""
                    summary = paper.summary or ""
                    authors = [a.name for a in paper.authors]
                    authors_str = ", ".join(authors)
                    cats = ", ".join(paper.categories)
                    date = paper.published.strftime("%Y-%m-%d") if paper.published else ""
                    year = paper.published.year if paper.published else None
                    url = paper.entry_id or ""

                    text = (
                        f"Title: {title}\n"
                        f"Authors: {authors_str}\n"
                        f"Categories: {cats}\n"
                        f"Published: {date}\n\n"
                        f"{summary}"
                    )

                    results.append({
                        "text": text,
                        "title": title,
                        "url": url,
                        "topic": topic,
                        "extra": {
                            "year": year,
                            "journal": "arXiv",
                            "authors": authors_str,
                            "categories": cats,
                        },
                    })
                    logger.success(f"  ArxivCollector → «{title[:60]}»")
                    time.sleep(self.delay)

                except Exception as e:
                    logger.error(f"ArxivCollector paper parse error: {e}")
                    log_failure(
                        topic=topic,
                        source_type="arxiv",
                        url=getattr(paper, "entry_id", ""),
                        name=getattr(paper, "title", ""),
                        reason=str(e),
                        http_status=0,
                    )

        except Exception as e:
            logger.error(f"ArxivCollector search error [{query}]: {e}")
            log_failure(
                topic=topic,
                source_type="arxiv",
                url=f"arxiv:search:{query}",
                name=query,
                reason=str(e),
                http_status=0,
            )

        return results
