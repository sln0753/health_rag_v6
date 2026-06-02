# health_knowledge_system/collectors/huggingface_collector.py
# Сбор материалов с HuggingFace: блог (RSS), daily papers, model cards.
# Не требует API-токена для публичного контента.

import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Optional

import requests
from bs4 import BeautifulSoup
from loguru import logger

from collectors.failure_logger import log_failure


_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_BLOG_RSS      = "https://huggingface.co/blog/feed.xml"
_PAPERS_URL    = "https://huggingface.co/papers"
_BLOG_BASE     = "https://huggingface.co/blog"
_MODELS_API    = "https://huggingface.co/api/models"


@dataclass
class HFDocument:
    url:    str
    title:  str
    text:   str
    topic:  str = ""
    source: str = "huggingface"
    kind:   str = "blog"   # blog | paper | model_card


class HuggingFaceCollector:
    """
    Собирает материалы с HuggingFace:
      - blog_posts  — статьи из официального блога (через RSS)
      - papers      — ежедневные AI-статьи с huggingface.co/papers
      - model_cards — карточки популярных моделей через HF API

    Параметры:
        delay:   задержка между запросами (сек)
        timeout: таймаут HTTP (сек)
    """

    def __init__(self, delay: float = 1.0, timeout: int = 20):
        self.delay   = delay
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update(_HEADERS)

    # ── Публичный API ────────────────────────────────────────────────────────

    def collect_blog(
        self,
        query: str = "",
        max_results: int = 10,
        topic: str = "",
    ) -> list[dict]:
        """
        Забирает посты из HuggingFace Blog RSS.
        Если задан query — фильтрует по совпадению слов в заголовке/описании.
        """
        posts = self._fetch_rss(_BLOG_RSS, max_results * 3)  # берём с запасом для фильтрации
        if query:
            posts = self._filter_by_query(posts, query)
        posts = posts[:max_results]

        results = []
        for p in posts:
            text = f"HuggingFace Blog: {p['title']}\n\n{p['summary']}"
            results.append({
                "text":  text,
                "title": p["title"],
                "url":   p["url"],
                "topic": topic,
                "extra": {"journal": "HuggingFace Blog", "kind": "blog"},
            })
            logger.success(f"  HF Blog ✓ {p['title'][:70]}")

        logger.info(f"HuggingFaceCollector blog: {len(results)} постов")
        return results

    def collect_papers(
        self,
        query: str = "",
        max_results: int = 10,
        topic: str = "",
    ) -> list[dict]:
        """
        Собирает список статей с huggingface.co/papers (trending papers).
        Если задан query — фильтрует по заголовку.
        """
        papers = self._scrape_papers_page(max_results * 3)
        if query:
            papers = self._filter_by_query(papers, query)
        papers = papers[:max_results]

        results = []
        for p in papers:
            text = f"HuggingFace Papers: {p['title']}\n\n{p.get('summary', '')}"
            results.append({
                "text":  text,
                "title": p["title"],
                "url":   p["url"],
                "topic": topic,
                "extra": {"journal": "HuggingFace Papers", "kind": "paper"},
            })
            logger.success(f"  HF Paper ✓ {p['title'][:70]}")

        logger.info(f"HuggingFaceCollector papers: {len(results)} статей")
        return results

    def collect_model_cards(
        self,
        query: str,
        max_results: int = 5,
        topic: str = "",
        task: str = "",
    ) -> list[dict]:
        """
        Ищет модели через HF API и возвращает их model card (описание).

        Args:
            query:      поисковый запрос (напр. 'RAG retrieval', 'LLM instruction')
            max_results: сколько моделей взять
            task:       фильтр по задаче (напр. 'text-generation', 'question-answering')
        """
        models = self._search_models(query, max_results, task)
        results = []
        for m in models:
            model_id   = m.get("modelId", m.get("id", ""))
            card_data  = m.get("cardData") or {}
            description = (
                card_data.get("model-description", "")
                or card_data.get("description", "")
                or m.get("description", "")
                or ""
            )
            tags       = m.get("tags", [])
            downloads  = m.get("downloads", 0)
            likes      = m.get("likes", 0)
            model_url  = f"https://huggingface.co/{model_id}"

            if not description and not tags:
                continue

            text = (
                f"HuggingFace Model: {model_id}\n"
                f"Tags: {', '.join(tags[:20])}\n"
                f"Downloads: {downloads:,}  Likes: {likes:,}\n\n"
                f"{description[:4000]}"
            )
            results.append({
                "text":  text,
                "title": model_id,
                "url":   model_url,
                "topic": topic,
                "extra": {
                    "journal":   "HuggingFace Models",
                    "kind":      "model_card",
                    "downloads": downloads,
                    "likes":     likes,
                },
            })
            logger.success(f"  HF Model ✓ {model_id} ({downloads:,} dl)")

        logger.info(f"HuggingFaceCollector model_cards: {len(results)}")
        return results

    # ── Внутренние методы ────────────────────────────────────────────────────

    def _fetch_rss(self, url: str, max_items: int) -> list[dict]:
        """Парсит RSS-ленту HuggingFace Blog."""
        try:
            resp = self._session.get(url, timeout=self.timeout)
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            time.sleep(self.delay)

            ns = {"atom": "http://www.w3.org/2005/Atom"}
            # Пробуем Atom
            entries = root.findall(".//atom:entry", ns)
            if entries:
                items = []
                for e in entries[:max_items]:
                    title   = (e.findtext("atom:title", default="", namespaces=ns) or "").strip()
                    link_el = e.find("atom:link", ns)
                    link    = link_el.get("href", "") if link_el is not None else ""
                    summary = (e.findtext("atom:summary", default="", namespaces=ns) or "").strip()
                    content = (e.findtext("atom:content", default="", namespaces=ns) or "").strip()
                    text    = _strip_html(content or summary)[:3000]
                    if title and link:
                        items.append({"title": title, "url": link, "summary": text})
                return items

            # Fallback: RSS 2.0
            items = []
            for item in root.findall(".//item")[:max_items]:
                title   = (item.findtext("title") or "").strip()
                link    = (item.findtext("link") or "").strip()
                desc    = _strip_html(item.findtext("description") or "")[:3000]
                if title and link:
                    items.append({"title": title, "url": link, "summary": desc})
            return items

        except Exception as exc:
            logger.error(f"HuggingFaceCollector RSS error: {exc}")
            log_failure(topic="", source_type="huggingface", url=url,
                        name="HF Blog RSS", reason=str(exc), http_status=0)
            return []

    def _scrape_papers_page(self, max_items: int) -> list[dict]:
        """Скрапит huggingface.co/papers — список trending AI-статей."""
        try:
            resp = self._session.get(_PAPERS_URL, timeout=self.timeout)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            time.sleep(self.delay)

            items = []
            # HF papers: каждая статья в <article> или <div> с ссылкой на /papers/XXXX
            for a in soup.select("a[href^='/papers/']"):
                href  = a.get("href", "")
                title = a.get_text(strip=True)
                if not title or len(title) < 10:
                    continue
                url = f"https://huggingface.co{href}"
                # Дедупликация
                if any(i["url"] == url for i in items):
                    continue
                items.append({"title": title, "url": url, "summary": ""})
                if len(items) >= max_items:
                    break

            return items

        except Exception as exc:
            logger.error(f"HuggingFaceCollector papers scrape error: {exc}")
            log_failure(topic="", source_type="huggingface", url=_PAPERS_URL,
                        name="HF Papers", reason=str(exc), http_status=0)
            return []

    def _search_models(self, query: str, max_results: int, task: str) -> list[dict]:
        """Ищет модели через HuggingFace API."""
        params: dict = {
            "search":   query,
            "sort":     "downloads",
            "direction": -1,
            "limit":    max_results,
            "full":     True,
        }
        if task:
            params["filter"] = task
        try:
            resp = self._session.get(_MODELS_API, params=params, timeout=self.timeout)
            resp.raise_for_status()
            time.sleep(self.delay)
            return resp.json() if isinstance(resp.json(), list) else []
        except Exception as exc:
            logger.error(f"HuggingFaceCollector models API error: {exc}")
            log_failure(topic="", source_type="huggingface", url=_MODELS_API,
                        name=query, reason=str(exc), http_status=0)
            return []

    @staticmethod
    def _filter_by_query(items: list[dict], query: str) -> list[dict]:
        """Фильтрует список по словам из запроса (нечёткий матч по заголовку)."""
        words = [w.lower() for w in re.split(r'\W+', query) if len(w) > 2]
        if not words:
            return items
        scored = []
        for item in items:
            text = (item.get("title", "") + " " + item.get("summary", "")).lower()
            score = sum(1 for w in words if w in text)
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda x: -x[0])
        return [item for _, item in scored]


def _strip_html(html: str) -> str:
    """Простая очистка HTML-тегов."""
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&[a-z]+;", "", text)
    return re.sub(r"\s+", " ", text).strip()
