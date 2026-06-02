# health_knowledge_system/collectors/github_collector.py
# Сбор README и описаний популярных AI-репозиториев с GitHub.
# Использует GitHub REST API (без токена — 60 req/h, с токеном — 5000 req/h).
# Переменная окружения: GITHUB_TOKEN (опционально)

import os
import re
import time
import base64

import requests
from loguru import logger

from collectors.failure_logger import log_failure


_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "RAG-KnowledgeBot/1.0",
}

_GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
if _GITHUB_TOKEN:
    _HEADERS["Authorization"] = f"Bearer {_GITHUB_TOKEN}"

_SEARCH_URL  = "https://api.github.com/search/repositories"
_README_URL  = "https://api.github.com/repos/{owner}/{repo}/readme"
_REPO_URL    = "https://api.github.com/repos/{owner}/{repo}"


def _clean_markdown(text: str) -> str:
    """Убирает лишние MD-конструкции, оставляет читаемый текст."""
    # Убираем badge-строки (shields.io и т.п.)
    text = re.sub(r'\[!\[.*?\]\(.*?\)\]\(.*?\)', '', text)
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)
    # Убираем HTML-теги
    text = re.sub(r'<[^>]+>', ' ', text)
    # Убираем повторяющиеся пустые строки
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


class GitHubCollector:
    """
    Собирает README популярных репозиториев с GitHub по поисковому запросу
    или по явному списку repo в формате 'owner/repo'.

    Параметры:
        delay:      задержка между запросами (сек)
        timeout:    таймаут HTTP (сек)
        max_readme: максимальный размер README (символов) — обрезает длинные
    """

    def __init__(
        self,
        delay: float = 1.0,
        timeout: int = 15,
        max_readme: int = 8000,
    ):
        self.delay      = delay
        self.timeout    = timeout
        self.max_readme = max_readme
        self._session   = requests.Session()
        self._session.headers.update(_HEADERS)

    # ── Публичный API ────────────────────────────────────────────────────────

    def search(
        self,
        query: str,
        max_results: int = 10,
        topic: str = "",
        language: str = "",
    ) -> list[dict]:
        """
        Ищет репозитории по запросу, возвращает их README.

        Args:
            query:       поисковый запрос (напр. 'RAG retrieval augmented generation')
            max_results: сколько репозиториев обработать
            topic:       тема для поля extra
            language:    фильтр по языку программирования (напр. 'Python')
        """
        repos = self._search_repos(query, max_results, language)
        if not repos:
            return []
        return self._collect_readmes(repos, topic=topic)

    def collect_repos(
        self,
        repos: list[str],
        topic: str = "",
    ) -> list[dict]:
        """
        Принимает явный список репозиториев в формате 'owner/repo'.

        Args:
            repos: список строк вида ['langchain-ai/langchain', 'ggerganov/llama.cpp']
            topic: тема для поля extra
        """
        repo_items = []
        for r in repos:
            parts = r.strip().split("/")
            if len(parts) != 2:
                logger.warning(f"GitHubCollector: неверный формат репо '{r}', ожидается 'owner/repo'")
                continue
            repo_items.append({"full_name": r, "owner": {"login": parts[0]}, "name": parts[1],
                                "description": "", "html_url": f"https://github.com/{r}",
                                "stargazers_count": 0})
        return self._collect_readmes(repo_items, topic=topic)

    # ── Внутренние методы ────────────────────────────────────────────────────

    def _search_repos(
        self,
        query: str,
        max_results: int,
        language: str,
    ) -> list[dict]:
        """Поиск репозиториев через GitHub Search API, сортировка по звёздам."""
        q = query
        if language:
            q += f" language:{language}"

        params = {
            "q":        q,
            "sort":     "stars",
            "order":    "desc",
            "per_page": min(max_results, 30),
        }
        try:
            resp = self._session.get(_SEARCH_URL, params=params, timeout=self.timeout)
            resp.raise_for_status()
            data  = resp.json()
            items = data.get("items", [])
            logger.info(f"GitHubCollector: найдено {len(items)} репо для '{query}'")
            time.sleep(self.delay)
            return items[:max_results]
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response else 0
            logger.error(f"GitHubCollector search HTTP {status}: {exc}")
            if status == 403:
                logger.warning("GitHubCollector: превышен rate limit. Установи GITHUB_TOKEN.")
            log_failure(topic="", source_type="github", url=_SEARCH_URL,
                        name=query, reason=str(exc), http_status=status)
            return []
        except Exception as exc:
            logger.error(f"GitHubCollector search error: {exc}")
            log_failure(topic="", source_type="github", url=_SEARCH_URL,
                        name=query, reason=str(exc), http_status=0)
            return []

    def _fetch_readme(self, owner: str, repo: str) -> str:
        """Скачивает README репозитория (base64 → текст)."""
        url = _README_URL.format(owner=owner, repo=repo)
        try:
            resp = self._session.get(url, timeout=self.timeout)
            if resp.status_code == 404:
                return ""
            resp.raise_for_status()
            data    = resp.json()
            encoded = data.get("content", "")
            decoded = base64.b64decode(encoded).decode("utf-8", errors="replace")
            time.sleep(self.delay)
            return decoded
        except Exception as exc:
            logger.debug(f"GitHubCollector README error [{owner}/{repo}]: {exc}")
            return ""

    def _collect_readmes(self, repos: list[dict], topic: str) -> list[dict]:
        """Для каждого репозитория скачивает README и возвращает документы."""
        results = []
        for repo in repos:
            full_name = repo.get("full_name", "")
            owner     = repo.get("owner", {}).get("login", "")
            name      = repo.get("name", "")
            desc      = repo.get("description") or ""
            stars     = repo.get("stargazers_count", 0)
            html_url  = repo.get("html_url", f"https://github.com/{full_name}")

            readme_raw = self._fetch_readme(owner, name)
            readme     = _clean_markdown(readme_raw)

            if not readme and not desc:
                logger.debug(f"GitHubCollector: пропускаю {full_name} — нет контента")
                continue

            # Обрезаем слишком длинные README
            if len(readme) > self.max_readme:
                readme = readme[:self.max_readme] + "\n\n[...README обрезан...]"

            text = f"GitHub Repository: {full_name}\nDescription: {desc}\nStars: {stars}\n\n{readme}"

            results.append({
                "text":  text,
                "title": f"{full_name} — {desc[:80]}" if desc else full_name,
                "url":   html_url,
                "topic": topic,
                "extra": {
                    "journal":  "GitHub",
                    "stars":    stars,
                    "repo":     full_name,
                },
            })
            logger.success(f"  GitHub ✓ {full_name} ({stars:,} ⭐)")

        logger.info(f"GitHubCollector: собрано {len(results)} репозиториев")
        return results
