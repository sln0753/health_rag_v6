# health_knowledge_system/collectors/paperswithcode_collector.py
# Сбор статей из Papers With Code — научные статьи с открытым кодом по AI/ML.
# Использует публичный API paperswithcode.com — без ключей, без ограничений.

import time
import requests
from loguru import logger
from collectors.failure_logger import log_failure

BASE_URL = "https://paperswithcode.com/api/v1"


class PapersWithCodeCollector:
    """
    Коллектор статей с Papers With Code.

    Возвращает статьи с абстрактом, ссылкой на PDF и репозиторием кода.
    Особенно полезен для AI/ML тем — покрывает все ключевые конференции.
    """

    def __init__(self, delay: float = 0.5):
        self.delay = delay
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": "HealthKnowledgeBot/1.0 (educational)",
            "Accept": "application/json",
        })

    def search(self, query: str, max_results: int = 10, topic: str = "") -> list[dict]:
        """
        Ищет статьи по запросу через Papers With Code API.

        Args:
            query:       Поисковый запрос (английский)
            max_results: Максимум статей
            topic:       Тема для поля extra

        Returns:
            list[dict] с ключами: text, title, url, topic, extra
        """
        logger.info(f"PapersWithCodeCollector: '{query}' (max={max_results})")
        results = []

        try:
            params = {
                "q":         query,
                "items_per_page": min(max_results, 50),
                "page":      1,
            }
            resp = self._session.get(
                f"{BASE_URL}/papers/",
                params=params,
                timeout=20,
            )
            resp.raise_for_status()
            data = resp.json()
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response else 0
            logger.error(f"PapersWithCodeCollector HTTP {status}: {exc}")
            log_failure(
                topic=topic, source_type="paperswithcode",
                url=f"{BASE_URL}/papers/", name=query,
                reason=str(exc), http_status=status,
            )
            return []
        except Exception as exc:
            logger.error(f"PapersWithCodeCollector error: {exc}")
            log_failure(
                topic=topic, source_type="paperswithcode",
                url=f"{BASE_URL}/papers/", name=query,
                reason=str(exc), http_status=0,
            )
            return []

        papers = data.get("results", [])
        logger.info(f"PapersWithCodeCollector: найдено {len(papers)} статей")

        for paper in papers[:max_results]:
            try:
                title    = paper.get("title", "") or ""
                abstract = paper.get("abstract", "") or ""
                if not abstract:
                    continue  # без абстракта не имеет смысла

                arxiv_id   = paper.get("arxiv_id", "") or ""
                url_abs    = paper.get("url_abs", "") or ""
                url_pdf    = paper.get("url_pdf", "") or ""
                conference = paper.get("proceeding", "") or ""
                published  = paper.get("published", "") or ""
                year: int | None = None
                if published and len(published) >= 4:
                    try:
                        year = int(published[:4])
                    except ValueError:
                        pass

                # Предпочитаем ссылку на страницу статьи, иначе — arXiv
                url = url_abs or (f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else "")

                text = (
                    f"Title: {title}\n"
                    f"Conference/Journal: {conference}\n"
                    f"Published: {published}\n"
                    + (f"PDF: {url_pdf}\n" if url_pdf else "")
                    + f"\n{abstract}"
                )

                results.append({
                    "text":  text,
                    "title": title,
                    "url":   url,
                    "topic": topic,
                    "extra": {
                        "year":       year,
                        "journal":    conference or "Papers With Code",
                        "arxiv_id":   arxiv_id,
                        "url_pdf":    url_pdf,
                        "conference": conference,
                    },
                })
                logger.success(f"  PapersWithCode → «{title[:65]}»")
                time.sleep(self.delay)

            except Exception as exc:
                logger.error(f"PapersWithCodeCollector parse error: {exc}")
                log_failure(
                    topic=topic, source_type="paperswithcode",
                    url="", name=paper.get("title", ""),
                    reason=str(exc), http_status=0,
                )

        logger.info(f"PapersWithCodeCollector: собрано {len(results)} статей")
        return results
