# health_knowledge_system/collectors/manifest_collector.py
# Читает manifest.yaml и загружает источники всех типов в базу знаний.
# Поддерживаемые типы: files, wikipedia, pubmed, urls
#
# Использование:
#   from collectors.manifest_collector import ManifestCollector
#   mc = ManifestCollector()
#   mc.sync_topic("mitochondria")   # синхронизировать одну тему
#   mc.sync_all()                   # синхронизировать все темы

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import re
import subprocess
import tempfile
import yaml
from loguru import logger
from typing import Optional

from agents.ingestion_agent import IngestionAgent


MANIFEST_PATH = Path(__file__).resolve().parent.parent / "manifest.yaml"

# Папка для кеша транскриптов YouTube (рядом с manifest.yaml)
YOUTUBE_CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "youtube_analysis" / "output"


class ManifestCollector:
    """
    Синхронизирует базу знаний согласно manifest.yaml.
    Для каждой темы обходит все источники и загружает новые документы.
    Уже загруженные документы пропускаются (дедупликация по doc_id в ChromaDB).
    """

    def __init__(self, manifest_path: Path = MANIFEST_PATH):
        self.manifest_path = manifest_path
        self.agent = IngestionAgent()
        self._manifest: Optional[dict] = None

    def load_manifest(self) -> dict:
        if self._manifest is None:
            with open(self.manifest_path, encoding="utf-8") as f:
                self._manifest = yaml.safe_load(f)
        return self._manifest

    def get_topics(self) -> list[str]:
        return list(self.load_manifest().get("topics", {}).keys())

    def sync_all(self):
        """Синхронизирует все темы из манифеста."""
        manifest = self.load_manifest()
        topics = manifest.get("topics", {})
        logger.info(f"Синхронизация {len(topics)} тем из манифеста")
        for topic_name in topics:
            self.sync_topic(topic_name)
        logger.info("Синхронизация завершена")

    def sync_topic(self, topic_name: str):
        """Синхронизирует одну тему."""
        manifest = self.load_manifest()
        topic_cfg = manifest.get("topics", {}).get(topic_name)
        if not topic_cfg:
            logger.error(f"Тема '{topic_name}' не найдена в манифесте")
            return

        logger.info(f"[{topic_name}] Синхронизация: {topic_cfg.get('description', '')}")
        sources = topic_cfg.get("sources", {})

        total_added = 0

        # ── Файлы ──────────────────────────────────────────────────────────────
        for file_cfg in sources.get("files", []):
            added = self._sync_files(topic_name, file_cfg)
            total_added += added

        # ── Wikipedia ─────────────────────────────────────────────────────────
        for wiki_cfg in sources.get("wikipedia", []):
            added = self._sync_wikipedia(topic_name, wiki_cfg)
            total_added += added

        # ── PubMed ────────────────────────────────────────────────────────────
        for pubmed_cfg in sources.get("pubmed", []):
            added = self._sync_pubmed(topic_name, pubmed_cfg)
            total_added += added

        # ── URLs ──────────────────────────────────────────────────────────────
        for url_cfg in sources.get("urls", []):
            added = self._sync_url(topic_name, url_cfg)
            total_added += added

        # ── YouTube ───────────────────────────────────────────────────────────
        for yt_cfg in sources.get("youtube", []):
            added = self._sync_youtube(topic_name, yt_cfg)
            total_added += added

        logger.info(f"[{topic_name}] Добавлено чанков: {total_added}")

    # ── Загрузчики по типу источника ─────────────────────────────────────────

    def _sync_files(self, topic: str, cfg: dict) -> int:
        """Загружает файлы — один конкретный или папку с паттерном."""
        added = 0

        # Одиночный файл
        if "path" in cfg and "pattern" not in cfg:
            file_path = Path(cfg["path"])
            if not file_path.is_absolute():
                file_path = self.manifest_path.parent / file_path
            if not file_path.exists():
                logger.warning(f"Файл не найден: {file_path}")
                return 0
            title = cfg.get("title", file_path.stem)
            added += self._ingest_file(file_path, topic, title)

        # Папка с паттерном
        elif "path" in cfg and "pattern" in cfg:
            folder = Path(cfg["path"])
            if not folder.is_absolute():
                folder = self.manifest_path.parent / folder
            if not folder.exists():
                logger.warning(f"Папка не найдена: {folder}")
                return 0
            files = sorted(folder.glob(cfg["pattern"]))
            for fp in files:
                title = fp.stem.replace("_", " ").title() if cfg.get("title_from_filename") else fp.stem
                added += self._ingest_file(fp, topic, title)

        return added

    def _ingest_file(self, path: Path, topic: str, title: str) -> int:
        """Загружает один файл через ingest_raw."""
        try:
            text = path.read_text(encoding="utf-8").strip()
            if not text:
                return 0
            result = self.agent.ingest_raw(
                text=text,
                title=title,
                source="file",
                topic=topic,
                url=str(path),
            )
            added = result.chunks_added
            logger.debug(f"  Файл '{title}': +{added} чанков")
            return added
        except Exception as e:
            logger.error(f"Ошибка загрузки файла {path}: {e}")
            return 0

    def _sync_wikipedia(self, topic: str, cfg: dict) -> int:
        """Загружает статью из Wikipedia."""
        try:
            from collectors.wikipedia_collector import WikipediaCollector
            wc = WikipediaCollector()
            article = wc.fetch_article(title=cfg["title"], lang=cfg.get("lang", "ru"))
            if not article:
                logger.warning(f"  Wikipedia: статья не найдена — {cfg['title']}")
                return 0
            article.topic = topic  # выставляем тему вручную
            result = self.agent.ingest_wikipedia(article)
            added = result.chunks_added
            logger.debug(f"  Wikipedia '{cfg['title']}': +{added} чанков")
            return added
        except Exception as e:
            logger.error(f"Ошибка Wikipedia '{cfg.get('title')}': {e}")
            return 0

    def _sync_pubmed(self, topic: str, cfg: dict) -> int:
        """Загружает статьи из PubMed по запросу."""
        try:
            import time
            from collectors.pubmed_collector import PubMedCollector
            pc = PubMedCollector(delay=1.5)  # 1.5s между запросами — безопасно без API-ключа
            pmids = pc.search_pmids(query=cfg["query"], max_results=cfg.get("max_results", 5))
            if not pmids:
                logger.warning(f"  PubMed: нет результатов — {cfg['query']}")
                return 0
            articles = []
            for pmid in pmids:
                for attempt in range(3):  # retry при 429
                    article = pc.fetch_article(pmid)
                    if article is not None:
                        articles.append(article)
                        break
                    time.sleep(3 * (attempt + 1))  # 3s, 6s, 9s
            for a in articles:
                a.topic = topic  # выставляем тему вручную
            results = self.agent.ingest_batch_pubmed(articles)
            added = sum(r.chunks_added for r in results)
            logger.debug(f"  PubMed '{cfg['query']}': {len(articles)} статей, +{added} чанков")
            return added
        except Exception as e:
            logger.error(f"Ошибка PubMed '{cfg.get('query')}': {e}")
            return 0

    def _sync_url(self, topic: str, cfg: dict) -> int:
        """Загружает текст по URL (arxiv, веб-страница)."""
        try:
            import requests
            from bs4 import BeautifulSoup

            url = cfg["url"]
            title = cfg.get("title", url)

            # Для arxiv — берём абстракт через API
            if "arxiv.org/abs/" in url:
                arxiv_id = url.split("/abs/")[-1].strip()
                api_url = f"https://export.arxiv.org/abs/{arxiv_id}"
                resp = requests.get(api_url, timeout=15)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
                abstract_block = soup.find("blockquote", class_="abstract")
                abstract = abstract_block.get_text(strip=True).lstrip("Abstract:").strip() if abstract_block else ""
                if not abstract:
                    logger.warning(f"  URL: не удалось извлечь абстракт — {url}")
                    return 0
                text = f"{title}\n\n{abstract}"
            else:
                resp = requests.get(url, timeout=15)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "nav", "footer"]):
                    tag.decompose()
                text = soup.get_text(separator="\n", strip=True)
                text = "\n".join(line for line in text.splitlines() if len(line) > 40)[:8000]

            if not text:
                return 0

            result = self.agent.ingest_raw(
                text=text,
                title=title,
                source="url",
                topic=topic,
                url=url,
            )
            added = result.chunks_added
            logger.debug(f"  URL '{title[:50]}': +{added} чанков")
            return added

        except Exception as e:
            logger.error(f"Ошибка URL '{cfg.get('url')}': {e}")
            return 0

    def _sync_youtube(self, topic: str, cfg: dict) -> int:
        """Скачивает YouTube-видео, транскрибирует mlx_whisper и загружает в базу.
        Resume: если транскрипт уже есть в кеше — пропускает скачивание.
        """
        url = cfg["url"]
        title = cfg.get("title", url)
        lang = cfg.get("lang", "ru")
        whisper_model = cfg.get("whisper_model", "mlx-community/whisper-base-mlx")

        # Извлекаем video_id для именования файлов
        match = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
        video_id = match.group(1) if match else re.sub(r"[^\w]", "_", url)[-20:]

        YOUTUBE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        transcript_path = YOUTUBE_CACHE_DIR / f"{video_id}.txt"
        audio_path = YOUTUBE_CACHE_DIR / f"{video_id}.wav"

        try:
            # ── Шаг 1: транскрипт уже есть → пропускаем скачивание ─────────
            if transcript_path.exists():
                logger.info(f"  YouTube '{title}': транскрипт найден в кеше, загружаю в базу")
            else:
                # ── Шаг 2: скачиваем аудио через yt-dlp ────────────────────
                logger.info(f"  YouTube '{title}': скачиваю аудио...")
                dl_cmd = [
                    "yt-dlp",
                    "--extract-audio",
                    "--audio-format", "wav",
                    "--audio-quality", "0",
                    "--output", str(YOUTUBE_CACHE_DIR / f"{video_id}.%(ext)s"),
                    "--cookies-from-browser", "chrome",
                    "--sleep-interval", "3",
                    "--max-sleep-interval", "8",
                    "--quiet",
                    url,
                ]
                result = subprocess.run(dl_cmd, capture_output=True, text=True, timeout=300)
                if result.returncode != 0:
                    logger.error(f"  yt-dlp ошибка: {result.stderr[:200]}")
                    return 0

                if not audio_path.exists():
                    logger.error(f"  Аудио не найдено после скачивания: {audio_path}")
                    return 0

                # ── Шаг 3: транскрибируем через mlx_whisper ────────────────
                logger.info(f"  YouTube '{title}': транскрибирую ({whisper_model})...")
                import mlx_whisper
                result_w = mlx_whisper.transcribe(
                    str(audio_path),
                    path_or_hf_repo=whisper_model,
                    language=lang if lang != "ru" else "Russian",
                    verbose=False,
                )
                transcript_text = result_w.get("text", "").strip()
                if not transcript_text:
                    logger.error(f"  Пустой транскрипт для '{title}'")
                    return 0

                transcript_path.write_text(transcript_text, encoding="utf-8")
                logger.info(f"  Транскрипт сохранён: {transcript_path}")

                # Удаляем wav чтобы не занимал место
                audio_path.unlink(missing_ok=True)

            # ── Шаг 4: загружаем транскрипт в базу ──────────────────────────
            text = transcript_path.read_text(encoding="utf-8").strip()
            if not text:
                return 0

            ingest_result = self.agent.ingest_raw(
                text=text,
                title=title,
                source="youtube",
                topic=topic,
                url=url,
                extra={"video_id": video_id, "lang": lang},
            )
            added = ingest_result.chunks_added
            logger.info(f"  YouTube '{title}': +{added} чанков")
            return added

        except Exception as e:
            logger.error(f"Ошибка YouTube '{title}': {e}")
            return 0
