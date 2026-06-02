# health_knowledge_system/collectors/transcription_collector.py
# Загружает транскрипции YouTube-видео из локальной папки.
# Поддерживает .txt (plain text) и .json (формат Whisper).
# Использование: TranscriptionCollector().collect_folder("/path/to/folder", topic="mitochondria")

import json
from pathlib import Path
from dataclasses import dataclass
from typing import Optional
from loguru import logger


@dataclass
class Transcription:
    """Одна транскрипция видео."""
    title:  str
    text:   str
    topic:  str = ""
    source: str = "youtube"
    lang:   str = "en"
    url:    str = ""


class TranscriptionCollector:
    """
    Читает транскрипции из папки.

    Поддерживаемые форматы:
    - .txt  — обычный текст, имя файла используется как заголовок
    - .json — формат Whisper: {"text": "...", "segments": [...]}
               или {"title": "...", "text": "..."}
    """

    def __init__(self, lang: str = "en"):
        self.lang = lang

    def collect_folder(
        self,
        folder: str,
        topic: str = "",
        lang: Optional[str] = None,
    ) -> list[Transcription]:
        """
        Читает все .txt и .json файлы в папке.
        Возвращает список Transcription.
        """
        path = Path(folder)
        if not path.exists():
            logger.error(f"Папка не существует: {folder}")
            return []

        lang = lang or self.lang
        results = []

        files = sorted(list(path.glob("*.txt")) + list(path.glob("*.json")))
        logger.info(f"TranscriptionCollector: найдено {len(files)} файлов в {folder}")

        for f in files:
            tr = self._read_file(f, topic=topic, lang=lang)
            if tr:
                results.append(tr)

        logger.info(f"  → Загружено {len(results)} транскрипций")
        return results

    def _read_file(self, path: Path, topic: str, lang: str) -> Optional[Transcription]:
        """Читает один файл и возвращает Transcription или None."""
        try:
            if path.suffix == ".txt":
                text = path.read_text(encoding="utf-8").strip()
                title = path.stem.replace("_", " ").replace("-", " ")
                if len(text) < 100:
                    logger.warning(f"Слишком короткий файл: {path.name}")
                    return None
                return Transcription(title=title, text=text, topic=topic,
                                     source="youtube", lang=lang)

            elif path.suffix == ".json":
                data = json.loads(path.read_text(encoding="utf-8"))
                # Формат Whisper: {"text": "...", "segments": [...]}
                if "text" in data:
                    text  = data["text"].strip()
                    title = data.get("title") or data.get("name") or path.stem.replace("_", " ")
                    url   = data.get("url") or data.get("webpage_url") or ""
                    lang  = data.get("language") or lang
                    if len(text) < 100:
                        return None
                    return Transcription(title=title, text=text, topic=topic,
                                         source="youtube", lang=lang, url=url)
                # Формат с segments но без text — собираем из сегментов
                elif "segments" in data:
                    segments = data["segments"]
                    text = " ".join(s.get("text", "") for s in segments).strip()
                    title = data.get("title") or path.stem.replace("_", " ")
                    if len(text) < 100:
                        return None
                    return Transcription(title=title, text=text, topic=topic,
                                         source="youtube", lang=lang)

        except Exception as e:
            logger.error(f"Ошибка чтения {path.name}: {e}")

        return None
