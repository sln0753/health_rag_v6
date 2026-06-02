# health_knowledge_system/knowledge_base/chunker.py
# Иерархический разбивщик текстов на чанки.
# Маленькие чанки (512 токенов) — для точного семантического поиска.
# Большие чанки (2048 токенов) — как контекст для ответа LLM.

import re
from dataclasses import dataclass, field
from typing import Optional
from loguru import logger

from core.config import CHUNK_SIZE_SMALL, CHUNK_SIZE_LARGE, CHUNK_OVERLAP


@dataclass
class Chunk:
    """Один чанк текста с метаданными."""
    text:       str
    chunk_type: str          # "small" | "large"
    index:      int          # порядковый номер чанка в документе
    doc_id:     str          # ID родительского документа
    metadata:   dict = field(default_factory=dict)


class TextChunker:
    """
    Иерархический разбивщик текстов.

    Стратегия:
    1. Сначала делим на крупные смысловые блоки (по абзацам / заголовкам)
    2. Крупные блоки дополнительно дробим на маленькие чанки с перекрытием
    3. Оба уровня сохраняются: маленькие — для поиска, большие — для контекста
    """

    def __init__(
        self,
        small_size:  int = CHUNK_SIZE_SMALL,
        large_size:  int = CHUNK_SIZE_LARGE,
        overlap:     int = CHUNK_OVERLAP,
    ):
        self.small_size = small_size
        self.large_size = large_size
        self.overlap    = overlap

    def chunk(
        self,
        text:    str,
        doc_id:  str,
        metadata: Optional[dict] = None,
    ) -> list[Chunk]:
        """
        Разбивает документ на иерархические чанки.

        Args:
            text:     Исходный текст документа
            doc_id:   Уникальный ID документа
            metadata: Метаданные (source, topic, url, ...)

        Returns:
            Список чанков (small + large)
        """
        meta = metadata or {}
        text = self._clean_text(text)

        if not text.strip():
            return []

        # Шаг 1: крупные блоки
        large_blocks = self._split_large(text)

        chunks = []
        small_idx = 0
        large_idx = 0

        for block in large_blocks:
            if len(block) < 50:   # слишком короткий блок — пропускаем
                continue

            # Добавляем большой чанк
            chunks.append(Chunk(
                text=block,
                chunk_type="large",
                index=large_idx,
                doc_id=doc_id,
                metadata={**meta, "chunk_type": "large"},
            ))
            large_idx += 1

            # Шаг 2: делим крупный блок на маленькие
            small_pieces = self._split_small(block)
            for piece in small_pieces:
                if len(piece) < 30:
                    continue
                chunks.append(Chunk(
                    text=piece,
                    chunk_type="small",
                    index=small_idx,
                    doc_id=doc_id,
                    metadata={**meta, "chunk_type": "small"},
                ))
                small_idx += 1

        logger.debug(
            f"Чанкинг doc_id={doc_id[:8]}: {len(text)} символов → "
            f"{large_idx} крупных + {small_idx} маленьких чанков"
        )
        return chunks

    def _split_large(self, text: str) -> list[str]:
        """
        Делит текст на крупные блоки по абзацам и заголовкам.
        Объединяет маленькие абзацы до достижения large_size символов.
        """
        # Разбиваем по двойным переносам строк (абзацы)
        paragraphs = re.split(r"\n{2,}", text)

        blocks = []
        current = ""

        for para in paragraphs:
            para = para.strip()
            if not para:
                continue

            # Если добавление абзаца не превысит large_size — добавляем
            if len(current) + len(para) + 2 <= self.large_size:
                current = f"{current}\n\n{para}".strip()
            else:
                if current:
                    blocks.append(current)
                # Абзац сам по себе длиннее large_size — дробим
                if len(para) > self.large_size:
                    blocks.extend(self._split_by_size(para, self.large_size, self.overlap))
                    current = ""
                else:
                    current = para

        if current:
            blocks.append(current)

        return blocks

    def _split_small(self, text: str) -> list[str]:
        """Дробит текст на маленькие чанки с перекрытием."""
        if len(text) <= self.small_size:
            return [text]
        return self._split_by_size(text, self.small_size, self.overlap)

    def _split_by_size(self, text: str, size: int, overlap: int) -> list[str]:
        """Базовое деление на чанки фиксированного размера с перекрытием."""
        words = text.split()
        chunks = []
        start = 0

        # Приблизительно: 1 слово ≈ 5 символов
        word_size = max(1, size // 5)
        word_overlap = max(0, overlap // 5)

        while start < len(words):
            end = min(start + word_size, len(words))
            chunk = " ".join(words[start:end])
            chunks.append(chunk)
            start += word_size - word_overlap

        return chunks

    @staticmethod
    def _clean_text(text: str) -> str:
        """Базовая очистка текста."""
        # Убираем множественные пробелы
        text = re.sub(r" {2,}", " ", text)
        # Убираем множественные переносы строк (больше 2)
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Убираем HTML-теги если остались
        text = re.sub(r"<[^>]+>", "", text)
        # Убираем служебные символы
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
        return text.strip()


# Синглтон
_chunker_instance: Optional[TextChunker] = None


def get_chunker() -> TextChunker:
    """Возвращает глобальный экземпляр TextChunker."""
    global _chunker_instance
    if _chunker_instance is None:
        _chunker_instance = TextChunker()
    return _chunker_instance
