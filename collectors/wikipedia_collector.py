# health_knowledge_system/collectors/wikipedia_collector.py
# Сбор статей из Wikipedia по теме митохондрий и здоровья.
# Использует бесплатный Wikipedia REST API — без ключей, без ограничений.

import time
import requests
from dataclasses import dataclass
from typing import Optional
from loguru import logger
from collectors.failure_logger import log_failure


@dataclass
class WikiArticle:
    """Статья из Wikipedia."""
    title:    str
    text:     str
    url:      str
    lang:     str
    topic:    str = "mitochondria"
    source:   str = "wikipedia"


class WikipediaCollector:
    """
    Сборщик статей из Wikipedia.

    Поддерживает русский и английский языки.
    Использует Wikipedia REST API v1 — бесплатно, без ключей.
    """

    WIKI_API = "https://{lang}.wikipedia.org/w/api.php"

    # Статьи для сбора по теме митохондрий
    MITOCHONDRIA_ARTICLES = {
        "ru": [
            "Митохондрия",
            "Митохондриальная ДНК",
            "Окислительное фосфорилирование",
            "Аденозинтрифосфат",
            "Цикл Кребса",
            "Свободные радикалы",
            "Митохондриальные заболевания",
            "Биогенез митохондрий",
            "Апоптоз",
            "Аутофагия",
            "Митофагия",
            "Коэнзим Q10",
            "НАД",
            "Митохондриальная теория старения",
        ],
        "en": [
            "Mitochondrion",
            "Mitochondrial DNA",
            "Mitochondrial biogenesis",
            "Oxidative phosphorylation",
            "Mitochondrial disease",
            "Reactive oxygen species",
            "Mitophagy",
            "NAD+ metabolism",
            "Coenzyme Q10",
            "Mitochondrial theory of aging",
            "PGC-1alpha",
            "AMPK",
            "Sirtuins",
            "Cellular respiration",
        ],
    }

    def __init__(self, delay: float = 0.5):
        """
        Args:
            delay: Пауза между запросами (секунды) — уважаем Wikipedia API
        """
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "HealthKnowledgeBot/1.0 (educational project)"
        })

    def fetch_article(self, title: str, lang: str = "ru") -> Optional[WikiArticle]:
        """
        Загружает одну статью из Wikipedia.

        Args:
            title: Название статьи
            lang:  Язык ('ru' или 'en')

        Returns:
            WikiArticle или None при ошибке
        """
        params = {
            "action":      "query",
            "titles":      title,
            "prop":        "extracts|info",
            "exintro":     False,     # полная статья, не только введение
            "explaintext": True,      # чистый текст без разметки
            "inprop":      "url",
            "format":      "json",
            "redirects":   True,
        }

        try:
            resp = self.session.get(
                self.WIKI_API.format(lang=lang),
                params=params,
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()

            pages = data.get("query", {}).get("pages", {})
            page = next(iter(pages.values()))

            if "missing" in page:
                logger.warning(f"Статья не найдена: [{lang}] {title}")
                log_failure(source_type="wikipedia",
                            url=f"https://{lang}.wikipedia.org/wiki/{title}",
                            name=title, reason="статья не найдена в Wikipedia")
                return None

            text = page.get("extract", "").strip()
            url = page.get("fullurl", f"https://{lang}.wikipedia.org/wiki/{title}")

            if len(text) < 200:
                logger.warning(f"Статья слишком короткая: [{lang}] {title}")
                log_failure(source_type="wikipedia",
                            url=f"https://{lang}.wikipedia.org/wiki/{title}",
                            name=title, reason=f"слишком короткая статья: {len(text)} символов")
                return None

            logger.info(f"Загружено [{lang}] '{title}': {len(text)} символов")
            return WikiArticle(
                title=page.get("title", title),
                text=text,
                url=url,
                lang=lang,
                topic="mitochondria",
                source="wikipedia",
            )

        except Exception as e:
            logger.error(f"Ошибка загрузки [{lang}] '{title}': {e}")
            log_failure(source_type="wikipedia",
                        url=f"https://{lang}.wikipedia.org/wiki/{title}",
                        name=title, reason=str(e))
            return None

    def collect_mitochondria(
        self,
        langs: list[str] = ["ru", "en"],
        max_per_lang: int = 10,
    ) -> list[WikiArticle]:
        """
        Собирает статьи по митохондриям на указанных языках.

        Args:
            langs:        Список языков
            max_per_lang: Максимум статей на язык

        Returns:
            Список загруженных статей
        """
        articles = []

        for lang in langs:
            titles = self.MITOCHONDRIA_ARTICLES.get(lang, [])[:max_per_lang]
            logger.info(f"Собираю {len(titles)} статей [{lang}]...")

            for title in titles:
                article = self.fetch_article(title, lang)
                if article:
                    articles.append(article)
                time.sleep(self.delay)

        logger.info(f"Итого собрано: {len(articles)} статей Wikipedia")
        return articles

    def search_and_collect(
        self,
        query: str,
        lang: str = "ru",
        limit: int = 5,
    ) -> list[WikiArticle]:
        """
        Поиск статей по запросу и их загрузка.

        Args:
            query: Поисковый запрос
            lang:  Язык поиска
            limit: Максимум результатов

        Returns:
            Список найденных и загруженных статей
        """
        # Поиск заголовков
        search_params = {
            "action":   "query",
            "list":     "search",
            "srsearch": query,
            "srlimit":  limit,
            "format":   "json",
        }

        try:
            resp = self.session.get(
                self.WIKI_API.format(lang=lang),
                params=search_params,
                timeout=10,
            )
            resp.raise_for_status()
            results = resp.json().get("query", {}).get("search", [])
            titles = [r["title"] for r in results]
            logger.info(f"Найдено {len(titles)} статей по запросу '{query}'")
        except Exception as e:
            logger.error(f"Ошибка поиска: {e}")
            log_failure(source_type="wikipedia", url=query,
                        reason=f"search error [{lang}]: {e}")
            return []

        articles = []
        for title in titles:
            article = self.fetch_article(title, lang)
            if article:
                articles.append(article)
            time.sleep(self.delay)

        return articles
