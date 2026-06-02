# health_rag_v6/core/config.py
# Центральная конфигурация проекта: модели, пути, параметры
# Все модели подобраны под реальный ollama list пользователя

from pathlib import Path
from enum import Enum

# ─── Пути проекта ────────────────────────────────────────────────────────────

# V6_DIR = health_rag_v6/ (parent.parent от этого файла)
V6_DIR = Path(__file__).resolve().parent.parent
# Данные лежат в health_knowledge_system/data/ (рядом с v6-папкой).
# Переопределяется через RAG_DATA_DIR, либо через start_v6.sh.
import os as _os
DATA_DIR   = Path(_os.environ.get("RAG_DATA_DIR", str(V6_DIR.parent / "data")))
CHROMA_DIR = DATA_DIR / "chroma_db"
SQLITE_PATH = DATA_DIR / "metadata.db"
LOGS_DIR   = DATA_DIR / "logs"

# Создаём директории если не существуют
for d in [DATA_DIR, CHROMA_DIR, LOGS_DIR]:
    d.mkdir(parents=True, exist_ok=True)


# ─── Сложность задачи ────────────────────────────────────────────────────────

class TaskComplexity(str, Enum):
    SIMPLE   = "simple"    # теги, классификация, короткие ответы
    MEDIUM   = "medium"    # суммаризация, извлечение фактов
    COMPLEX  = "complex"   # глубокий анализ, синтез, RAG-ответ
    CLOUD    = "cloud"     # облако: когда локально не справляется


# ─── Маршрутизация моделей ───────────────────────────────────────────────────
# Подобрано под реальный ollama list:
# qwen3.5:4b (3.4GB)  — быстрый, разные контекстные окна
# qwen3.5:9b (6.6GB)  — средний баланс скорость/качество
# qwen3.6:35b (23GB)  — мощный локальный, для сложных задач
# bge-m3 (1.2GB)      — эмбеддинги, бесплатно, локально
# DeepSeek API        — облако, очень дёшево (~$0.14/1M токенов)

MODEL_ROUTING: dict[TaskComplexity, str] = {
    TaskComplexity.SIMPLE:  "ollama/qwen3.5:4b",
    TaskComplexity.MEDIUM:  "ollama/qwen3.5:9b",
    TaskComplexity.COMPLEX: "ollama/qwen3.5:9b",  # 35b только явно через --model
    TaskComplexity.CLOUD:   "deepseek/deepseek-chat",
}

# Модель для эмбеддингов (всегда локально)
EMBEDDING_MODEL = "bge-m3:latest"
EMBEDDING_BASE_URL = "http://localhost:11434"

# Выбор контекстного окна для qwen3.5:4b в зависимости от размера текста
QWEN_4B_CONTEXT_MODELS = {
    16_000:  "ollama/qwen3.5:4b-16k",
    32_000:  "ollama/qwen3.5:4b-32k",
    64_000:  "ollama/qwen3.5:4b-64k",
    128_000: "ollama/qwen3.5:4b-128k",
}


# ─── Параметры Ollama ─────────────────────────────────────────────────────────

OLLAMA_BASE_URL = "http://localhost:11434"

OLLAMA_DEFAULT_CTX = 8192   # контекстное окно по умолчанию

# Модель для генерации TOC документов (один раз при загрузке).
# Результаты теста: qwen3.5:4b — 5.6s/8 тем, оптимальное соотношение скорость/качество.
# Варианты: qwen3.5:4b | qwen3.5:9b | qwen3.5:35b | qwen3.6:35b
TOC_MODEL = "qwen3.5:4b"


# ─── Параметры DeepSeek API ───────────────────────────────────────────────────
# Ключ можно передать через .env или переменную окружения DEEPSEEK_API_KEY

import os
from dotenv import load_dotenv
load_dotenv(V6_DIR / ".env")

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = "https://api.deepseek.com"


# ─── ChromaDB ────────────────────────────────────────────────────────────────

CHROMA_COLLECTION_NAME = "health_knowledge"
CHROMA_DISTANCE_METRIC = "cosine"   # cosine лучше для семантического поиска


# ─── Параметры чанкинга ───────────────────────────────────────────────────────

CHUNK_SIZE_SMALL   = 512    # маленькие чанки — для точного поиска
CHUNK_SIZE_LARGE   = 2048   # большие чанки — для контекста ответа
CHUNK_OVERLAP      = 64     # перекрытие между чанками


# ─── Тематика базы знаний ─────────────────────────────────────────────────────

HEALTH_TOPICS = [
    "yoga",
    "nordic_walking",
    "table_tennis",
    "mitochondria",
    "sports_medicine",
    "nutrition",
    "recovery",
    "breathing",
]

HEALTH_TOPICS_RU = {
    "yoga":            "Йога",
    "nordic_walking":  "Северная (скандинавская) ходьба",
    "table_tennis":    "Настольный теннис",
    "mitochondria":    "Медицина митохондрий",
    "sports_medicine": "Спортивная медицина",
    "nutrition":       "Питание и здоровье",
    "recovery":        "Восстановление и реабилитация",
    "breathing":       "Дыхательные практики",
}


# ─── Планировщик обновлений базы знаний ───────────────────────────────────────

SCHEDULER_INTERVAL_HOURS = 24   # обновление раз в 24 часа
SCHEDULER_MAX_ARTICLES   = 50   # максимум новых статей за один запуск


# ─── Логирование ─────────────────────────────────────────────────────────────

LOG_LEVEL  = "INFO"
LOG_FORMAT = "{time:YYYY-MM-DD HH:mm:ss} | {level} | {name} | {message}"
