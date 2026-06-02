# health_knowledge_system/collectors/youtube_collector.py
# Скачивает аудио с YouTube и транскрибирует через Whisper.
# Требования: pip install yt-dlp openai-whisper
# Поддерживает: одиночные видео, плейлисты, каналы.

import os
import json
import tempfile
import subprocess
from pathlib import Path
from dataclasses import dataclass
from typing import Optional
from loguru import logger


@dataclass
class YoutubeTranscription:
    """Транскрипция одного YouTube-видео."""
    url:    str
    title:  str
    text:   str
    topic:  str = ""
    source: str = "youtube"
    lang:   str = "en"
    video_id: str = ""


class YoutubeCollector:
    """
    Скачивает аудио с YouTube и транскрибирует через Whisper.

    Параметры:
        whisper_model: "tiny", "base", "small", "medium", "large"
        lang:          язык видео (en, ru, ...) — подсказка для Whisper
        output_dir:    папка для временных файлов (по умолчанию — системный temp)
        max_videos:    максимум видео из плейлиста/канала
    """

    def __init__(
        self,
        whisper_model: str = "base",
        lang: str = "en",
        output_dir: Optional[str] = None,
        max_videos: int = 5,
    ):
        self.whisper_model = whisper_model
        self.lang          = lang
        self.max_videos    = max_videos
        self.output_dir    = Path(output_dir) if output_dir else Path(tempfile.gettempdir()) / "yt_collector"
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def collect(
        self,
        url: str,
        topic: str = "",
        name: str = "",
        lang: Optional[str] = None,
        max_videos: Optional[int] = None,
    ) -> list[YoutubeTranscription]:
        """
        Скачивает и транскрибирует видео по URL.
        URL может быть: одиночным видео, плейлистом или каналом.
        """
        lang       = lang or self.lang
        max_videos = max_videos or self.max_videos

        logger.info(f"YoutubeCollector: {name or url} (до {max_videos} видео)")

        # Получаем список видео из URL
        video_urls = self._get_video_urls(url, max_videos)
        if not video_urls:
            logger.warning(f"Видео не найдены: {url}")
            return []

        logger.info(f"  Найдено видео: {len(video_urls)}")
        results = []
        for i, (vid_url, vid_title) in enumerate(video_urls, 1):
            logger.info(f"  [{i}/{len(video_urls)}] {vid_title[:60]}")
            tr = self._process_video(vid_url, vid_title, topic=topic, lang=lang)
            if tr:
                results.append(tr)

        logger.success(f"  Транскрибировано: {len(results)}/{len(video_urls)}")
        return results

    def _get_video_urls(self, url: str, max_videos: int) -> list[tuple[str, str]]:
        """Получает список (url, title) видео через yt-dlp --flat-playlist."""
        try:
            cmd = [
                "yt-dlp",
                "--flat-playlist",
                "--print", "%(webpage_url)s\t%(title)s",
                "--playlist-end", str(max_videos),
                "--no-warnings",
                "--quiet",
                url,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if result.returncode != 0:
                logger.error(f"yt-dlp ошибка: {result.stderr[:200]}")
                return []

            videos = []
            for line in result.stdout.strip().splitlines():
                if "\t" in line:
                    vid_url, title = line.split("\t", 1)
                    videos.append((vid_url.strip(), title.strip()))
                elif line.strip():
                    # Одиночное видео без заголовка
                    videos.append((line.strip(), ""))
            return videos[:max_videos]

        except subprocess.TimeoutExpired:
            logger.error("yt-dlp timeout при получении списка видео")
            return []
        except FileNotFoundError:
            logger.error("yt-dlp не установлен. Выполни: pip install yt-dlp")
            return []

    def _process_video(
        self,
        url: str,
        title: str,
        topic: str,
        lang: str,
    ) -> Optional[YoutubeTranscription]:
        """Скачивает аудио и транскрибирует одно видео."""
        # Извлекаем video_id
        video_id = self._extract_video_id(url)
        audio_path = self.output_dir / f"{video_id}.wav"
        txt_path   = self.output_dir / f"{video_id}.txt"

        try:
            # Проверяем кэш — если транскрипция уже есть, используем её
            if txt_path.exists() and txt_path.stat().st_size > 100:
                text = txt_path.read_text(encoding="utf-8").strip()
                logger.info(f"    Из кэша: {txt_path.name}")
                return YoutubeTranscription(
                    url=url, title=title or video_id, text=text,
                    topic=topic, lang=lang, video_id=video_id,
                )

            # Скачиваем аудио
            logger.info(f"    Скачиваю аудио...")
            dl_cmd = [
                "yt-dlp",
                "-x", "--audio-format", "wav",
                "--audio-quality", "0",
                "-o", str(audio_path.with_suffix(".%(ext)s")),
                "--no-warnings", "--quiet",
                url,
            ]
            result = subprocess.run(dl_cmd, capture_output=True, text=True, timeout=300)
            if result.returncode != 0:
                logger.error(f"    Ошибка скачивания: {result.stderr[:200]}")
                return None

            # Ищем скачанный файл (расширение может отличаться)
            downloaded = list(self.output_dir.glob(f"{video_id}.*"))
            downloaded = [f for f in downloaded if f.suffix in ('.wav', '.mp3', '.m4a', '.webm', '.opus')]
            if not downloaded:
                logger.error(f"    Аудиофайл не найден после скачивания")
                return None
            audio_file = downloaded[0]

            # Транскрибируем через Whisper
            logger.info(f"    Транскрибирую ({self.whisper_model})...")
            whisper_cmd = [
                "python3", "-m", "whisper",
                str(audio_file),
                "--model", self.whisper_model,
                "--language", lang,
                "--output_format", "txt",
                "--output_dir", str(self.output_dir),
                "--verbose", "False",
            ]
            result = subprocess.run(whisper_cmd, capture_output=True, text=True, timeout=1800)
            if result.returncode != 0:
                logger.error(f"    Whisper ошибка: {result.stderr[:200]}")
                return None

            # Whisper создаёт файл с именем аудио + .txt
            whisper_txt = audio_file.with_suffix(".txt")
            if not whisper_txt.exists():
                # Пробуем найти по имени без расширения
                candidates = list(self.output_dir.glob(f"{audio_file.stem}.txt"))
                if not candidates:
                    logger.error(f"    Whisper не создал .txt файл")
                    return None
                whisper_txt = candidates[0]

            text = whisper_txt.read_text(encoding="utf-8").strip()
            # Сохраняем в стандартный кэш
            txt_path.write_text(text, encoding="utf-8")

            # Чистим аудиофайл
            try:
                audio_file.unlink()
            except Exception:
                pass

            if len(text) < 100:
                logger.warning(f"    Слишком короткая транскрипция: {len(text)} символов")
                return None

            logger.success(f"    Готово: {len(text)} символов")
            return YoutubeTranscription(
                url=url, title=title or video_id, text=text,
                topic=topic, lang=lang, video_id=video_id,
            )

        except subprocess.TimeoutExpired:
            logger.error(f"    Timeout при обработке {url}")
            return None
        except Exception as e:
            logger.error(f"    Ошибка {url}: {e}")
            return None

    @staticmethod
    def _extract_video_id(url: str) -> str:
        """Извлекает video_id из URL или возвращает хэш URL."""
        import re
        m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
        if m:
            return m.group(1)
        import hashlib
        return hashlib.md5(url.encode()).hexdigest()[:11]
