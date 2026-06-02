# health_knowledge_system/agents/curator_agent.py
# LLM-куратор базы знаний: предлагает источники для заданной темы,
# пользователь одобряет/отклоняет, одобренные добавляются в manifest.yaml
#
# Использование:
#   from agents.curator_agent import CuratorAgent
#   agent = CuratorAgent()
#   suggestions = agent.suggest(topic="hipporag", n=10)
#   agent.apply_approved(topic="hipporag", suggestions=suggestions)

import sys
import json
import re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml
from loguru import logger
from typing import Optional

from core.llm_router import get_router
from core.config import TaskComplexity

MANIFEST_PATH = Path(__file__).resolve().parent.parent / "manifest.yaml"

CURATOR_SYSTEM = """Ты — научный куратор базы знаний. Твоя задача — предложить
конкретные источники (статьи, книги, отчёты, веб-страницы, Wikipedia-статьи,
PubMed-запросы) для заданной темы исследования.
Отвечай строго в формате JSON — без пояснений, только JSON."""

CURATOR_PROMPT = """Тема базы знаний: «{topic_name}»
Описание: {description}

Уже есть в манифесте:
{existing}

Предложи {n} новых источников для этой темы, которых ещё нет.
Разнообразь типы: Wikipedia, PubMed, конкретные URL (arxiv, отчёты, нормативка).
Для русскоязычной тематики включи русские источники.

Ответь ТОЛЬКО валидным JSON-массивом:
[
  {{
    "type": "wikipedia",
    "title": "Название статьи",
    "lang": "ru"
  }},
  {{
    "type": "pubmed",
    "query": "поисковый запрос на английском",
    "max_results": 5
  }},
  {{
    "type": "url",
    "url": "https://...",
    "title": "Название документа",
    "lang": "ru"
  }}
]"""


class CuratorAgent:
    """
    Агент-куратор: предлагает источники для темы с помощью LLM,
    интерактивно принимает одобрение пользователя и обновляет manifest.yaml.
    """

    def __init__(self, manifest_path: Path = MANIFEST_PATH, model: str = "qwen3.5:9b"):
        self.manifest_path = manifest_path
        self.model = model
        self.router = get_router()

    def _load_manifest(self) -> dict:
        with open(self.manifest_path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def _save_manifest(self, manifest: dict):
        with open(self.manifest_path, "w", encoding="utf-8") as f:
            yaml.dump(manifest, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

    def _format_existing(self, topic_cfg: dict) -> str:
        """Форматирует уже существующие источники для промпта."""
        lines = []
        sources = topic_cfg.get("sources", {})
        for wiki in sources.get("wikipedia", []):
            lines.append(f"- Wikipedia: {wiki['title']} ({wiki.get('lang','?')})")
        for pub in sources.get("pubmed", []):
            lines.append(f"- PubMed: {pub['query']}")
        for url in sources.get("urls", []):
            lines.append(f"- URL: {url.get('title', url['url'])}")
        for f in sources.get("files", []):
            lines.append(f"- Файл: {f.get('title', f.get('path','?'))}")
        return "\n".join(lines) if lines else "— пусто —"

    def suggest(self, topic: str, n: int = 8) -> list[dict]:
        """Генерирует предложения источников для темы через LLM."""
        manifest = self._load_manifest()
        topic_cfg = manifest.get("topics", {}).get(topic, {})
        if not topic_cfg:
            logger.error(f"Тема '{topic}' не найдена в манифесте")
            return []

        description = topic_cfg.get("description", topic)
        existing = self._format_existing(topic_cfg)

        prompt = CURATOR_PROMPT.format(
            topic_name=topic,
            description=description,
            existing=existing,
            n=n,
        )

        logger.info(f"Запрашиваю предложения у LLM ({self.model})...")
        raw = self.router.complete_with_model(
            model_name=self.model,
            prompt=prompt,
            system_prompt=CURATOR_SYSTEM,
            temperature=0.4,
            max_tokens=1200,
        )

        match = re.search(r'\[.*\]', raw, re.DOTALL)
        if not match:
            logger.error("LLM вернул невалидный JSON")
            return []

        try:
            suggestions = json.loads(match.group())
            logger.info(f"Получено {len(suggestions)} предложений")
            return suggestions
        except json.JSONDecodeError as e:
            logger.error(f"Ошибка парсинга JSON: {e}")
            return []

    def apply_approved(self, topic: str, suggestions: list[dict]):
        """Добавляет одобренные источники в manifest.yaml."""
        if not suggestions:
            return

        manifest = self._load_manifest()
        topic_cfg = manifest.setdefault("topics", {}).setdefault(topic, {})
        sources = topic_cfg.setdefault("sources", {})

        added = {"wikipedia": 0, "pubmed": 0, "urls": 0}

        for s in suggestions:
            stype = s.get("type", "")
            if stype == "wikipedia":
                sources.setdefault("wikipedia", []).append({
                    "title": s["title"],
                    "lang": s.get("lang", "en"),
                })
                added["wikipedia"] += 1
            elif stype == "pubmed":
                sources.setdefault("pubmed", []).append({
                    "query": s["query"],
                    "max_results": s.get("max_results", 5),
                })
                added["pubmed"] += 1
            elif stype == "url":
                sources.setdefault("urls", []).append({
                    "url": s["url"],
                    "title": s.get("title", s["url"]),
                    "lang": s.get("lang", "en"),
                })
                added["urls"] += 1

        self._save_manifest(manifest)
        total = sum(added.values())
        logger.info(
            f"Добавлено в манифест: {total} источников "
            f"(Wikipedia: {added['wikipedia']}, PubMed: {added['pubmed']}, URL: {added['urls']})"
        )

    def add_topic(self, topic: str, description: str):
        """Добавляет новую тему в манифест."""
        manifest = self._load_manifest()
        if topic in manifest.get("topics", {}):
            logger.warning(f"Тема '{topic}' уже существует")
            return
        manifest.setdefault("topics", {})[topic] = {
            "description": description,
            "languages": ["ru"],
            "sources": {},
        }
        self._save_manifest(manifest)
        logger.info(f"Тема '{topic}' добавлена в манифест")
