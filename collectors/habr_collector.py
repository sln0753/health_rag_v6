# health_knowledge_system/collectors/habr_collector.py
# Сбор статей из Habr по хабам (machine_learning, data_science, neural_networks и др.)

import re
import time

import requests
from loguru import logger

from collectors.failure_logger import log_failure

# ---------------------------------------------------------------------------
# Маппинг ключевых слов запроса → хабы Habr
# ---------------------------------------------------------------------------
_KEYWORD_HUB_MAP: list[tuple[list[str], list[str]]] = [
    (
        ["machine learning", "машинное обучение", "ml"],
        ["machine_learning"],
    ),
    (
        ["data science", "датасаенс", "анализ данных"],
        ["data_science"],
    ),
    (
        ["neural network", "нейронные сети", "нейросеть", "нейросети"],
        ["neural_networks"],
    ),
    (
        ["deep learning", "глубокое обучение"],
        ["deep_learning"],
    ),
    (
        ["natural language", "nlp", "обработка текста", "языковая модель", "llm"],
        ["nlp"],
    ),
    (
        ["computer vision", "компьютерное зрение", "image recognition"],
        ["computer_vision"],
    ),
    (
        ["reinforcement learning", "обучение с подкреплением"],
        ["machine_learning"],
    ),
    (
        ["artificial intelligence", "искусственный интеллект"],
        ["artificial_intelligence"],
    ),
    (
        ["big data", "большие данные"],
        ["bigdata"],
    ),
    (
        ["python"],
        ["python"],
    ),
]

_DEFAULT_HUBS: list[str] = [
    "machine_learning",
    "data_science",
    "artificial_intelligence",
    "neural_networks",
    "deep_learning",
]

_HABR_API = (
    "https://habr.com/kek/v2/articles/"
    "?hub={hub}&sort=rating&fl=ru&hl=ru&page=1&perPage={per_page}"
)
_ARTICLE_URL = "https://habr.com/ru/articles/{id}/"

_HEADERS = {
    "User-Agent": "HealthKnowledgeBot/1.0 (educational)",
    "Accept": "application/json",
}


def _strip_html(html: str) -> str:
    """Удаляет HTML-теги и нормализует пробелы."""
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&[a-z]+;", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _resolve_hubs(query: str) -> list[str]:
    """
    Возвращает список хабов, соответствующих запросу.
    Если ничего не совпало — возвращает дефолтный набор.
    """
    q_lower = query.lower()
    matched: list[str] = []
    for keywords, hubs in _KEYWORD_HUB_MAP:
        if any(kw in q_lower for kw in keywords):
            for hub in hubs:
                if hub not in matched:
                    matched.append(hub)
    return matched if matched else list(_DEFAULT_HUBS)


class HabrCollector:
    """Коллектор статей с Habr через публичный API v2."""

    def __init__(self, delay: float = 0.5):
        self.delay = delay

    # ------------------------------------------------------------------
    def search(
        self,
        query: str,
        max_results: int = 10,
        topic: str = "",
    ) -> list[dict]:
        """
        Ищет статьи на Habr по подобранным хабам.

        Args:
            query:       Поисковый запрос (используется для выбора хабов).
            max_results: Максимальное число статей (всего, по всем хабам).
            topic:       Тема для поля ``extra`` результирующих словарей.

        Returns:
            list[dict] с ключами: text, title, url, topic, extra.
        """
        hubs = _resolve_hubs(query)
        logger.info(
            f"HabrCollector: query='{query}', hubs={hubs}, max_results={max_results}"
        )

        # Распределяем лимит по хабам (минимум 1 статья на хаб)
        per_hub = max(1, max_results // len(hubs))

        results: list[dict] = []
        seen_ids: set[str] = set()

        for hub in hubs:
            if len(results) >= max_results:
                break

            remaining = max_results - len(results)
            per_page = min(per_hub, remaining)

            url = _HABR_API.format(hub=hub, per_page=per_page)
            logger.debug(f"HabrCollector GET {url}")

            try:
                resp = requests.get(url, headers=_HEADERS, timeout=15)
                resp.raise_for_status()
            except requests.HTTPError as exc:
                logger.error(
                    f"HabrCollector HTTP error [{hub}]: {exc.response.status_code}"
                )
                log_failure(
                    topic=topic,
                    source_type="habr",
                    url=url,
                    name=hub,
                    reason=str(exc),
                    http_status=exc.response.status_code,
                )
                time.sleep(self.delay)
                continue
            except Exception as exc:
                logger.error(f"HabrCollector request error [{hub}]: {exc}")
                log_failure(
                    topic=topic,
                    source_type="habr",
                    url=url,
                    name=hub,
                    reason=str(exc),
                    http_status=0,
                )
                time.sleep(self.delay)
                continue

            try:
                data = resp.json()
            except Exception as exc:
                logger.error(f"HabrCollector JSON parse error [{hub}]: {exc}")
                log_failure(
                    topic=topic,
                    source_type="habr",
                    url=url,
                    name=hub,
                    reason=f"JSON parse error: {exc}",
                    http_status=0,
                )
                time.sleep(self.delay)
                continue

            articles = data.get("articleRefs") or data.get("articles") or []
            # API может вернуть dict articleRefs (id → object) или list
            if isinstance(articles, dict):
                articles = list(articles.values())

            for art in articles:
                if len(results) >= max_results:
                    break

                try:
                    art_id = str(art.get("id", ""))
                    if not art_id or art_id in seen_ids:
                        continue
                    seen_ids.add(art_id)

                    # Заголовок
                    title_obj = art.get("title") or {}
                    if isinstance(title_obj, dict):
                        title = title_obj.get("ru") or title_obj.get("en") or ""
                    else:
                        title = str(title_obj)

                    # Лид-текст / превью
                    lead_data = art.get("leadData") or {}
                    lead_html = (
                        lead_data.get("textHtml")
                        or art.get("textHtml")
                        or ""
                    )
                    lead_text = _strip_html(lead_html)

                    # Дата публикации
                    date = art.get("publishedAt", "")
                    if date:
                        # ISO 8601 → берём только дату
                        date = date[:10]

                    year: int | None = None
                    if date and len(date) >= 4:
                        try:
                            year = int(date[:4])
                        except ValueError:
                            year = None

                    # Статистика
                    stats = art.get("statistics") or {}
                    reading_count = stats.get("readingCount", 0)

                    # URL статьи
                    article_url = (
                        (art.get("links") or {}).get("self")
                        or _ARTICLE_URL.format(id=art_id)
                    )

                    text = f"Title: {title}\nPublished: {date}\n\n{lead_text}"

                    results.append(
                        {
                            "text": text,
                            "title": title,
                            "url": article_url,
                            "topic": topic,
                            "extra": {
                                "year": year,
                                "journal": "Habr",
                                "hub": hub,
                                "reading_count": reading_count,
                            },
                        }
                    )
                    logger.success(f"  HabrCollector [{hub}] → «{title[:60]}»")

                except Exception as exc:
                    logger.error(f"HabrCollector article parse error [{hub}]: {exc}")
                    log_failure(
                        topic=topic,
                        source_type="habr",
                        url=_ARTICLE_URL.format(id=art.get("id", "?")),
                        name=str(art.get("title", "")),
                        reason=str(exc),
                        http_status=0,
                    )

            time.sleep(self.delay)

        logger.info(f"HabrCollector: collected {len(results)} articles for '{query}'")
        return results
