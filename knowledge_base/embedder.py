# health_knowledge_system/knowledge_base/embedder.py
# Генерация эмбеддингов через локальную модель bge-m3 (Ollama).
# Использует ollama Python-библиотеку напрямую — надёжнее REST API.

import math
import ollama
from loguru import logger

from core.config import EMBEDDING_MODEL, EMBEDDING_BASE_URL, CHUNK_SIZE_SMALL


class Embedder:
    """
    Генератор эмбеддингов через ollama Python-библиотеку.

    Использует bge-m3:latest — 1.2GB, мультиязычная модель,
    отлично подходит для русских и английских медицинских текстов.
    Работает полностью локально, без интернета и затрат.
    """

    def __init__(
        self,
        model:    str = EMBEDDING_MODEL,
        base_url: str = EMBEDDING_BASE_URL,
    ):
        self.model = model
        self._client = ollama.Client(host=base_url)
        self._check_model()

    def _check_model(self):
        """Проверяет доступность модели в Ollama."""
        try:
            models = [m.model for m in self._client.list().models]
            model_short = self.model.replace(":latest", "")
            if not any(model_short in m for m in models):
                logger.warning(
                    f"Модель {self.model} не найдена. Запусти: ollama pull {self.model}"
                )
            else:
                logger.info(f"Embedder готов: {self.model}")
        except Exception as e:
            logger.error(f"Ollama недоступна: {e}")

    def embed(self, text: str) -> list[float]:
        """
        Генерирует эмбеддинг для одного текста.

        Args:
            text: Входной текст

        Returns:
            Вектор эмбеддинга (список float)
        """
        # Обрезаем слишком длинный текст (~4 символа = 1 токен)
        text = text[:CHUNK_SIZE_SMALL * 4]

        response = self._client.embeddings(model=self.model, prompt=text)
        return response["embedding"]

    def embed_batch(
        self,
        texts:      list[str],
        batch_size: int = 16,
    ) -> list[list[float]]:
        """
        Генерирует эмбеддинги для списка текстов батчами.

        Args:
            texts:      Список текстов
            batch_size: Размер батча

        Returns:
            Список векторов эмбеддингов
        """
        results = []
        total = len(texts)

        for i in range(0, total, batch_size):
            batch = texts[i: i + batch_size]
            logger.debug(
                f"Эмбеддинг батча {i // batch_size + 1} / {(total - 1) // batch_size + 1}"
            )
            for text in batch:
                results.append(self.embed(text))

        logger.info(f"Создано {len(results)} эмбеддингов")
        return results

    def similarity(
        self,
        vec_a: list[float],
        vec_b: list[float],
    ) -> float:
        """
        Косинусное сходство между двумя векторами.

        Returns:
            float от 0 до 1 (1 = идентичные тексты)
        """
        dot    = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = math.sqrt(sum(a * a for a in vec_a))
        norm_b = math.sqrt(sum(b * b for b in vec_b))

        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)


# Синглтон
_embedder_instance = None


def get_embedder() -> Embedder:
    """Возвращает глобальный экземпляр Embedder."""
    global _embedder_instance
    if _embedder_instance is None:
        _embedder_instance = Embedder()
    return _embedder_instance
