# health_knowledge_system/core/llm_router.py
# Умный маршрутизатор LLM: выбирает модель по сложности задачи,
# длине текста и доступности локальных ресурсов.
# Ollama — через официальную Python-библиотеку (надёжнее LiteLLM).
# DeepSeek — через requests напрямую.

import time
from typing import Optional
from loguru import logger
import ollama
import requests

from .config import (
    TaskComplexity,
    MODEL_ROUTING,
    QWEN_4B_CONTEXT_MODELS,
    OLLAMA_BASE_URL,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
)


class LLMRouter:
    """
    Маршрутизатор LLM запросов.

    Логика выбора модели:
    1. SIMPLE  → qwen3.5:4b  (быстро, бесплатно)
    2. MEDIUM  → qwen3.5:9b  (баланс скорость/качество)
    3. COMPLEX → qwen3.6:35b (лучшее локальное качество)
    4. CLOUD   → DeepSeek    (когда нужен облачный fallback)

    Для длинных текстов автоматически выбирает нужное контекстное окно
    у qwen3.5:4b (16k / 32k / 64k / 128k).
    """

    def __init__(self):
        # Ollama-клиент с явным host
        self._ollama = ollama.Client(host=OLLAMA_BASE_URL)
        logger.info("LLMRouter инициализирован")

    def _select_model(
        self,
        complexity: TaskComplexity,
        text_length: int = 0,
    ) -> str:
        """Выбирает оптимальную модель под задачу и длину текста."""

        model = MODEL_ROUTING[complexity]

        # Для SIMPLE + длинный текст — подбираем нужное контекстное окно qwen3.5:4b
        if complexity == TaskComplexity.SIMPLE and text_length > 0:
            for ctx_size in sorted(QWEN_4B_CONTEXT_MODELS.keys()):
                if text_length <= ctx_size:
                    model = QWEN_4B_CONTEXT_MODELS[ctx_size]
                    break

        # Нет ключа DeepSeek — fallback на мощную локальную модель
        if complexity == TaskComplexity.CLOUD and not DEEPSEEK_API_KEY:
            logger.warning("DEEPSEEK_API_KEY не задан, используем qwen3.6:35b")
            model = MODEL_ROUTING[TaskComplexity.COMPLEX]

        logger.debug(f"Выбрана модель: {model} | complexity={complexity} | len={text_length}")
        return model

    def _call_ollama(
        self,
        model_name: str,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
    ) -> str:
        """Вызов локальной модели через ollama Python-библиотеку."""
        clean_name = model_name.replace("ollama/", "")

        response = self._ollama.chat(
            model=clean_name,
            messages=messages,
            options={
                "temperature": temperature,
                "num_predict": max_tokens,
            },
            think=False,   # отключаем thinking mode у Qwen3 моделей
        )

        # ollama >= 0.4 возвращает Pydantic ChatResponse
        content = response.message.content
        return content or ""

    def _call_deepseek(
        self,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
    ) -> str:
        """Вызов DeepSeek API через requests."""
        headers = {
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "deepseek-v4-flash",
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        resp = requests.post(
            f"{DEEPSEEK_BASE_URL}/chat/completions",
            json=payload,
            headers=headers,
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    def complete(
        self,
        prompt: str,
        complexity: TaskComplexity = TaskComplexity.MEDIUM,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> str:
        """
        Основной метод генерации текста.

        Args:
            prompt:        Пользовательский запрос
            complexity:    Сложность задачи (влияет на выбор модели)
            system_prompt: Системный промпт (опционально)
            temperature:   Температура генерации
            max_tokens:    Максимальное число токенов в ответе

        Returns:
            Сгенерированный текст
        """
        model = self._select_model(complexity, len(prompt))

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        start = time.time()
        try:
            if model.startswith("deepseek"):
                result = self._call_deepseek(messages, temperature, max_tokens)
            else:
                result = self._call_ollama(model, messages, temperature, max_tokens)

            elapsed = time.time() - start
            logger.info(f"[{model}] {len(prompt)} → {len(result)} chars | {elapsed:.1f}s")
            return result

        except Exception as e:
            logger.error(f"Ошибка модели {model}: {e}")
            # Fallback: пробуем простую модель
            if complexity != TaskComplexity.SIMPLE:
                logger.warning("Fallback на qwen3.5:4b")
                return self.complete(prompt, TaskComplexity.SIMPLE, system_prompt, temperature, max_tokens)
            raise

    def complete_with_model(
        self,
        model_name: str,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 400,
    ) -> str:
        """Вызов конкретной модели по имени — минуя маршрутизацию."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        import time
        start = time.time()
        if model_name.startswith("deepseek"):
            result = self._call_deepseek(messages, temperature, max_tokens)
        else:
            result = self._call_ollama(model_name, messages, temperature, max_tokens)
        elapsed = time.time() - start
        logger.info(f"[{model_name}] {len(prompt)} → {len(result)} chars | {elapsed:.1f}s")
        return result

    def classify(self, text: str, categories: list[str]) -> str:
        """Быстрая классификация текста по категориям."""
        cats = ", ".join(categories)
        prompt = (
            f"Классифицируй текст. Выбери ОДНУ категорию из: [{cats}].\n"
            f"Ответь только названием категории, без пояснений.\n\n"
            f"Текст: {text[:1000]}"
        )
        return self.complete(prompt, complexity=TaskComplexity.SIMPLE).strip()

    def summarize(self, text: str, max_sentences: int = 5) -> str:
        """Суммаризация текста."""
        prompt = (
            f"Сделай краткое резюме текста в {max_sentences} предложениях на русском языке.\n\n"
            f"{text[:4000]}"
        )
        return self.complete(prompt, complexity=TaskComplexity.MEDIUM)

    def extract_tags(self, text: str) -> list[str]:
        """Извлечение тематических тегов из текста."""
        prompt = (
            "Извлеки 5-10 ключевых тегов из текста о здоровье. "
            "Теги на русском языке, через запятую, без лишних слов.\n\n"
            f"{text[:2000]}"
        )
        result = self.complete(prompt, complexity=TaskComplexity.SIMPLE)
        return [tag.strip() for tag in result.split(",") if tag.strip()]

    def answer_with_context(self, question: str, context: str) -> str:
        """RAG-ответ: вопрос + извлечённый контекст из базы знаний."""
        system = (
            "Ты эксперт по здоровью и ЗОЖ. Отвечай на вопросы строго на основе "
            "предоставленного контекста. Если в контексте нет ответа — скажи об этом. "
            "Давай конкретные, практические советы."
        )
        prompt = (
            f"Контекст из базы знаний:\n{context}\n\n"
            f"Вопрос: {question}"
        )
        return self.complete(prompt, complexity=TaskComplexity.MEDIUM, system_prompt=system)


# Синглтон — одна инстанция на всё приложение
_router_instance: Optional[LLMRouter] = None


def get_router() -> LLMRouter:
    """Возвращает глобальный экземпляр LLMRouter."""
    global _router_instance
    if _router_instance is None:
        _router_instance = LLMRouter()
    return _router_instance
