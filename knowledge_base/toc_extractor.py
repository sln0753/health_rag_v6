# health_knowledge_system/knowledge_base/toc_extractor.py
# Извлечение оглавления (TOC) из документа через qwen3.5:4b.
# Вызывается один раз при загрузке документа в базу знаний.
# TOC сохраняется как специальный чанк chunk_type="toc" в ChromaDB.

import re
import sys
from collections import Counter
from pathlib import Path
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.llm_router import get_router
from core.config import TaskComplexity, TOC_MODEL, OLLAMA_BASE_URL

# ─── Промпт для извлечения оглавления ────────────────────────────────────────
# Цель: получить структурированный список ключевых тем документа.
# Требования к промпту:
#   - работает для русских и английских текстов
#   - выдаёт только темы, без лишних слов
#   - строго ограниченный формат (одна тема = одна строка)
#   - не галлюцинирует — только то что реально есть в тексте

TOC_SYSTEM = """Ты — научный редактор. Анализируешь научные тексты и извлекаешь
из них структуру содержания. Отвечай только на русском языке."""

TOC_PROMPT = """Прочитай текст и выдели 5-8 ключевых тем, которые в нём рассматриваются.

Правила:
- Каждая тема — одна строка, 4-8 слов, без номеров и маркеров
- Только то, что реально есть в тексте — не добавляй ничего лишнего
- На русском языке, даже если текст на английском
- Никаких пояснений до или после списка — только сами темы

Текст:
{text}

Ключевые темы:"""

# Минимальный стоп-лист для быстрого TOC (без LLM)
_FAST_STOP = frozenset(
    "и в на с по для от из к о а у же бы или что это как при всех также more the and of in to a an".split()
)


class TocExtractor:
    """
    Извлекает оглавление из текста документа через qwen3.5:4b.

    Использует самую быструю локальную модель (4b) —
    задача простая, глубокого анализа не требует.
    Результат кэшируется в ChromaDB как chunk_type="toc".
    """

    # Максимальный размер текста для анализа (символов)
    # qwen3.5:4b-32k — берём первые ~8000 символов, этого достаточно
    MAX_TEXT_LEN = 8000
    FAST_TEXT_LEN = 4000

    def __init__(self, model: str = TOC_MODEL):
        self._model = model
        self._router = get_router()
        logger.info(f"TocExtractor: модель = {self._model}")

    def extract(self, text: str, title: str = "") -> str:
        """
        Извлекает оглавление из текста документа.

        Args:
            text:  Полный текст документа
            title: Заголовок документа (для лога)

        Returns:
            Строка с оглавлением — темы через перенос строки
        """
        # Берём начало документа — обычно там самая плотная информация
        truncated = text[:self.MAX_TEXT_LEN].strip()

        if len(truncated) < 200:
            logger.warning(f"Текст слишком короткий для TOC: '{title}'")
            return title or "Нет данных"

        try:
            raw = self._router.complete_with_model(
                model_name=self._model,
                prompt=TOC_PROMPT.format(text=truncated),
                system_prompt=TOC_SYSTEM,
                temperature=0.1,   # низкая температура = стабильный вывод
                max_tokens=400,
            )
            toc = self._clean(raw)
            logger.debug(f"TOC для '{title[:50]}': {len(toc.splitlines())} тем")
            return toc

        except Exception as e:
            logger.error(f"Ошибка TOC для '{title}': {e}")
            return title or "Ошибка извлечения TOC"

    def extract_fast(self, text: str, title: str = "") -> str:
        """
        Быстрый TOC без LLM: частотные ключевые слова + заголовки из текста.
        ~мс на документ vs 3–15 с у Ollama.
        """
        truncated = text[: self.FAST_TEXT_LEN].strip()
        if len(truncated) < 200:
            return title or "Нет данных"

        lines: list[str] = []
        if title:
            lines.append(title.strip()[:80])

        for raw_line in truncated.splitlines()[:40]:
            line = raw_line.strip()
            if 8 <= len(line) <= 120 and not line.endswith("."):
                if re.match(r"^#{1,3}\s+", line):
                    lines.append(re.sub(r"^#{1,3}\s+", "", line)[:80])
                elif line.isupper() or (line[0].isupper() and line.count(" ") <= 12):
                    lines.append(line[:80])

        words = re.findall(r"[а-яёa-z]{5,}", truncated.lower())
        for word, _ in Counter(w for w in words if w not in _FAST_STOP).most_common(8):
            if word not in {ln.lower() for ln in lines}:
                lines.append(word)

        seen: set[str] = set()
        out: list[str] = []
        for line in lines:
            key = line.lower()
            if key in seen or len(line) < 4:
                continue
            seen.add(key)
            out.append(line)
            if len(out) >= 8:
                break
        return "\n".join(out) if out else (title or "Нет данных")

    def extract_for_chunks(self, chunks: list, title: str = "") -> str:
        """
        Извлекает TOC из набора чанков документа.
        Используется когда полного текста уже нет — только чанки в базе.

        Args:
            chunks: Список объектов Chunk или строк
            title:  Заголовок документа

        Returns:
            Строка с оглавлением
        """
        # Собираем текст из large-чанков (они содержательнее small)
        texts = []
        for c in chunks:
            if hasattr(c, "text"):
                texts.append(c.text)
            elif isinstance(c, str):
                texts.append(c)

        combined = "\n\n".join(texts)
        return self.extract(combined, title)

    @staticmethod
    def _clean(raw: str) -> str:
        """
        Очищает ответ модели от лишнего:
        убирает номера, маркеры, пустые строки, вводные фразы.
        """
        import re
        lines = []
        for line in raw.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            # Убираем нумерацию: "1.", "1)", "- ", "• "
            line = re.sub(r'^[\d]+[.)]\s*', '', line)
            line = re.sub(r'^[-•*]\s*', '', line)
            # Пропускаем вводные фразы типа "Ключевые темы:", "Вот темы:"
            if re.match(r'^(ключевые|основные|вот|темы|содержание|оглавление)', line.lower()):
                continue
            if len(line) > 5:
                lines.append(line)
        return "\n".join(lines)


# Синглтон
_extractor_instance = None


def get_toc_extractor(model: str = TOC_MODEL) -> TocExtractor:
    """Возвращает глобальный экземпляр TocExtractor.
    Если модель изменилась — пересоздаёт экземпляр."""
    global _extractor_instance
    if _extractor_instance is None or _extractor_instance._model != model:
        _extractor_instance = TocExtractor(model=model)
    return _extractor_instance
