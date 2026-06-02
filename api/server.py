# health_knowledge_system/api/server.py
# FastAPI-сервер для управления RAG-пайплайном через веб-интерфейс.
# Запуск: cd health_knowledge_system && uvicorn api.server:app --port 8000 --reload
#
# Эндпоинты:
#   GET  /api/status               — статус системы (ChromaDB, Telegram, задачи)
#   GET  /api/topics               — список всех тем (встроенные + пользовательские)
#   POST /api/topics/plan          — DeepSeek генерирует план по описанию темы
#   POST /api/topics               — создать новую тему
#   DELETE /api/topics/{key}       — удалить пользовательскую тему
#   POST /api/collect              — запустить сбор документов
#   GET  /api/collect/stream       — SSE-поток прогресса сбора
#   POST /api/query                — запустить RAG-запрос (search_mode: vector|local|global|hypergraph|hybrid)
#   GET  /api/query/stream         — SSE-поток прогресса и результата
#   GET  /api/query/result         — получить последний результат запроса
#   POST /api/save                 — сохранить результат в файл
#   POST /api/telegram/start       — запустить Telegram-бота
#   POST /api/telegram/stop        — остановить Telegram-бота
#   GET  /api/telegram/status      — статус бота
#   GET  /api/graph/stats          — статистика графа знаний
#   POST /api/graph/build          — запустить построение графа из ChromaDB
#   GET  /api/graph/stream         — SSE-поток прогресса построения графа
#   POST /api/graph/schema/generate — AI генерирует типы сущностей для темы
#   GET  /api/graph/schema/list    — список сохранённых схем

import sys
import os
import json
import asyncio
import threading
import subprocess
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, AsyncGenerator
from loguru import logger

# ─── Пути ────────────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent.parent

from app_core.data_paths import custom_topics_path, rag_data_dir  # noqa: E402

DATA_DIR = rag_data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _custom_topics_path() -> Path:
    return custom_topics_path()

sys.path.insert(0, str(BASE_DIR))

# ─── Встроенные поисковые запросы по темам ───────────────────────────────────

BUILTIN_WIKI_QUERIES = {
    "yoga":            {"ru": "Йога здоровье",            "en": "yoga health benefits"},
    "nordic_walking":  {"ru": "Скандинавская ходьба",     "en": "nordic walking exercise"},
    "table_tennis":    {"ru": "Настольный теннис",        "en": "table tennis health"},
    "mitochondria":    {"ru": "Митохондрия",              "en": "Mitochondrion"},
    "sports_medicine": {"ru": "Спортивная медицина",      "en": "sports medicine"},
    "nutrition":       {"ru": "Питание здоровье",         "en": "nutrition health"},
    "recovery":        {"ru": "Восстановление спортсмена","en": "athletic recovery"},
    "breathing":       {"ru": "Дыхательные практики",     "en": "breathing exercises health"},
}

BUILTIN_PUBMED_QUERIES = {
    "yoga":            ["yoga health benefits", "yoga intervention clinical trial"],
    "nordic_walking":  ["nordic walking exercise health", "pole walking clinical"],
    "table_tennis":    ["table tennis physical activity", "ping pong exercise health"],
    "mitochondria":    ["mitochondria exercise health", "mitochondrial biogenesis"],
    "sports_medicine": ["sports medicine injury prevention", "exercise physiology"],
    "nutrition":       ["nutrition health intervention", "diet health outcomes"],
    "recovery":        ["athletic recovery sleep", "exercise recovery physiology"],
    "breathing":       ["breathing exercises health", "respiratory training benefits"],
}

# ─── Пользовательские темы (JSON) ────────────────────────────────────────────

def load_custom_topics() -> dict:
    path = _custom_topics_path()
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def save_custom_topics(data: dict):
    path = _custom_topics_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

def all_topics_dict() -> dict:
    """Возвращает объединённый словарь встроенных и пользовательских тем."""
    from core.config import HEALTH_TOPICS, HEALTH_TOPICS_RU
    result = {}
    for key in HEALTH_TOPICS:
        result[key] = {
            "name_ru": HEALTH_TOPICS_RU.get(key, key),
            "emoji":   "",
            "builtin": True,
            "wiki_queries":   BUILTIN_WIKI_QUERIES.get(key, {}),
            "pubmed_queries": BUILTIN_PUBMED_QUERIES.get(key, []),
        }
    for key, val in load_custom_topics().items():
        result[key] = {**val, "builtin": False}
    return result


from fastapi import FastAPI, BackgroundTasks, Request, UploadFile, File, Form
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ─── App ─────────────────────────────────────────────────────────────────────

app = FastAPI(title="Health RAG Control Panel", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)


import traceback as _traceback

# Глобальный журнал последних ошибок (читается через /api/debug/last_error)
_last_errors: list[dict] = []

def _record_error(where: str, exc: BaseException, tb: str = "") -> dict:
    """Записывает ошибку в глобальный журнал и логирует."""
    if not tb:
        tb = _traceback.format_exc()
    entry = {"where": where, "error": str(exc), "type": type(exc).__name__, "traceback": tb}
    _last_errors.append(entry)
    if len(_last_errors) > 20:
        _last_errors.pop(0)
    logger.error(f"[{where}] {type(exc).__name__}: {exc}\n{tb}")
    return entry


@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    entry = _record_error(f"exception_handler:{request.url.path}", exc)
    return JSONResponse(entry, status_code=500)


@app.middleware("http")
async def catch_starlette_errors(request, call_next):
    """Перехватывает ошибки уровня парсинга запроса (до route handler)."""
    try:
        return await call_next(request)
    except BaseException as exc:
        entry = _record_error(f"middleware:{request.url.path}", exc)
        return JSONResponse(entry, status_code=500)


@app.get("/api/debug/last_error")
async def debug_last_error():
    """Возвращает последние ошибки сервера (до 20 штук)."""
    return {"errors": _last_errors}


@app.get("/api/debug/version")
async def debug_version():
    """Сентинель — если видишь этот ответ, новый код загружен."""
    import datetime
    return {"code_version": "2026-05-03-v4", "loaded_at": datetime.datetime.now().isoformat()}

# ─── Event Bus (SSE pub-sub) ─────────────────────────────────────────────────

_main_loop: Optional[asyncio.AbstractEventLoop] = None


class EventBus:
    """Потокобезопасная шина событий для SSE-стриминга."""

    def __init__(self):
        self._queues: list[asyncio.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._queues.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue):
        with self._lock:
            try:
                self._queues.remove(q)
            except ValueError:
                pass

    def publish(self, event: dict):
        """Публикует событие из любого потока."""
        if _main_loop and not _main_loop.is_closed():
            with self._lock:
                for q in self._queues:
                    _main_loop.call_soon_threadsafe(q.put_nowait, event)


collect_bus = EventBus()
query_bus = EventBus()

# Буфер последних сообщений сбора (для восстановления лога после перезагрузки страницы)
_collect_log_buffer: list[dict] = []
_COLLECT_LOG_MAX = 300


async def sse_generator(bus: EventBus, timeout: float = 120.0) -> AsyncGenerator[str, None]:
    """Генератор SSE-событий из шины."""
    q = bus.subscribe()
    deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            try:
                event = await asyncio.wait_for(q.get(), timeout=3.0)
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event.get("done") or event.get("error"):
                    break
            except asyncio.TimeoutError:
                yield "data: {\"ping\": true}\n\n"
    finally:
        bus.unsubscribe(q)


# ─── Глобальное состояние ─────────────────────────────────────────────────────

state = {
    "collect": {"status": "idle", "last_summary": None},
    "query":   {"status": "idle", "result": None, "last_query": None, "sources": []},
}

# ─── История запросов (in-memory, последние 100) ──────────────────────────────
_query_history: list[dict] = []
_QUERY_HISTORY_MAX = 100

_telegram_process: Optional[subprocess.Popen] = None

# ─── Pydantic-модели ─────────────────────────────────────────────────────────


class TopicPlanRequest(BaseModel):
    query: str
    model: str = "deepseek/deepseek-v4-flash"


class AppendSourcesRequest(BaseModel):
    key:   str            # ключ существующей темы
    query: str            # уточнение: какие источники добавить
    model: str = "deepseek/deepseek-v4-flash"


class TopicCreateRequest(BaseModel):
    key:     str
    name_ru: str
    emoji:   str = ""
    sources: list = []  # [{"type": "wikipedia"|"pubmed"|"web", ...}]
    queries: list = []  # устаревший плоский формат — для обратной совместимости


class CollectRequest(BaseModel):
    sources:       list[str] = ["core", "pubmed", "wikipedia",
                                "semantic_scholar", "arxiv", "web"]
    topics:        list[str] = []
    wiki_titles:   list[str] = []
    pubmed_queries: list[str] = []
    max_per_query: int = 5
    lang:          str = "ru"
    toc_model:     Optional[str] = None   # None = TOC_MODEL из config.py (qwen3.5:4b)
    triple_model:  Optional[str] = None   # None = qwen3.5:9b
    main_query:    Optional[str] = None   # Дополнительный запрос из UI (если тема без источников)
    core_limit:    int = 100              # Лимит статей CORE на сессию (1 запрос = до 100 результатов)


_SEARCH_SOURCE_TYPES = (
    "core", "pubmed", "wikipedia", "arxiv", "openalex", "semantic_scholar",
    "europe_pmc", "biorxiv", "doaj", "econpapers", "nber", "habr",
    "github", "huggingface", "paperswithcode",
)


def _query_sources_for_selection(
    base_query: str,
    selected: list[str],
    *,
    max_per_query: int,
    lang: str = "ru",
    include_youtube_channels: bool = False,
) -> list[dict]:
    """Построить plan-пункты по текстовому запросу с учётом выбранных источников UI."""
    base = (base_query or "").strip()
    if not base:
        return []
    sel = set(selected or [])
    plan: list[dict] = []

    if "wikipedia" in sel:
        plan.append({"type": "wikipedia", "query": base, "lang": lang, "limit": max_per_query})
        if lang != "en":
            plan.append({"type": "wikipedia", "query": base, "lang": "en", "limit": max_per_query})
    if "pubmed" in sel:
        plan.extend([
            {"type": "pubmed", "query": base, "limit": max_per_query},
            {"type": "pubmed", "query": f"{base} treatment", "limit": max_per_query},
        ])
    for stype in _SEARCH_SOURCE_TYPES:
        if stype in ("wikipedia", "pubmed"):
            continue
        if stype in sel:
            plan.append({"type": stype, "query": base, "limit": max_per_query})
    if include_youtube_channels and "youtube" in sel:
        plan.extend([
            {"type": "youtube", "url": "https://www.youtube.com/@mayoclinic", "name": "Mayo Clinic", "max_videos": 5},
            {"type": "youtube", "url": "https://www.youtube.com/@harvardhealth", "name": "Harvard Health", "max_videos": 5},
        ])
    return plan


def _normalize_sources(t_info: dict, max_per_query: int = 5) -> list[dict]:
    """
    Приводит любой формат хранения источников темы к единому списку:
    [{"type": "wikipedia"|"pubmed"|"web", ...}]
    """
    raw = t_info.get("sources", [])

    # Новый формат: sources — список с полем type
    if isinstance(raw, list) and raw and isinstance(raw[0], dict) and "type" in raw[0]:
        return raw

    plan = []

    # Старый плоский формат: sources = [{"lang": ..., "query": ...}] без type (запросы)
    if isinstance(raw, list) and raw:
        for item in raw:
            if "url" in item:
                plan.append({"type": "web", **item})
            elif "query" in item:
                lang = item.get("lang", "en")
                if lang in ("ru", "en"):
                    plan.append({"type": "wikipedia", **item})
                    if lang == "en":
                        plan.append({"type": "pubmed", "query": item["query"], "limit": item.get("limit", max_per_query)})
        return plan

    # Ещё старее: sources — dict с ключами wikipedia/pubmed
    if isinstance(raw, dict):
        for item in raw.get("wikipedia", []):
            plan.append({"type": "wikipedia", **item})
        for item in raw.get("pubmed", []):
            plan.append({"type": "pubmed", "query": item.get("query", ""), "limit": item.get("max_results", max_per_query)})

    # Совсем старый: wiki_queries + pubmed_queries
    if not plan:
        for lang, q in (t_info.get("wiki_queries") or {}).items():
            if q:
                plan.append({"type": "wikipedia", "lang": lang, "query": q, "limit": max_per_query})
        for q in (t_info.get("pubmed_queries") or []):
            plan.append({"type": "pubmed", "query": q, "limit": max_per_query})

    return plan


class TranscribeIngestRequest(BaseModel):
    folder:       str          # путь к папке с .txt/.json файлами транскрипций
    topic:        str = ""     # тема для привязки
    lang:         str = "en"   # язык транскрипций
    toc_model:    Optional[str] = None
    triple_model: Optional[str] = None


class YoutubeCollectRequest(BaseModel):
    topics:       list[str] = []  # пустой = все темы с YouTube источниками
    max_videos:   int = 5
    toc_model:    Optional[str] = None
    triple_model: Optional[str] = None


class QueryRequest(BaseModel):
    query:       str
    model:       str = "qwen3.5:9b"
    topic:       Optional[str] = None
    hippo:       bool = False          # обратная совместимость
    search_mode: str = "hybrid"        # vector | local | global | hypergraph | hybrid
    save:        bool = True
    fmt:         str = "detailed"      # brief | detailed | presentation
    n_results:   int = 16
    max_tokens:  int = 8192


class GraphBuildRequest(BaseModel):
    topic:           Optional[str] = None  # None = все темы
    mode:            str = "resume"        # resume | rebuild
    communities:     bool = True
    hypergraph:      bool = True
    extractor_model: Optional[str] = None  # None = авто (LLMRouter), иначе имя модели Ollama/DeepSeek


class SchemaGenerateRequest(BaseModel):
    topic:        str
    n_samples:    int = 8
    schema_model: Optional[str] = None   # None = TaskComplexity.CLOUD (DeepSeek)


class SaveRequest(BaseModel):
    content:  str
    filename: Optional[str] = None


# ─── Startup ─────────────────────────────────────────────────────────────────

@app.on_event("startup")
async def startup():
    global _main_loop
    _main_loop = asyncio.get_running_loop()


# ─── /api/status ─────────────────────────────────────────────────────────────

@app.get("/api/status")
async def get_status():
    """Возвращает текущее состояние системы."""
    try:
        from knowledge_base.vector_store import get_vector_store
        store = get_vector_store()
        db_count = store.count()

        all_meta = store.collection.get(include=["metadatas"])["metadatas"]
        topics_stats:  dict[str, int] = {}   # topic → chunk count
        topics_docs:   dict[str, set] = {}   # topic → set of unique doc_ids
        topics_images: dict[str, int] = {}   # topic → image chunk count
        no_topic = 0
        for m in all_meta:
            t = m.get("topic", "").strip() if m else ""
            if not t:
                no_topic += 1
                t = "(без темы)"
            topics_stats[t] = topics_stats.get(t, 0) + 1
            doc_id = m.get("doc_id", "") if m else ""
            if doc_id:
                topics_docs.setdefault(t, set()).add(doc_id)
            if m and m.get("source") == "pdf_image":
                topics_images[t] = topics_images.get(t, 0) + 1

        # Преобразуем set → count
        topics_doc_counts = {t: len(s) for t, s in topics_docs.items()}

        # Читаем display-имена из custom_topics.json
        try:
            import json as _json
            _topics_file = _custom_topics_path()
            with open(_topics_file, encoding="utf-8") as _f:
                _custom = _json.load(_f)
            topics_names = {k: v.get("name_ru", k) for k, v in _custom.items()}
        except Exception:
            topics_names = {}

    except Exception as e:
        logger.warning(f"get_status error: {e}")
        db_count = -1
        topics_stats = {}
        topics_doc_counts = {}
        topics_images = {}
        topics_names = {}

    tg_status = "running" if (_telegram_process and _telegram_process.poll() is None) else "stopped"

    return {
        "db_chunks":     db_count,
        "topics":        topics_stats,
        "topics_docs":   topics_doc_counts,
        "topics_images": topics_images,
        "topics_names":  topics_names,
        "collect":       state["collect"]["status"],
        "query":         state["query"]["status"],
        "telegram":      tg_status,
        "timestamp":     datetime.now().isoformat(),
    }


# ─── Перетегирование чанков ──────────────────────────────────────────────────

@app.post("/api/retag")
async def retag_chunks(request: Request):
    """
    Обновляет поле topic у всех чанков одного doc_id.
    Body: {"doc_id": "...", "topic": "..."}
    """
    try:
        from knowledge_base.vector_store import get_vector_store
        body = await request.json()
        doc_id = str(body.get("doc_id", "")).strip()
        new_topic = str(body.get("topic", "")).strip()

        if not doc_id:
            return JSONResponse({"error": "doc_id обязателен"}, status_code=400)

        store = get_vector_store()
        result = store.collection.get(where={"doc_id": doc_id}, include=["metadatas", "documents", "embeddings"])
        ids = result["ids"]
        if not ids:
            return JSONResponse({"error": f"Чанки с doc_id={doc_id!r} не найдены"}, status_code=404)

        # Обновляем topic в метаданных
        new_metas = []
        for m in result["metadatas"]:
            m2 = dict(m)
            m2["topic"] = new_topic
            new_metas.append(m2)

        store.collection.upsert(
            ids=ids,
            embeddings=result["embeddings"],
            documents=result["documents"],
            metadatas=new_metas,
        )
        logger.info(f"Перетегировано {len(ids)} чанков doc_id={doc_id!r} → topic={new_topic!r}")
        return {"ok": True, "doc_id": doc_id, "topic": new_topic, "chunks_updated": len(ids)}
    except Exception as e:
        logger.error(f"retag error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


# ─── Переименование темы ──────────────────────────────────────────────────────

@app.patch("/api/topics/{key}/name")
async def rename_topic(key: str, request: Request):
    """Обновляет name_ru темы в custom_topics.json."""
    try:
        body = await request.json()
        new_name = str(body.get("name_ru", "")).strip()
        if not new_name:
            return JSONResponse({"error": "name_ru не может быть пустым"}, status_code=400)

        custom = load_custom_topics()
        # Если темы нет в JSON — создаём запись (для тем из PDF и др. внешних источников)
        if key not in custom:
            custom[key] = {"name_ru": new_name, "emoji": "", "sources": []}
        else:
            custom[key]["name_ru"] = new_name
        save_custom_topics(custom)

        logger.info(f"Тема '{key}' переименована → '{new_name}'")
        return {"ok": True, "key": key, "name_ru": new_name}
    except Exception as e:
        logger.error(f"rename_topic error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


# ─── Промпт для генерации плана сбора ────────────────────────────────────────

TOPIC_PLAN_SYSTEM = """Ты — эксперт по научному поиску и интернет-ресурсам.
Отвечай ТОЛЬКО валидным JSON без комментариев и пояснений."""

# ─── Мастер-каталог источников ───────────────────────────────────────────────
def _load_source_catalog() -> dict:
    cat_file = Path(__file__).resolve().parent.parent / "data" / "source_catalog.json"
    try:
        return json.loads(cat_file.read_text(encoding="utf-8"))
    except Exception:
        return {"sources": []}

def _catalog_prompt_block() -> str:
    """
    Строит текстовый блок со списком доступных источников для LLM-промптов.
    Фигурные скобки в схемах экранируются ({{...}}) чтобы не ломать .format().
    """
    cat = _load_source_catalog()
    lines = []
    for s in cat["sources"]:
        if not s.get("implemented"):
            continue
        # Экранируем { } чтобы .format() не воспринял их как плейсхолдеры
        schema = json.dumps(s["schema"], ensure_ascii=False)\
                    .replace("{", "{{")\
                    .replace("}", "}}")
        note    = s.get("note", "")
        topics  = s.get("topics", "universal")
        lines.append(f'  {s["type"]:22s} {schema}')
        lines.append(f'  {"":22s}  # {note} | темы: {topics}')
    return "\n".join(lines)

_SOURCE_CATALOG_BLOCK = _catalog_prompt_block()

# Правила выбора источников (единые для обоих промптов)
_SOURCE_RULES = """\
Правила выбора источников — трёхуровневая стратегия:

БИОМЕДИЦИНСКИЕ ТЕМЫ (здоровье, медицина, биология, нейронауки):
  УРОВЕНЬ 1 — ОСНОВНОЙ (всегда включать):
  - core: ГЛАВНЫЙ источник полных текстов. 449 млн статей, 57 млн с full text.
           Используй 2-4 конкретных запроса на английском, "limit": 100 (один запрос = 100 полных текстов).
           Например: "mitochondrial dysfunction aging", "CoQ10 supplementation health"
  - pubmed: для авторитетных клинических статей; "limit": 5-10 на запрос
  - wikipedia: базовый контекст и определения; запросы на ru И en по всем ключевым подтемам

  УРОВЕНЬ 2 — ДОПОЛНИТЕЛЬНЫЕ (включать при необходимости):
  - semantic_scholar: для AI-in-medicine, bioinformatics; "limit": 5-10
  - arxiv: только для вычислительной биологии / bioinformatics; "limit": 5-10
  - web: только проверенные URL (.gov, .org, NIH, WHO, Cochrane, PubChem, MedlinePlus)

  НЕ ВКЛЮЧАЙ для биомедицины:
  - openalex: дублирует CORE, только абстракты — избыточно
  - europe_pmc: используется внутри PubMed-коллектора автоматически
  - biorxiv: большинство препринтов уже в CORE, локальная фильтрация неэффективна
  - doaj: нестабильный, покрывается CORE
  - econpapers, nber, habr, github, huggingface_*: нерелевантны

IT / AI / ML ТЕМЫ:
  - arxiv, semantic_scholar: основные научные источники; "limit": 10
  - github: репозитории и README; "limit": 5-10
  - huggingface_blog, huggingface_papers, huggingface_models: AI-специфика
  - habr: русскоязычный IT-контент
  - wikipedia: базовый контекст (ru + en)
  - core: если тема пересекается с биоинформатикой или нейронауками; "limit": 20-50
  - web: только авторитетные сайты (arxiv.org, paperswithcode.com, официальные docs)

ЭКОНОМИЧЕСКИЕ / ФИНАНСОВЫЕ ТЕМЫ:
  - econpapers, nber: основные; "limit": 5-10
  - wikipedia: контекст (ru + en)
  - web: IMF, World Bank, OECD, Eurostat, Rosstat — только реальные URL

ДЛЯ ВСЕХ ТЕМ:
  - web: НЕ придумывай URL — только известные авторитетные сайты
  - youtube: только реальные авторитетные каналы (лекции, конференции, научпоп)
  - "limit" для core — 100; для всех остальных — 5-10 на запрос"""

APPEND_SOURCES_PROMPT = (
    "Тема: «{topic_name}»\n"
    "Уточнение: «{query}»\n\n"
    "Добавь 20–30 новых источников, которых ещё нет в теме.\n"
    "Сфокусируйся на уточнении если оно задано, иначе заполни пробелы в теме.\n\n"
    "ДОСТУПНЫЕ ТИПЫ ИСТОЧНИКОВ (используй ТОЛЬКО эти):\n"
    + _SOURCE_CATALOG_BLOCK + "\n\n"
    + _SOURCE_RULES + "\n\n"
    + '{{"sources": [...]}}'  # экранировано для .format()
)

TOPIC_PLAN_PROMPT = (
    "Тема: «{query}»\n\n"
    "Составь максимально полный план сбора — 60–100 источников.\n\n"
    "ДОСТУПНЫЕ ТИПЫ ИСТОЧНИКОВ (используй ТОЛЬКО эти — не придумывай новые типы):\n"
    + _SOURCE_CATALOG_BLOCK + "\n\n"
    + _SOURCE_RULES + "\n\n"
    + "Формат ответа — ТОЛЬКО валидный JSON:\n"
    + '{{"key":"snake_case_latin","name_ru":"Название на русском","emoji":"эмодзи","sources":[...]}}'
)


# ─── /api/topics ─────────────────────────────────────────────────────────────

@app.get("/api/topics")
async def get_topics():
    """Возвращает все темы: встроенные + пользовательские."""
    return all_topics_dict()


def _repair_json(raw_json: str) -> str:
    """Исправляет типичные ошибки JSON от LLM: trailing commas, обрезанный конец."""
    s = re.sub(r',\s*([}\]])', r'\1', raw_json)
    opens    = s.count('{') - s.count('}')
    opens_sq = s.count('[') - s.count(']')
    s = s.rstrip().rstrip(',')
    s += ']' * opens_sq + '}' * opens
    return s


@app.post("/api/topics/plan")
async def plan_topic(req: TopicPlanRequest):
    """LLM анализирует запрос и возвращает план сбора данных."""
    try:
        from core.llm_router import get_router
        router = get_router()
        raw = router.complete_with_model(
            model_name=req.model,
            prompt=TOPIC_PLAN_PROMPT.format(query=req.query),
            system_prompt=TOPIC_PLAN_SYSTEM,
            temperature=0.2,
            max_tokens=3000,
        )
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if not match:
            return JSONResponse({"error": "LLM не вернул JSON", "raw": raw[:500]}, status_code=500)
        json_str = match.group()
        try:
            plan = json.loads(json_str)
        except json.JSONDecodeError:
            json_str = _repair_json(json_str)
            try:
                plan = json.loads(json_str)
            except json.JSONDecodeError as e:
                return JSONResponse(
                    {"error": f"Не удалось распарсить JSON: {e}", "raw": raw[:500]},
                    status_code=500,
                )
        return {"status": "ok", "plan": plan}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/api/topics")
async def create_topic(req: TopicCreateRequest):
    """Создаёт новую пользовательскую тему."""
    key = re.sub(r'[^\w]', '_', req.key.strip().lower())
    if not key:
        return JSONResponse({"error": "Пустой ключ темы"}, status_code=400)

    custom = load_custom_topics()
    if key in custom:
        return JSONResponse({"error": f"Тема '{key}' уже существует"}, status_code=409)

    try:
        from core.config import HEALTH_TOPICS
        if key in HEALTH_TOPICS:
            return JSONResponse({"error": f"Тема '{key}' уже есть во встроенных"}, status_code=409)
    except Exception:
        pass

    custom[key] = {
        "name_ru": req.name_ru,
        "emoji":   req.emoji,
        "sources": req.sources or req.queries,  # новый или старый формат
    }
    save_custom_topics(custom)
    return {"status": "created", "key": key, "topic": custom[key]}



@app.post("/api/topics/append-sources")
async def append_sources(req: AppendSourcesRequest):
    """Генерирует доп. источники и дописывает их к существующей теме."""
    key = re.sub(r'[^\w]', '_', req.key.strip().lower())
    custom = load_custom_topics()
    if key not in custom:
        return JSONResponse({"error": f"Тема '{key}' не найдена"}, status_code=404)

    topic_name = custom[key].get("name_ru", key)

    try:
        from core.llm_router import get_router
        router = get_router()
        raw = router.complete_with_model(
            model_name=req.model,
            prompt=APPEND_SOURCES_PROMPT.format(
                topic_name=topic_name,
                query=req.query or topic_name,
            ),
            system_prompt=TOPIC_PLAN_SYSTEM,
            temperature=0.2,
            max_tokens=6000,
        )

        # Ищем JSON — принимаем как {"sources":[...]} так и {"key":...,"sources":[...]}
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if not match:
            logger.error(f"append_sources: LLM не вернул JSON. raw={raw[:400]}")
            return JSONResponse(
                {"error": f"LLM не вернул JSON. Ответ: {raw[:300]}"},
                status_code=500,
            )
        json_str = match.group()
        try:
            plan = json.loads(json_str)
        except json.JSONDecodeError:
            try:
                plan = json.loads(_repair_json(json_str))
            except json.JSONDecodeError as e:
                return JSONResponse(
                    {"error": f"JSON сломан: {e}. Ответ: {raw[:300]}"},
                    status_code=500,
                )

        new_sources = plan.get("sources", [])
        if not new_sources:
            return JSONResponse(
                {"error": f"LLM не вернул источники. Ответ: {raw[:300]}"},
                status_code=500,
            )

        # Дедупликация по (type, query/url/repos)
        existing = custom[key].get("sources", [])
        existing_keys = set()
        for s in existing:
            t = s.get("type", "")
            k = s.get("query", "") or s.get("url", "") or str(s.get("repos", ""))
            existing_keys.add((t, k))

        added = []
        for s in new_sources:
            t = s.get("type", "")
            if t == "youtube":
                continue  # YouTube — только через отдельную вкладку
            k = s.get("query", "") or s.get("url", "") or str(s.get("repos", ""))
            if (t, k) not in existing_keys:
                added.append(s)
                existing_keys.add((t, k))

        custom[key]["sources"] = existing + added
        save_custom_topics(custom)
        return {"status": "ok", "added": len(added), "total": len(custom[key]["sources"]), "new_sources": added}

    except Exception as e:
        logger.error(f"append_sources error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.delete("/api/topics/{key}")
async def delete_topic(key: str):
    """Удаляет пользовательскую тему (встроенные удалить нельзя)."""
    custom = load_custom_topics()
    if key not in custom:
        return JSONResponse({"error": f"Тема '{key}' не найдена среди пользовательских"}, status_code=404)
    del custom[key]
    save_custom_topics(custom)
    return {"status": "deleted", "key": key}


# ─── /api/collect ─────────────────────────────────────────────────────────────

_collect_stop_flag = False   # флаг прерывания сбора

@app.post("/api/collect")
async def start_collect(req: CollectRequest, background_tasks: BackgroundTasks):
    global _collect_stop_flag
    if state["collect"]["status"] == "running":
        return JSONResponse({"error": "Сбор уже запущен"}, status_code=409)
    _collect_stop_flag = False
    state["collect"]["status"] = "running"
    background_tasks.add_task(_run_collect, req)
    return {"status": "started"}


@app.post("/api/collect/stop")
async def stop_collect():
    global _collect_stop_flag
    if state["collect"]["status"] != "running":
        return {"status": "not_running"}
    _collect_stop_flag = True
    return {"status": "stopping"}


@app.get("/api/collect/log")
async def collect_log():
    """Возвращает буфер последних сообщений сбора (для восстановления лога)."""
    return {"messages": _collect_log_buffer}


@app.get("/api/collect/failures")
async def get_failures(limit: int = 500):
    """Возвращает список неудачных попыток сбора."""
    from collectors.failure_logger import read_failures
    return {"failures": read_failures(limit=limit)}


@app.delete("/api/collect/failures")
async def clear_failures_endpoint():
    """Очищает журнал неудач."""
    from collectors.failure_logger import clear_failures
    count = clear_failures()
    return {"cleared": count}


@app.get("/api/collect/stream")
async def collect_stream():
    return StreamingResponse(
        sse_generator(collect_bus, timeout=600),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def run_collect_job(
    req: CollectRequest,
    *,
    emit: Callable[..., None],
    should_stop: Callable[[], bool] | None = None,
) -> int:
    """Полный in-process сбор по всем источникам (общий движок для :8003 и v6)."""
    _stop = should_stop or (lambda: False)

    def bail() -> bool:
        """True если пользователь запросил остановку."""
        if _stop():
            emit("⛔ Сбор остановлен пользователем.", done=True)
            return True
        return False

    try:
        from collectors.wikipedia_collector import WikipediaCollector
        from collectors.pubmed_collector import PubMedCollector
        from collectors.web_collector import WebCollector
        from agents.ingestion_agent import IngestionAgent

        topics_map = all_topics_dict()
        agent  = IngestionAgent(
            extract_triples=False,  # временно: быстрее сбор без LLM-триплетов
            toc_model=req.toc_model or None,
            triple_model=req.triple_model or None,
        )
        wiki   = WikipediaCollector(delay=0.5)
        pubmed = PubMedCollector(delay=0.4)
        web    = WebCollector(delay=1.0)
        total_added = 0

        topics_to_run = req.topics if req.topics else list(topics_map.keys())

        for topic in topics_to_run:
            if bail():
                return total_added

            t_info   = topics_map.get(topic, {})
            topic_ru = t_info.get("name_ru", topic)
            emit(f"\n📌 Тема: {topic_ru}")

            # Нормализуем план источников в единый список с полем "type"
            sources_plan = _normalize_sources(t_info, req.max_per_query)

            # Дополнительный запрос из UI
            mq = (req.main_query or "").strip()

            # Fallback: если у темы нет плана — используем main_query или название темы
            if not sources_plan:
                base_query = mq or topic_ru
                if base_query:
                    emit(f"  ⚠ Нет плана источников — использую запрос: «{base_query}»")
                    emit(f"  💡 Совет: сгенерируйте план через «Темы → Добавить источники» для лучших результатов")
                    sources_plan = _query_sources_for_selection(
                        base_query,
                        req.sources,
                        max_per_query=req.max_per_query,
                        lang=req.lang,
                        include_youtube_channels=True,
                    )
                    if not sources_plan:
                        emit(
                            f"  ⚠ Выбранные источники {req.sources} не поддерживают текстовый запрос "
                            f"(нужны core/pubmed/wikipedia/arxiv/… или web-URL в плане темы)"
                        )
            elif mq:
                # Тема уже имеет план — добавляем main_query как дополнительные запросы
                emit(f"  ➕ Дополнительный запрос: «{mq}»")
                sources_plan = sources_plan + _query_sources_for_selection(
                    mq,
                    req.sources,
                    max_per_query=req.max_per_query,
                    lang=req.lang,
                    include_youtube_channels=False,
                )

            wiki_items    = [s for s in sources_plan if s["type"] == "wikipedia"]
            pubmed_items  = [s for s in sources_plan if s["type"] == "pubmed"]
            web_items     = [s for s in sources_plan if s["type"] == "web"]
            youtube_items = [s for s in sources_plan if s["type"] == "youtube"]

            arxiv_cnt  = len([s for s in sources_plan if s["type"] == "arxiv"])
            oalex_cnt  = len([s for s in sources_plan if s["type"] == "openalex"])
            ss_cnt     = len([s for s in sources_plan if s["type"] == "semantic_scholar"])
            epmc_cnt   = len([s for s in sources_plan if s["type"] == "europe_pmc"])
            brxiv_cnt  = len([s for s in sources_plan if s["type"] == "biorxiv"])
            core_cnt   = len([s for s in sources_plan if s["type"] == "core"])
            econ_cnt   = len([s for s in sources_plan if s["type"] == "econpapers"])
            nber_cnt   = len([s for s in sources_plan if s["type"] == "nber"])
            doaj_cnt   = len([s for s in sources_plan if s["type"] == "doaj"])
            habr_cnt   = len([s for s in sources_plan if s["type"] == "habr"])
            gh_cnt     = len([s for s in sources_plan if s["type"] == "github"])
            hf_cnt     = len([s for s in sources_plan if s["type"] == "huggingface"])
            emit(f"  📋 Источников: Wiki={len(wiki_items)}, PubMed={len(pubmed_items)}, Web={len(web_items)}, YT={len(youtube_items)}, arXiv={arxiv_cnt}, OA={oalex_cnt}, SS={ss_cnt}, EPMC={epmc_cnt}, bioRxiv={brxiv_cnt}, CORE={core_cnt}, Econ={econ_cnt}, NBER={nber_cnt}, DOAJ={doaj_cnt}, Habr={habr_cnt}, GH={gh_cnt}, HF={hf_cnt}")

            # ── Wikipedia ──────────────────────────────────────────────────
            if "wikipedia" in req.sources and wiki_items:
                wiki_articles = []
                for item in wiki_items:
                    if bail():
                        return total_added
                    lang  = item.get("lang", "ru")
                    query = item.get("query", "").strip()
                    limit = item.get("limit", 5)
                    if not query:
                        continue
                    emit(f"  📖 Wiki [{lang}] «{query}» (до {limit})")
                    arts = wiki.search_and_collect(query, lang=lang, limit=limit)
                    for a in arts:
                        a.topic = topic
                    wiki_articles.extend(arts)
                    emit(f"    → {len(arts)} найдено")

                emit(f"  📥 Загружаю {len(wiki_articles)} статей Wikipedia...")
                for i, art in enumerate(wiki_articles, 1):
                    if bail():
                        return total_added
                    result = agent.ingest_wikipedia(art)
                    status = "✅" if not result.skipped else "⏩"
                    emit(f"    {status} [{i}/{len(wiki_articles)}] {art.title[:50]}")
                    total_added += result.chunks_added

            # ── PubMed ─────────────────────────────────────────────────────
            if "pubmed" in req.sources and pubmed_items:
                pm_articles_topic = []
                seen_pmids: set = set()
                for item in pubmed_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  🔬 PubMed «{query}» (до {max_results})")
                    pmids = pubmed.search_pmids(query, max_results)
                    new_pmids = [pid for pid in pmids if pid not in seen_pmids]
                    seen_pmids.update(new_pmids)
                    for pmid in new_pmids:
                        if bail():
                            return total_added
                        art = pubmed.fetch_article(pmid)
                        if art:
                            art.topic = topic
                            pm_articles_topic.append(art)
                    emit(f"    → {len(new_pmids)} статей")

                emit(f"  📥 Загружаю {len(pm_articles_topic)} статей PubMed...")
                for i, art in enumerate(pm_articles_topic, 1):
                    if bail():
                        return total_added
                    result = agent.ingest_pubmed(art)
                    status = "✅" if not result.skipped else "⏩"
                    emit(f"    {status} [{i}/{len(pm_articles_topic)}] {art.title[:50]}")
                    total_added += result.chunks_added

            # ── YouTube ────────────────────────────────────────────────────
            if "youtube" in req.sources and youtube_items:
                from collectors.youtube_collector import YoutubeCollector
                yt = YoutubeCollector(whisper_model="base", lang="en",
                                      output_dir=str(DATA_DIR / "yt_cache"))
                emit(f"  📺 YouTube: {len(youtube_items)} источников...")
                for i, item in enumerate(youtube_items, 1):
                    if bail():
                        return total_added
                    url        = item.get("url", "").strip()
                    name       = item.get("name", url[:50])
                    max_videos = item.get("max_videos", 5)
                    if not url:
                        continue
                    emit(f"  📺 [{i}/{len(youtube_items)}] {name} (до {max_videos} видео)")
                    transcriptions = yt.collect(url, topic=topic, name=name, max_videos=max_videos)
                    for tr in transcriptions:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=tr.text,
                            title=tr.title,
                            source="youtube",
                            topic=topic,
                            url=tr.url,
                            extra={"lang": tr.lang, "video_id": tr.video_id},
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {tr.title[:55]}")
                        total_added += result.chunks_added

            # ── Web ────────────────────────────────────────────────────────
            if "web" in req.sources and web_items:
                emit(f"  🌐 Скрапинг {len(web_items)} веб-страниц...")
                for i, item in enumerate(web_items, 1):
                    if bail():
                        return total_added
                    url  = item.get("url", "").strip()
                    name = item.get("name", url[:50])
                    if not url:
                        continue
                    emit(f"  🌐 [{i}/{len(web_items)}] {name}")
                    art = web.fetch(url, topic=topic, name=name)
                    if bail():
                        return total_added
                    if art:
                        result = agent.ingest_raw(
                            text=art.text,
                            title=art.title,
                            source="web",
                            topic=topic,
                            url=url,
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {art.title[:50]} ({len(art.text)} симв.)")
                        total_added += result.chunks_added
                    else:
                        emit(f"    ⚠ {web.last_error or 'Не удалось получить контент'}")

            # ── arXiv ──────────────────────────────────────────────────────
            arxiv_items = [s for s in sources_plan if s["type"] == "arxiv"]
            if "arxiv" in req.sources and arxiv_items:
                from collectors.arxiv_collector import ArxivCollector
                arxiv_col = ArxivCollector(delay=0.4)
                for item in arxiv_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  📄 arXiv «{query}» (до {max_results})")
                    papers = arxiv_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="arxiv", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── OpenAlex ───────────────────────────────────────────────────
            openalex_items = [s for s in sources_plan if s["type"] == "openalex"]
            if "openalex" in req.sources and openalex_items:
                from collectors.openalex_collector import OpenAlexCollector
                openalex_col = OpenAlexCollector(delay=0.5)
                for item in openalex_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  🔓 OpenAlex «{query}» (до {max_results})")
                    papers = openalex_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="openalex", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── Semantic Scholar ───────────────────────────────────────────
            semscholar_items = [s for s in sources_plan if s["type"] == "semantic_scholar"]
            if "semantic_scholar" in req.sources and semscholar_items:
                from collectors.semantic_scholar_collector import SemanticScholarCollector
                ss_col = SemanticScholarCollector(delay=0.5)
                for item in semscholar_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  🧠 SemanticScholar «{query}» (до {max_results})")
                    papers = ss_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="semantic_scholar", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── Europe PMC ─────────────────────────────────────────────────
            europepmc_items = [s for s in sources_plan if s["type"] == "europe_pmc"]
            if "europe_pmc" in req.sources and europepmc_items:
                from collectors.europe_pmc_collector import EuropePMCCollector
                epmc_col = EuropePMCCollector(delay=0.4)
                for item in europepmc_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  🇪🇺 EuropePMC «{query}» (до {max_results})")
                    papers = epmc_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="europe_pmc", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── bioRxiv ────────────────────────────────────────────────────
            biorxiv_items = [s for s in sources_plan if s["type"] == "biorxiv"]
            if "biorxiv" in req.sources and biorxiv_items:
                from collectors.biorxiv_collector import BiorxivCollector
                biorxiv_col = BiorxivCollector(delay=0.3)
                for item in biorxiv_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  🧬 bioRxiv «{query}» (до {max_results})")
                    papers = biorxiv_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="biorxiv", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── CORE ───────────────────────────────────────────────────────
            core_items = [s for s in sources_plan if s["type"] == "core"]
            if "core" in req.sources and core_items:
                from collectors.core_collector import CoreCollector
                core_col = CoreCollector(delay=0.5)
                core_fetched = 0
                core_limit   = req.core_limit
                emit(f"  📄 CORE: лимит сессии {core_limit} статей")
                for item in core_items:
                    if bail():
                        return total_added
                    if core_fetched >= core_limit:
                        emit(f"  ⚠️  CORE: достигнут лимит {core_limit} статей — пропускаем оставшиеся запросы")
                        break
                    query       = item.get("query", "").strip()
                    max_results = min(item.get("limit", req.max_per_query), core_limit - core_fetched)
                    if not query:
                        continue
                    emit(f"  📄 CORE «{query}» (до {max_results})")
                    papers = core_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="core", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added
                        if not result.skipped:
                            core_fetched += 1

            # ── EconPapers ─────────────────────────────────────────────────
            econpapers_items = [s for s in sources_plan if s["type"] == "econpapers"]
            if "econpapers" in req.sources and econpapers_items:
                from collectors.econpapers_collector import EconPapersCollector
                econ_col = EconPapersCollector(delay=0.5)
                for item in econpapers_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  📊 EconPapers «{query}» (до {max_results})")
                    papers = econ_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="econpapers", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── NBER ───────────────────────────────────────────────────────
            nber_items = [s for s in sources_plan if s["type"] == "nber"]
            if "nber" in req.sources and nber_items:
                from collectors.nber_collector import NberCollector
                nber_col = NberCollector(delay=0.5)
                for item in nber_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  📉 NBER «{query}» (до {max_results})")
                    papers = nber_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="nber", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── DOAJ ───────────────────────────────────────────────────────
            doaj_items = [s for s in sources_plan if s["type"] == "doaj"]
            if "doaj" in req.sources and doaj_items:
                from collectors.doaj_collector import DoajCollector
                doaj_col = DoajCollector(delay=0.3)
                for item in doaj_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  📰 DOAJ «{query}» (до {max_results})")
                    papers = doaj_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="doaj", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

            # ── Habr ───────────────────────────────────────────────────────
            habr_items = [s for s in sources_plan if s["type"] == "habr"]
            if "habr" in req.sources and habr_items:
                from collectors.habr_collector import HabrCollector
                habr_col = HabrCollector(delay=0.5)
                for item in habr_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  🟠 Habr «{query}» (до {max_results})")
                    articles = habr_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(articles)} найдено")
                    for a in articles:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=a["text"], title=a["title"],
                            source="habr", topic=topic, url=a["url"],
                            extra=a.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {a['title'][:55]}")
                        total_added += result.chunks_added

            # ── GitHub ─────────────────────────────────────────────────────
            github_items = [s for s in sources_plan if s["type"] == "github"]
            if "github" in req.sources and github_items:
                from collectors.github_collector import GitHubCollector
                gh_col = GitHubCollector(delay=1.0)
                for item in github_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    repos_list  = item.get("repos", [])   # явный список owner/repo
                    max_results = item.get("limit", req.max_per_query)
                    language    = item.get("language", "Python")
                    if repos_list:
                        emit(f"  🐙 GitHub repos: {', '.join(repos_list[:3])}{'...' if len(repos_list)>3 else ''}")
                        docs = gh_col.collect_repos(repos_list, topic=topic)
                    elif query:
                        emit(f"  🐙 GitHub «{query}» (до {max_results})")
                        docs = gh_col.search(query, max_results=max_results, topic=topic, language=language)
                    else:
                        continue
                    emit(f"    → {len(docs)} репозиториев")
                    for d in docs:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=d["text"], title=d["title"],
                            source="github", topic=topic, url=d["url"],
                            extra=d.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {d['title'][:55]}")
                        total_added += result.chunks_added

            # ── HuggingFace ────────────────────────────────────────────────
            hf_items = [s for s in sources_plan if s["type"] == "huggingface"]
            if "huggingface" in req.sources and hf_items:
                from collectors.huggingface_collector import HuggingFaceCollector
                hf_col = HuggingFaceCollector(delay=0.8)
                for item in hf_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    kind        = item.get("kind", "blog")   # blog | papers | models
                    if kind == "blog":
                        emit(f"  🤗 HuggingFace Blog «{query}» (до {max_results})")
                        docs = hf_col.collect_blog(query=query, max_results=max_results, topic=topic)
                    elif kind == "papers":
                        emit(f"  🤗 HuggingFace Papers «{query}» (до {max_results})")
                        docs = hf_col.collect_papers(query=query, max_results=max_results, topic=topic)
                    elif kind == "models":
                        task = item.get("task", "")
                        emit(f"  🤗 HuggingFace Models «{query}» task={task} (до {max_results})")
                        docs = hf_col.collect_model_cards(query=query, max_results=max_results,
                                                          topic=topic, task=task)
                    else:
                        continue
                    emit(f"    → {len(docs)} найдено")
                    for d in docs:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=d["text"], title=d["title"],
                            source="huggingface", topic=topic, url=d["url"],
                            extra=d.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {d['title'][:55]}")
                        total_added += result.chunks_added

            # ── Papers With Code ───────────────────────────────────────────
            pwc_items = [s for s in sources_plan if s["type"] == "paperswithcode"]
            if "paperswithcode" in req.sources and pwc_items:
                from collectors.paperswithcode_collector import PapersWithCodeCollector
                pwc_col = PapersWithCodeCollector(delay=0.5)
                for item in pwc_items:
                    if bail():
                        return total_added
                    query       = item.get("query", "").strip()
                    max_results = item.get("limit", req.max_per_query)
                    if not query:
                        continue
                    emit(f"  📑 PapersWithCode «{query}» (до {max_results})")
                    papers = pwc_col.search(query, max_results=max_results, topic=topic)
                    emit(f"    → {len(papers)} найдено")
                    for p in papers:
                        if bail():
                            return total_added
                        result = agent.ingest_raw(
                            text=p["text"], title=p["title"],
                            source="paperswithcode", topic=topic, url=p["url"],
                            extra=p.get("extra", {}),
                        )
                        status = "✅" if not result.skipped else "⏩"
                        emit(f"    {status} {p['title'][:55]}")
                        total_added += result.chunks_added

        # Дополнительные статьи Wikipedia (из формы)
        if req.wiki_titles and "wikipedia" in req.sources:
            emit(f"\n📖 Дополнительные статьи Wikipedia: {len(req.wiki_titles)}")
            for title in req.wiki_titles:
                if bail():
                    return total_added
                art = wiki.fetch_article(title, lang=req.lang)
                if art:
                    result = agent.ingest_wikipedia(art)
                    status = "✅" if not result.skipped else "⏩"
                    emit(f"  {status} {title}")
                    total_added += result.chunks_added

        # Дополнительные запросы PubMed (из формы)
        if req.pubmed_queries and "pubmed" in req.sources:
            emit(f"\n🔬 Дополнительные запросы PubMed: {len(req.pubmed_queries)}")
            seen: set = set()
            extra_arts = []
            for q in req.pubmed_queries:
                if bail():
                    return total_added
                pmids = pubmed.search_pmids(q, req.max_per_query)
                for pmid in pmids:
                    if pmid not in seen:
                        seen.add(pmid)
                        art = pubmed.fetch_article(pmid)
                        if art:
                            extra_arts.append(art)
            for i, art in enumerate(extra_arts, 1):
                if bail():
                    return total_added
                result = agent.ingest_pubmed(art)
                status = "✅" if not result.skipped else "⏩"
                emit(f"  {status} [{i}/{len(extra_arts)}] {art.title[:50]}")
                total_added += result.chunks_added

        emit(f"\n✅ Сбор завершён. Добавлено чанков: {total_added}", done=True)
        return total_added

    except Exception as e:
        emit(f"❌ Ошибка: {e}", error=True)
        raise


def _run_collect(req: CollectRequest):
    """Выполняется в фоновом потоке legacy api/server (:8003)."""
    global _collect_log_buffer
    _collect_log_buffer = []

    def emit(msg: str, level: str = "info", done: bool = False, error: bool = False):
        event = {"msg": msg, "level": level, "done": done, "error": error,
                 "ts": datetime.now().strftime("%H:%M:%S")}
        _collect_log_buffer.append(event)
        if len(_collect_log_buffer) > _COLLECT_LOG_MAX:
            _collect_log_buffer.pop(0)
        collect_bus.publish(event)

    try:
        total = run_collect_job(req, emit=emit, should_stop=lambda: _collect_stop_flag)
        state["collect"]["status"] = "idle"
        state["collect"]["last_summary"] = f"Добавлено чанков: {total}"
    except Exception:
        state["collect"]["status"] = "idle"


# ─── /api/transcribe ──────────────────────────────────────────────────────────

transcribe_bus = EventBus()

state["transcribe"] = {"status": "idle", "last_summary": None}


@app.post("/api/transcribe")
async def start_transcribe(req: TranscribeIngestRequest, background_tasks: BackgroundTasks):
    """Загружает транскрипции из папки youtube_analysis/output в базу знаний."""
    if state["transcribe"]["status"] == "running":
        return JSONResponse({"error": "Загрузка уже идёт"}, status_code=409)
    if not Path(req.folder).exists():
        return JSONResponse({"error": f"Папка не найдена: {req.folder}"}, status_code=400)
    state["transcribe"]["status"] = "running"
    background_tasks.add_task(_run_transcribe, req)
    return {"status": "started"}


@app.get("/api/transcribe/stream")
async def transcribe_stream():
    return StreamingResponse(
        sse_generator(transcribe_bus, timeout=300),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _run_transcribe(req: TranscribeIngestRequest):
    """Фоновый поток загрузки транскрипций."""
    def emit(msg: str, done: bool = False, error: bool = False):
        transcribe_bus.publish({"msg": msg, "done": done, "error": error,
                                "ts": datetime.now().strftime("%H:%M:%S")})
    try:
        from collectors.transcription_collector import TranscriptionCollector
        from agents.ingestion_agent import IngestionAgent

        collector = TranscriptionCollector(lang=req.lang)
        agent = IngestionAgent(
            toc_model=req.toc_model or None,
            triple_model=req.triple_model or None,
        )

        emit(f"📂 Папка: {req.folder}")
        transcriptions = collector.collect_folder(req.folder, topic=req.topic, lang=req.lang)
        emit(f"📺 Найдено файлов: {len(transcriptions)}")

        total_added = 0
        for i, tr in enumerate(transcriptions, 1):
            result = agent.ingest_raw(
                text=tr.text,
                title=tr.title,
                source="youtube",
                topic=req.topic or "youtube",
                url=tr.url,
                extra={"lang": tr.lang},
            )
            status = "✅" if not result.skipped else "⏩"
            emit(f"  {status} [{i}/{len(transcriptions)}] {tr.title[:60]}")
            total_added += result.chunks_added

        state["transcribe"]["status"] = "idle"
        state["transcribe"]["last_summary"] = f"Добавлено чанков: {total_added}"
        emit(f"\n✅ Готово. Загружено {len(transcriptions)} транскрипций, {total_added} чанков.", done=True)

    except Exception as e:
        state["transcribe"]["status"] = "idle"
        emit(f"❌ Ошибка: {e}", error=True)


# ─── /api/youtube/collect ────────────────────────────────────────────────────

youtube_collect_bus = EventBus()

state["youtube_collect"] = {"status": "idle", "last_summary": None}


@app.post("/api/youtube/collect")
async def start_youtube_collect(req: YoutubeCollectRequest, background_tasks: BackgroundTasks):
    """Запускает сбор YouTube-видео отдельно от основного сбора."""
    if state["youtube_collect"]["status"] == "running":
        return JSONResponse({"error": "Сбор YouTube уже идёт"}, status_code=409)
    state["youtube_collect"]["status"] = "running"
    background_tasks.add_task(_run_youtube_collect, req)
    return {"status": "started"}


@app.post("/api/youtube/stop")
async def stop_youtube_collect():
    if state["youtube_collect"]["status"] == "running":
        state["youtube_collect"]["status"] = "stopping"
        return {"status": "stopping"}
    return {"status": "idle"}


@app.get("/api/youtube/stream")
async def youtube_collect_stream():
    return StreamingResponse(
        sse_generator(youtube_collect_bus, timeout=7200),  # 2 часа — YouTube долго
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _run_youtube_collect(req: YoutubeCollectRequest):
    """Фоновый поток сбора YouTube-видео по темам."""
    def emit(msg: str, done: bool = False, error: bool = False):
        youtube_collect_bus.publish({"msg": msg, "done": done, "error": error,
                                     "ts": datetime.now().strftime("%H:%M:%S")})
    try:
        from collectors.youtube_collector import YoutubeCollector
        from agents.ingestion_agent import IngestionAgent

        agent  = IngestionAgent(
            toc_model=req.toc_model or None,
            triple_model=req.triple_model or None,
        )
        all_t  = all_topics_dict()

        topics_to_run = req.topics if req.topics else list(all_t.keys())

        total_added = 0
        for topic in topics_to_run:
            if state["youtube_collect"]["status"] == "stopping":
                emit("⛔ Остановлено пользователем", done=True)
                state["youtube_collect"]["status"] = "idle"
                return

            t_info       = all_t.get(topic, {})
            sources_plan = _normalize_sources(t_info, max_per_query=5)
            youtube_items = [s for s in sources_plan if s.get("type") == "youtube"]
            if not youtube_items:
                continue

            topic_ru = t_info.get("name_ru", topic)
            emit(f"\n📺 [{topic_ru}] — {len(youtube_items)} источников")

            yt = YoutubeCollector(
                whisper_model="base",
                lang="en",
                output_dir=str(DATA_DIR / "yt_cache"),
                max_videos=req.max_videos,
            )

            for i, item in enumerate(youtube_items, 1):
                if state["youtube_collect"]["status"] == "stopping":
                    emit("⛔ Остановлено пользователем", done=True)
                    state["youtube_collect"]["status"] = "idle"
                    return

                url        = item.get("url", "").strip()
                name       = item.get("name", url[:50])
                max_videos = item.get("max_videos", req.max_videos)
                if not url:
                    continue

                emit(f"  📺 [{i}/{len(youtube_items)}] {name} (до {max_videos} видео)")
                transcriptions = yt.collect(url, topic=topic, name=name, max_videos=max_videos)
                for tr in transcriptions:
                    result = agent.ingest_raw(
                        text=tr.text,
                        title=tr.title,
                        source="youtube",
                        topic=topic,
                        url=tr.url,
                        extra={"lang": tr.lang, "video_id": tr.video_id},
                    )
                    status = "✅" if not result.skipped else "⏩"
                    emit(f"    {status} {tr.title[:55]}")
                    total_added += result.chunks_added

        state["youtube_collect"]["status"] = "idle"
        state["youtube_collect"]["last_summary"] = f"Добавлено чанков: {total_added}"
        emit(f"\n✅ Готово. Добавлено {total_added} чанков.", done=True)

    except Exception as e:
        state["youtube_collect"]["status"] = "idle"
        emit(f"❌ Ошибка: {e}", error=True)


# ─── /api/query ───────────────────────────────────────────────────────────────

@app.post("/api/query")
async def start_query(req: QueryRequest, background_tasks: BackgroundTasks):
    if state["query"]["status"] == "running":
        return JSONResponse({"error": "Запрос уже выполняется"}, status_code=409)
    state["query"]["status"] = "running"
    state["query"]["last_query"] = req.query
    state["query"]["result"] = None
    background_tasks.add_task(_run_query, req)
    return {"status": "started"}


@app.get("/api/query/stream")
async def query_stream():
    return StreamingResponse(
        sse_generator(query_bus, timeout=300),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/query/result")
async def query_result():
    return {
        "status":  state["query"]["status"],
        "result":  state["query"]["result"],
        "query":   state["query"]["last_query"],
        "sources": state["query"]["sources"],
    }


def _run_query(req: QueryRequest):
    """Выполняется в фоновом потоке."""
    def emit(msg: str, level: str = "info", done: bool = False, error: bool = False, result: str = None):
        query_bus.publish({
            "msg": msg, "level": level, "done": done,
            "error": error, "result": result,
            "ts": datetime.now().strftime("%H:%M:%S"),
        })

    # ── Запись в историю запросов ─────────────────────────────────────────────
    _hist: dict = {
        "ts":             datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "query":          req.query,
        "model":          req.model,
        "search_mode":    req.search_mode,
        "topic":          req.topic or "все темы",
        "status":         "running",
        "duration_s":     None,
        "chunks_used":    None,
        "entities_found": [],
        "communities":    [],
        "graph_nodes":    None,
        "llm_stages":     [
            {"stage": "RAG генерация",   "model": req.model},
        ],
    }
    _query_history.append(_hist)
    if len(_query_history) > _QUERY_HISTORY_MAX:
        _query_history.pop(0)

    try:
        import query_rag

        # Определяем режим поиска: hippo=True → backward compat → local
        search_mode = req.search_mode
        if req.hippo and search_mode == "hybrid":
            search_mode = "local"
        _hist["search_mode"] = search_mode

        mode_labels = {
            "vector":     "Vector only",
            "local":      "GraphRAG Local",
            "global":     "GraphRAG Global",
            "hypergraph": "HyperGraph",
            "hybrid":     "Hybrid (Graph+Hyper)",
        }
        emit(f"🔍 Запрос: «{req.query}»")
        emit(f"⚙️  Модель: {req.model} | Режим: {mode_labels.get(search_mode, search_mode)}")

        t_start = time.time()

        # ── GraphRAG retrieval (если режим не vector) ──────────────────────
        graph_context = ""
        if search_mode != "vector":
            try:
                from collectors.graph_retriever import GraphRetriever
                retriever = GraphRetriever(
                    chroma_path=str(DATA_DIR / "chroma"),
                    n_vector=req.n_results // 2,
                    n_graph=req.n_results // 2,
                )
                retriever.load()
                emit(f"🕸 GraphRetriever: {retriever.store.graph.number_of_nodes()} узлов в графе")

                if search_mode == "local":
                    gr_result = retriever.local_search(req.query, topic=req.topic)
                elif search_mode == "global":
                    gr_result = retriever.global_search(req.query)
                elif search_mode == "hypergraph":
                    gr_result = retriever.hypergraph_search(req.query, topic=req.topic)
                else:  # hybrid
                    gr_result = retriever.hybrid_search(req.query, topic=req.topic)

                graph_context = gr_result.formatted
                if gr_result.entities:
                    emit(f"🕸 Найдено сущностей: {len(gr_result.entities)} | чанков: {len(gr_result.chunks)}")
                    _hist["entities_found"] = gr_result.entities[:8]
                    _hist["chunks_used"]    = len(gr_result.chunk_ids)
                    _hist["graph_nodes"]    = retriever.store.graph.number_of_nodes()
                    _hist["llm_stages"].insert(0, {
                        "stage": f"GraphRetriever ({search_mode})",
                        "model": "—",
                        "entities": len(gr_result.entities),
                        "chunks":   len(gr_result.chunk_ids),
                    })
                if gr_result.communities:
                    emit(f"🌐 Сообществ задействовано: {len(gr_result.communities)}")
                    _hist["communities"] = gr_result.communities
            except Exception as ge:
                emit(f"⚠ GraphRetriever недоступен ({ge}), fallback → vector")
                graph_context = ""
                search_mode = "vector"

        result_text, saved_path, sources = query_rag.run(
            query=req.query,
            model=req.model,
            topic=req.topic,
            hippo=(search_mode == "local"),   # HippoRAG совместимость
            save=req.save,
            fmt=req.fmt,
            n_results=req.n_results,
            max_tokens=req.max_tokens,
            extra_context=graph_context,       # передаём граф-контекст в query_rag
        )
        elapsed = time.time() - t_start
        _hist["status"]     = "completed"
        _hist["duration_s"] = round(elapsed, 1)
        _hist["sources_count"] = len(sources)

        saved_name = Path(saved_path).name if saved_path else None
        state["query"]["status"]  = "idle"
        state["query"]["result"]  = result_text
        state["query"]["sources"] = sources
        query_bus.publish({
            "msg": f"✅ Готово за {elapsed:.1f}с" + (f" | 💾 {saved_name}" if saved_name else ""),
            "level": "info", "done": True, "error": False,
            "result": result_text, "saved_path": saved_path, "saved_name": saved_name,
            "sources": sources,
            "ts": datetime.now().strftime("%H:%M:%S"),
        })

    except Exception as e:
        _hist["status"] = "error"
        state["query"]["status"] = "idle"
        emit(f"❌ Ошибка: {e}", error=True)


# ─── /api/query/article ───────────────────────────────────────────────────────

@app.get("/api/query/article")
async def get_article_text(title: str, fmt: str = "text"):
    """Возвращает полный текст статьи из ChromaDB по её названию.

    Args:
        title: название статьи (точное или частичное)
        fmt:   'text' — plain text | 'chunks' — список чанков с метаданными
    """
    from knowledge_base.vector_store import get_vector_store
    store = get_vector_store()

    try:
        all_data = store.collection.get(include=["documents", "metadatas"])
        docs  = all_data["documents"]
        metas = all_data["metadatas"]
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

    title_lower = title.lower()
    matched_chunks = []
    for doc, meta in zip(docs, metas):
        stored_title = meta.get("title", "")
        if title_lower in stored_title.lower():
            matched_chunks.append({"text": doc, "metadata": meta})

    if not matched_chunks:
        return JSONResponse({"error": f"Статья не найдена: '{title}'"}, status_code=404)

    # Группируем по точному title (может быть несколько статей с похожим названием)
    groups: dict[str, list] = {}
    for ch in matched_chunks:
        t = ch["metadata"].get("title", "?")
        groups.setdefault(t, []).append(ch)

    if fmt == "chunks":
        return {
            "total_chunks": len(matched_chunks),
            "articles": [
                {
                    "title":    title,
                    "source":   chunks[0]["metadata"].get("source", ""),
                    "url":      chunks[0]["metadata"].get("url", ""),
                    "year":     chunks[0]["metadata"].get("year", ""),
                    "journal":  chunks[0]["metadata"].get("journal", ""),
                    "pmid":     chunks[0]["metadata"].get("pmid", ""),
                    "n_chunks": len(chunks),
                    "chunks":   [{"text": c["text"], "chunk_type": c["metadata"].get("chunk_type", "")} for c in chunks],
                }
                for title, chunks in groups.items()
            ],
        }

    # fmt == "text": восстанавливаем полный текст из small-чанков (сортируем по chunk_index)
    result = []
    for art_title, chunks in groups.items():
        small = [c for c in chunks if c["metadata"].get("chunk_type", "small") == "small"]
        if not small:
            small = chunks  # fallback — берём всё
        small.sort(key=lambda c: int(c["metadata"].get("chunk_index", 0)))
        full_text = "\n\n".join(c["text"] for c in small)
        meta0 = small[0]["metadata"]
        result.append({
            "title":   art_title,
            "source":  meta0.get("source", ""),
            "url":     meta0.get("url", ""),
            "year":    meta0.get("year", ""),
            "journal": meta0.get("journal", ""),
            "pmid":    meta0.get("pmid", ""),
            "text":    full_text,
            "n_chunks": len(small),
        })

    return {"articles": result, "total": len(result)}


# ─── /api/models ──────────────────────────────────────────────────────────────

@app.get("/api/models")
async def get_models():
    """Возвращает список локальных Ollama-моделей + облачные."""
    local = []
    try:
        import ollama
        from core.config import OLLAMA_BASE_URL
        client = ollama.Client(host=OLLAMA_BASE_URL)
        resp = client.list()
        local = [m.model for m in resp.models]
    except Exception as e:
        logger.warning(f"Ollama недоступен: {e}")
    cloud = ["deepseek/deepseek-v4-flash", "deepseek/deepseek-v4-pro"]
    return {"local": local, "cloud": cloud}


# ─── /api/ingest/pdf ─────────────────────────────────────────────────────────
# Принимает PDF как raw binary body (Content-Type: application/pdf).
# Метаданные — в query-параметрах: title, topic, source, url, ocr

@app.post("/api/ingest/pdf")
async def ingest_pdf(
    request:        Request,
    title:          str = "",
    topic:          str = "",
    source:         str = "pdf",
    url:            str = "",
    ocr:            str = "true",
    filename:       str = "upload.pdf",
    extract_triples: str = "false",   # по умолчанию выкл — иначе часы на большой книге
):
    """Загружает PDF как raw binary body. Метаданные передаются query-параметрами."""
    step = "init"
    tmp_path = None
    try:
        # ── Шаг 1: импорты ───────────────────────────────────────────────────
        step = "imports"
        import tempfile
        from collectors.pdf_collector import PdfCollector
        from agents.ingestion_agent import IngestionAgent

        # ── Шаг 2: параметры ─────────────────────────────────────────────────
        step = "params"
        if not filename.lower().endswith(".pdf"):
            filename = filename + ".pdf"
        ocr_bool = ocr.lower() in ("true", "1", "yes", "on")
        logger.info(f"[pdf/params] file={filename} topic={topic!r} ocr={ocr_bool}")

        # ── Шаг 3: чтение тела запроса ───────────────────────────────────────
        step = "read_body"
        contents = await request.body()
        if not contents:
            return JSONResponse({"error": "Тело запроса пустое — PDF не получен",
                                 "step": step}, status_code=400)
        logger.info(f"[pdf/read_body] {len(contents)/1024/1024:.2f} МБ получено")

        # ── Шаг 4: запись во временный файл ──────────────────────────────────
        step = "write_tmp"
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            tmp.write(contents)
            tmp_path = Path(tmp.name)
        logger.info(f"[pdf/write_tmp] {tmp_path}")

        # ── Шаг 5: извлечение текста (pdfplumber + OCR) ───────────────────────
        step = "pdf_collect"
        collector = PdfCollector(ocr=ocr_bool)
        doc = collector.collect(path=tmp_path, title=title or None,
                                topic=topic, source=source, url=url)
        logger.info(f"[pdf/collect] pages={doc.n_pages} tables={doc.n_tables} "
                    f"ocr={doc.n_ocr_pages} text_len={len(doc.text)}")

        if not doc.text or len(doc.text.strip()) < 200:
            return JSONResponse(
                {"error": "Не удалось извлечь текст из PDF (< 200 символов). "
                          "Попробуйте включить OCR.", "step": step},
                status_code=422,
            )

        # ── Шаг 6: индексирование в ChromaDB ─────────────────────────────────
        step = "ingest"
        triples = extract_triples.lower() in ("true", "1", "yes", "on")
        agent = IngestionAgent(extract_triples=triples)
        result = agent.ingest_raw(
            text=doc.text, title=doc.title, source=doc.source,
            topic=doc.topic or "pdf", url=doc.url,
            extra={
                "author":      doc.author,
                "filename":    filename,
                "n_pages":     str(doc.n_pages),
                "n_tables":    str(doc.n_tables),
                "n_ocr_pages": str(doc.n_ocr_pages),
            },
        )
        logger.info(f"[pdf/ingest] doc_id={result.doc_id} chunks={result.chunks_added} "
                    f"skipped={result.skipped}")

        # ── Шаг 7: ответ ─────────────────────────────────────────────────────
        step = "response"
        return {
            "status":       "ok" if not result.skipped else "skipped",
            "doc_id":       result.doc_id,
            "title":        doc.title,
            "chunks_added": result.chunks_added,
            "n_pages":      doc.n_pages,
            "n_tables":     doc.n_tables,
            "n_ocr_pages":  doc.n_ocr_pages,
            "text_len":     len(doc.text),
            "skipped":      result.skipped,
        }

    except BaseException as e:
        entry = _record_error(f"ingest_pdf/step={step}", e)
        entry["step"] = step
        return JSONResponse(entry, status_code=500)

    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


# ─── /api/ingest/pdf/images ──────────────────────────────────────────────────

@app.post("/api/ingest/pdf/images")
async def ingest_pdf_images(request: Request):
    """
    Извлекает изображения из PDF и добавляет описания в ChromaDB.
    Принимает PDF как raw binary body. Query-параметры:
        doc_id  — doc_id уже загруженного документа
        topic   — slug темы
        mode    — "auto" | "blip" | "text" (default: auto)
        min_size — минимальный размер картинки в px (default: 100)
    """
    step = "init"
    tmp_path = None
    try:
        step = "imports"
        import tempfile
        from collectors.pdf_image_collector import PdfImageCollector
        from knowledge_base.vector_store import get_vector_store

        step = "params"
        doc_id       = request.query_params.get("doc_id", "")
        topic        = request.query_params.get("topic", "")
        mode         = request.query_params.get("mode", "auto")
        min_size     = int(request.query_params.get("min_size", "100"))
        filename     = request.query_params.get("filename", "upload.pdf")
        ollama_model = request.query_params.get("ollama_model", "qwen3.5:4b")
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"
        logger.info(
            f"[img/params] doc_id={doc_id!r} topic={topic!r} "
            f"mode={mode} model={ollama_model}"
        )

        step = "read_body"
        contents = await request.body()
        if not contents:
            return JSONResponse({"error": "Тело запроса пустое"}, status_code=400)

        step = "write_tmp"
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            tmp.write(contents)
            tmp_path = Path(tmp.name)

        step = "collect_images"
        collector = PdfImageCollector(
            mode=mode,
            min_size=min_size,
            ollama_model=ollama_model,
        )
        chunks = collector.collect(path=tmp_path, doc_id=doc_id or filename, topic=topic)

        if not chunks:
            return {"status": "ok", "images_found": 0, "chunks_added": 0,
                    "mode": collector._actual_mode,
                    "message": "Изображений подходящего размера не найдено"}

        step = "ingest_images"
        store = get_vector_store()
        texts, metas = [], []
        for ch in chunks:
            texts.append(
                f"[Изображение со стр.{ch.page}] {ch.caption}"
            )
            metas.append({
                "source":    "pdf_image",
                "topic":     topic,
                "doc_id":    ch.doc_id,
                "page":      str(ch.page),
                "img_index": str(ch.img_index),
                "img_mode":  ch.mode,
                "width":     str(ch.width),
                "height":    str(ch.height),
                "title":     f"{filename} (image p.{ch.page})",
                "url":       "",
            })

        added_ids = store.add_batch(texts=texts, metadatas=metas,
                                    doc_id=doc_id or filename)
        logger.info(f"[img/ingest] {len(added_ids)} чанков добавлено")

        return {
            "status":       "ok",
            "mode":         collector._actual_mode,
            "images_found": len(chunks),
            "chunks_added": len(added_ids),
            "doc_id":       doc_id or filename,
        }

    except BaseException as e:
        entry = _record_error(f"ingest_pdf_images/step={step}", e)
        entry["step"] = step
        return JSONResponse(entry, status_code=500)

    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


# ─── /api/dedup ───────────────────────────────────────────────────────────────

@app.post("/api/dedup")
def dedup_documents():
    """Дедупликация документов в ChromaDB.

    Логика:
    1. Группируем все чанки по doc_id → получаем список документов
    2. Ищем дубли по ключу (source, title_normalized):
       - Одинаковый заголовок + источник → один и тот же документ
    3. Из группы дублей оставляем doc_id с наибольшим числом чанков,
       остальные удаляем вместе со всеми их чанками.

    Returns:
        {removed_docs, removed_chunks, duplicates: [{title, kept_doc_id, removed_doc_ids}]}
    """
    try:
        from knowledge_base.vector_store import get_vector_store
        store = get_vector_store()

        all_data = store.collection.get(include=["metadatas"])
        ids       = all_data["ids"]
        metadatas = all_data["metadatas"]

        # Группируем chunk_id → meta по doc_id
        doc_chunks: dict[str, list[dict]] = {}   # doc_id → [meta, ...]
        for chunk_id, meta in zip(ids, metadatas):
            doc_id = meta.get("doc_id", chunk_id)
            doc_chunks.setdefault(doc_id, []).append(meta)

        # Ключ дубля: (source, нормализованный title)
        def _key(metas: list[dict]) -> str:
            m = metas[0]
            src   = m.get("source", "").lower().strip()
            title = m.get("title", "").lower().strip()
            # Убираем лишние пробелы, спецсимволы для нечёткого сравнения
            import re
            title = re.sub(r'\s+', ' ', title)
            title = re.sub(r'[^\w\s]', '', title)
            return f"{src}|{title}"

        # Группируем doc_id по ключу
        key_to_docs: dict[str, list[str]] = {}
        for doc_id, metas in doc_chunks.items():
            k = _key(metas)
            key_to_docs.setdefault(k, []).append(doc_id)

        # Находим группы с дублями
        removed_docs   = 0
        removed_chunks = 0
        duplicates     = []

        for k, doc_ids in key_to_docs.items():
            if len(doc_ids) < 2:
                continue

            # Оставляем doc_id с наибольшим числом чанков
            doc_ids_sorted = sorted(doc_ids, key=lambda d: len(doc_chunks[d]), reverse=True)
            keep    = doc_ids_sorted[0]
            to_drop = doc_ids_sorted[1:]

            sample_meta = doc_chunks[keep][0]
            title  = sample_meta.get("title", k)
            source = sample_meta.get("source", "")

            dropped_ids = []
            for drop_id in to_drop:
                n = store.delete_by_doc_id(drop_id)
                removed_chunks += n
                removed_docs   += 1
                dropped_ids.append(drop_id)

            duplicates.append({
                "title":           title[:80],
                "source":          source,
                "kept_doc_id":     keep,
                "kept_chunks":     len(doc_chunks[keep]),
                "removed_doc_ids": dropped_ids,
            })
            logger.info(
                f"Dedup: '{title[:50]}' — оставлен {keep[:8]}, "
                f"удалено {len(dropped_ids)} дублей ({removed_chunks} чанков)"
            )

        return {
            "status":         "ok",
            "removed_docs":   removed_docs,
            "removed_chunks": removed_chunks,
            "duplicates":     duplicates,
        }

    except Exception as e:
        logger.error(f"dedup error: {e}")
        return {"error": str(e)}


# ─── /api/monitor/* ───────────────────────────────────────────────────────────

@app.get("/api/monitor/query-history")
async def monitor_query_history(limit: int = 50):
    """История последних запросов с деталями LLM."""
    return {"history": list(reversed(_query_history))[:limit]}


@app.get("/api/monitor/entities")
async def monitor_entities(
    type:   str = "",
    search: str = "",
    limit:  int = 300,
):
    """Список сущностей из графа знаний с фильтрацией."""
    try:
        from collectors.graph_store import GraphStore
        store = GraphStore()
        store.load()
        if store.graph.number_of_nodes() == 0:
            return {"entities": [], "total": 0, "types": []}

        entities = []
        type_counts: dict[str, int] = {}

        for node, data in store.graph.nodes(data=True):
            etype = data.get("type", "OTHER")
            label = data.get("label", node)
            type_counts[etype] = type_counts.get(etype, 0) + 1

            if type and etype != type.upper():
                continue
            if search and search.lower() not in label.lower():
                continue

            entities.append({
                "name":        label,
                "type":        etype,
                "description": (data.get("description") or "")[:120],
                "chunk_count": len(data.get("chunk_ids", [])),
                "topics":      data.get("topics", []),
                "community":   store.get_community_of(node) if hasattr(store, "get_community_of") else -1,
                "degree":      store.graph.degree(node),
            })

        entities.sort(key=lambda x: x["degree"], reverse=True)
        return {
            "entities": entities[:limit],
            "total":    len(entities),
            "types":    sorted(type_counts.items(), key=lambda x: -x[1]),
        }
    except Exception as e:
        logger.error(f"/api/monitor/entities: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/monitor/graph-data")
async def monitor_graph_data(max_nodes: int = 80):
    """Данные графа для D3.js визуализации (top N узлов по степени)."""
    try:
        from collectors.graph_store import GraphStore
        store = GraphStore()
        store.load()
        g = store.graph
        if g.number_of_nodes() == 0:
            return {"nodes": [], "edges": [], "stats": {}}

        # Top N по степени (in + out)
        degrees   = dict(g.degree())
        top_nodes = sorted(degrees, key=degrees.get, reverse=True)[:max_nodes]
        top_set   = set(top_nodes)

        nodes = []
        for node in top_nodes:
            data = g.nodes[node]
            nodes.append({
                "id":          node,
                "label":       data.get("label", node),
                "type":        data.get("type", "OTHER"),
                "community":   store.get_community_of(node) or 0,
                "degree":      degrees[node],
                "chunk_count": len(data.get("chunk_ids", [])),
                "topics":      data.get("topics", []),
                "description": (data.get("description") or "")[:100],
            })

        edges = []
        seen  = set()
        for src, tgt, data in g.edges(data=True):
            if src in top_set and tgt in top_set:
                key = (src, tgt)
                if key not in seen:
                    seen.add(key)
                    edges.append({
                        "source":   src,
                        "target":   tgt,
                        "relation": data.get("relation", ""),
                        "weight":   round(data.get("weight", 0.5), 2),
                    })

        return {
            "nodes": nodes,
            "edges": edges,
            "stats": {
                "total_nodes": g.number_of_nodes(),
                "total_edges": g.number_of_edges(),
                "shown_nodes": len(nodes),
                "shown_edges": len(edges),
            },
        }
    except Exception as e:
        logger.error(f"/api/monitor/graph-data: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


# ─── Dashboard HTML ──────────────────────────────────────────────────────────

@app.get("/")
@app.get("/dashboard_v2.html")
async def serve_dashboard():
    """Отдаёт dashboard_v2.html чтобы он открывался через http://localhost:8000."""
    from fastapi.responses import FileResponse
    html_path = BASE_DIR / "dashboard_v2.html"
    if not html_path.exists():
        return JSONResponse({"error": "dashboard_v2.html не найден"}, status_code=404)
    return FileResponse(str(html_path), media_type="text/html")


# ─── /api/download ───────────────────────────────────────────────────────────

@app.get("/api/download")
async def download_file(path: str):
    """Отдаёт файл браузеру для скачивания."""
    from fastapi.responses import FileResponse
    file_path = Path(path)
    if not file_path.exists():
        return JSONResponse({"error": "Файл не найден"}, status_code=404)
    return FileResponse(
        path=str(file_path),
        filename=file_path.name,
        media_type="application/octet-stream",
    )


# ─── /api/save ────────────────────────────────────────────────────────────────

@app.post("/api/save")
async def save_result(req: SaveRequest):
    try:
        filename = req.filename or f"rag_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        path = DATA_DIR / filename
        path.write_text(req.content, encoding="utf-8")
        return {"status": "saved", "path": str(path)}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# ─── /api/graph ───────────────────────────────────────────────────────────────

graph_bus = EventBus()
state["graph"] = {"status": "idle"}
_graph_stop_flag = False

# Ленивый синглтон GraphRetriever (загружается один раз, переиспользуется)
_graph_retriever_instance = None


def _get_graph_retriever():
    """Возвращает загруженный GraphRetriever (синглтон)."""
    global _graph_retriever_instance
    if _graph_retriever_instance is None:
        from collectors.graph_retriever import GraphRetriever
        _graph_retriever_instance = GraphRetriever(
            chroma_path=str(DATA_DIR / "chroma"),
        )
        _graph_retriever_instance.load()
    return _graph_retriever_instance


def _invalidate_graph_retriever():
    """Сбрасываем синглтон после пересборки графа."""
    global _graph_retriever_instance
    _graph_retriever_instance = None


@app.get("/api/graph/stats")
async def graph_stats():
    """Возвращает статистику графа знаний."""
    try:
        from collectors.graph_store import GraphStore
        from collectors.hypergraph_builder import HyperGraphBuilder

        store = GraphStore()
        store.load()
        s = store.stats()

        hgb = HyperGraphBuilder()
        hgb.load()
        h_stats = hgb.stats()

        return {
            "nodes":       s.get("nodes", 0),
            "edges":       s.get("edges", 0),
            "communities": s.get("communities", 0),
            "density":     s.get("density", 0.0),
            "node_types":  s.get("node_types", {}),
            "hyperedges":  h_stats.get("total_edges", 0),
            "hyper_chunks": h_stats.get("total_chunks", 0),
            "cross_topic_edges": h_stats.get("cross_topic_edges", 0),
        }
    except Exception as e:
        return {"nodes": 0, "edges": 0, "communities": 0, "hyperedges": 0, "error": str(e)}


@app.post("/api/graph/build")
async def build_graph(req: GraphBuildRequest, background_tasks: BackgroundTasks):
    """Запускает построение/обновление графа знаний в фоне."""
    global _graph_stop_flag
    if state["graph"]["status"] == "running":
        return JSONResponse({"error": "Построение графа уже запущено"}, status_code=409)
    _graph_stop_flag = False
    state["graph"]["status"] = "running"
    background_tasks.add_task(_run_graph_build, req)
    return {"status": "started"}


@app.get("/api/graph/stream")
async def graph_stream():
    return StreamingResponse(
        sse_generator(graph_bus, timeout=3600),   # до 1 часа
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _run_graph_build(req: GraphBuildRequest):
    """Фоновый поток построения графа."""
    def emit(msg: str, done: bool = False, error: bool = False):
        graph_bus.publish({"msg": msg, "done": done, "error": error,
                           "ts": datetime.now().strftime("%H:%M:%S")})
    try:
        from collectors.graph_builder import GraphBuilder
        from collectors.hypergraph_builder import HyperGraphBuilder

        chroma_path = str(DATA_DIR / "chroma")

        model_info = f", модель: {req.extractor_model}" if req.extractor_model else ", модель: авто"
        emit(f"🕸 Инициализация GraphBuilder (режим: {req.mode}{model_info})...")
        builder = GraphBuilder(chroma_path=chroma_path, extractor_model=req.extractor_model)

        if req.mode == "rebuild":
            emit("⚠ REBUILD: граф будет перестроен с нуля")

        # ── Построение графа ──────────────────────────────────────────────
        if req.topic:
            emit(f"📌 Строим граф для темы: «{req.topic}»")
            builder.store.load()
            if req.mode == "rebuild":
                # Удаляем узлы только этой темы
                nodes_to_remove = [
                    n for n, d in builder.store.graph.nodes(data=True)
                    if req.topic in d.get("topics", [])
                ]
                builder.store.graph.remove_nodes_from(nodes_to_remove)
                emit(f"  Удалено {len(nodes_to_remove)} узлов темы")

            result = builder.build_topic(req.topic, resume=(req.mode == "resume"))
            emit(f"  ✅ Тема «{req.topic}»: {result['chunks_processed']} чанков, "
                 f"+{result['entities_added']} узлов, +{result['edges_added']} рёбер")
        else:
            emit("🌐 Строим граф по всем темам...")
            if req.mode == "rebuild":
                from collectors.graph_store import GraphStore
                builder.store = GraphStore()
                emit("  Граф сброшен")

            results = builder.build_all(compute_communities=req.communities)
            total_chunks = sum(r.get("chunks_processed", 0) for r in results)
            total_ent    = sum(r.get("entities_added",   0) for r in results)
            total_edges  = sum(r.get("edges_added",      0) for r in results)
            emit(f"  ✅ Всего: {len(results)} тем, {total_chunks} чанков, "
                 f"+{total_ent} узлов, +{total_edges} рёбер")

        stats = builder.store.stats()
        emit(f"📊 Граф: {stats['nodes']} узлов, {stats['edges']} рёбер, "
             f"{stats['communities']} сообществ")

        # ── Вычисляем сообщества если нужно ──────────────────────────────
        if req.communities and not req.topic:
            pass  # уже сделано в build_all
        elif req.communities:
            emit("🔵 Вычисляем сообщества (Louvain)...")
            communities = builder.store.compute_communities()
            builder.store.save()
            emit(f"  ✅ {len(communities)} сообществ")

        # ── Строим HyperGraph ─────────────────────────────────────────────
        if req.hypergraph:
            emit("🕸 Строим HyperGraph...")
            hgb = HyperGraphBuilder(min_chunks=2, min_topics=1)
            n = hgb.build_from_store(builder.store)
            hgb.save()
            h_stats = hgb.stats()
            emit(f"  ✅ {n} гиперрёбер, {h_stats['cross_topic_edges']} cross-topic, "
                 f"{h_stats['total_chunks']} чанков охвачено")

        # Сбрасываем синглтон чтобы следующий запрос загрузил свежий граф
        _invalidate_graph_retriever()

        state["graph"]["status"] = "idle"
        emit("✅ Построение завершено!", done=True)

    except Exception as e:
        state["graph"]["status"] = "idle"
        emit(f"❌ Ошибка: {e}", error=True)


@app.post("/api/graph/schema/generate")
async def generate_graph_schema(req: SchemaGenerateRequest):
    """AI анализирует тексты темы и генерирует оптимальные типы сущностей."""
    try:
        from collectors.graph_extractor import SchemaGenerator

        sg     = SchemaGenerator(model=req.schema_model)
        schema = sg.generate_from_chromadb(
            topic=req.topic,
            chroma_path=str(DATA_DIR / "chroma"),
            n_samples=req.n_samples,
        )
        sg.save(schema)

        return {
            "status":       "ok",
            "topic":        schema.topic,
            "entity_types": schema.entity_types,
            "descriptions": schema.descriptions,
            "rationale":    schema.rationale,
        }
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/graph/schema/list")
async def list_graph_schemas():
    """Возвращает список тем, для которых сгенерированы схемы."""
    try:
        from collectors.graph_extractor import SchemaGenerator
        sg = SchemaGenerator()
        return {"schemas": sg.list_schemas()}
    except Exception as e:
        return {"schemas": [], "error": str(e)}


# ─── /api/iterative ───────────────────────────────────────────────────────────

import re as _re

_iter_bus    = EventBus()
_iter_state  = {
    "status":      "idle",    # idle | running_rag | waiting | collecting | done | error
    "iteration":   0,
    "questions":   [],        # открытые вопросы текущей итерации
    "chunks_before": 0,
    "chunks_after":  0,
    "selected":    [],        # вопросы, выбранные пользователем
    "last_answer": "",        # текст последнего RAG-ответа
    "error":       None,
}
_iter_selection_event = threading.Event()
_iter_stop_flag = False


class IterativeRequest(BaseModel):
    query:         str
    model:         str        = "qwen3.5:9b"
    topic:         Optional[str] = None
    sources:       list[str]  = ["pubmed", "arxiv"]
    max_per_query: int        = 10
    n_results:     int        = 64
    max_tokens:    int        = 8192


def _iter_emit(msg: str, level: str = "info", **extra):
    event = {"msg": msg, "level": level, "ts": datetime.now().strftime("%H:%M:%S"), **extra}
    _iter_bus.publish(event)


def _parse_open_questions(full_text: str) -> list[str]:
    marker = _re.search(
        r'##\s*\d*\.?\s*Открытые вопросы.*?\n(.*?)(?=\n##|\Z)',
        full_text, _re.DOTALL | _re.IGNORECASE
    )
    if not marker:
        return []
    questions = []
    for line in marker.group(1).splitlines():
        line = line.strip()
        line = _re.sub(r'^[-•*\d]+[.)]\s*', '', line).strip()
        if line and line.endswith('?') and len(line) > 15:
            questions.append(line)
    return questions


def _iter_collect_question(question: str, topic: str, sources: list[str],
                            max_per_query: int, agent) -> int:
    total = 0
    _iter_emit(f"  🔎 Сбор: «{question[:65]}»")

    if "pubmed" in sources:
        try:
            from collectors.pubmed_collector import PubMedCollector
            pubmed = PubMedCollector(delay=0.4)
            pmids = pubmed.search_pmids(question, max_results=max_per_query)
            seen: set = set()
            for pmid in pmids:
                if pmid in seen: continue
                seen.add(pmid)
                art = pubmed.fetch_article(pmid)
                if art:
                    art.topic = topic
                    res = agent.ingest_pubmed(art)
                    icon = "✅" if not res.skipped else "⏩"
                    _iter_emit(f"    {icon} PubMed: {art.title[:55]}")
                    if not res.skipped:
                        total += res.chunks_added
        except Exception as e:
            _iter_emit(f"    ⚠ PubMed: {e}", level="warn")

    if "arxiv" in sources:
        try:
            from collectors.arxiv_collector import ArxivCollector
            arxiv_col = ArxivCollector(delay=0.4)
            papers = arxiv_col.search(question, max_results=max_per_query, topic=topic)
            for p in papers:
                res = agent.ingest_raw(
                    text=p["text"], title=p["title"],
                    source="arxiv", topic=topic, url=p.get("url", ""),
                    extra=p.get("extra", {}),
                )
                icon = "✅" if not res.skipped else "⏩"
                _iter_emit(f"    {icon} arXiv: {p['title'][:55]}")
                if not res.skipped:
                    total += res.chunks_added
        except Exception as e:
            _iter_emit(f"    ⚠ arXiv: {e}", level="warn")

    if "openalex" in sources:
        try:
            from collectors.openalex_collector import OpenAlexCollector
            oa = OpenAlexCollector()
            works = oa.search(question, max_results=max_per_query, topic=topic)
            for w in works:
                res = agent.ingest_raw(
                    text=w["text"], title=w["title"],
                    source="openalex", topic=topic, url=w.get("url", ""),
                    extra=w.get("extra", {}),
                )
                if not res.skipped:
                    total += res.chunks_added
                    _iter_emit(f"    ✅ OpenAlex: {w['title'][:55]}")
        except Exception as e:
            _iter_emit(f"    ⚠ OpenAlex: {e}", level="warn")

    if "semantic_scholar" in sources:
        try:
            from collectors.semantic_scholar_collector import SemanticScholarCollector
            ss = SemanticScholarCollector()
            papers = ss.search(question, max_results=max_per_query, topic=topic)
            for p in papers:
                res = agent.ingest_raw(
                    text=p["text"], title=p["title"],
                    source="semantic_scholar", topic=topic, url=p.get("url", ""),
                    extra=p.get("extra", {}),
                )
                if not res.skipped:
                    total += res.chunks_added
                    _iter_emit(f"    ✅ S2: {p['title'][:55]}")
        except Exception as e:
            _iter_emit(f"    ⚠ Semantic Scholar: {e}", level="warn")

    if "core" in sources:
        try:
            from collectors.manifest_collector import ManifestCollector
            core_col = ManifestCollector()
            papers = core_col.search(question, max_results=max_per_query, topic=topic)
            for p in papers:
                res = agent.ingest_raw(
                    text=p["text"], title=p["title"],
                    source="core", topic=topic, url=p.get("url", ""),
                    extra=p.get("extra", {}),
                )
                if not res.skipped:
                    total += res.chunks_added
                    _iter_emit(f"    ✅ CORE: {p['title'][:55]}")
        except Exception as e:
            _iter_emit(f"    ⚠ CORE: {e}", level="warn")

    _iter_emit(f"  → чанков добавлено: {total}")
    return total


def _run_iterative(req: IterativeRequest):
    global _iter_state, _iter_stop_flag

    import importlib
    import query_rag
    importlib.reload(query_rag)

    from agents.ingestion_agent import IngestionAgent
    from knowledge_base.vector_store import get_vector_store

    agent = IngestionAgent(extract_triples=False)

    iteration = 0
    try:
        while not _iter_stop_flag:
            iteration += 1
            _iter_state["iteration"] = iteration
            _iter_state["status"] = "running_rag"
            _iter_emit(f"\n{'═'*55}", level="section")
            _iter_emit(f"🔄 ИТЕРАЦИЯ {iteration}", level="section")
            _iter_emit(f"{'═'*55}", level="section")

            store = get_vector_store()
            _iter_state["chunks_before"] = store.count()
            _iter_emit(f"  База знаний: {store.count()} чанков")

            # ── RAG-запрос ──────────────────────────────────────────────────
            _iter_emit("  ▶ Запускаю RAG-запрос...")
            try:
                full_text, saved_path, _ = query_rag.run(
                    req.query,
                    model=req.model,
                    save=True,
                    topic=req.topic,
                    n_results=req.n_results,
                    max_tokens=req.max_tokens,
                )
            except Exception as e:
                _iter_emit(f"  ❌ Ошибка RAG: {e}", level="error")
                _iter_state["status"] = "error"
                _iter_state["error"] = str(e)
                _iter_emit("", done=True)
                return

            fname = Path(saved_path).name if saved_path else "—"
            _iter_emit(f"  ✅ RAG завершён → {fname}")
            # Передаём текст ответа во фронтенд через SSE
            _iter_state["last_answer"] = full_text
            _iter_emit("", level="answer", answer=full_text, filename=fname)

            # ── Открытые вопросы ────────────────────────────────────────────
            questions = _parse_open_questions(full_text)
            _iter_state["questions"] = questions
            _iter_state["chunks_after"] = get_vector_store().count()

            if not questions:
                _iter_emit("  ℹ Открытых вопросов не найдено. Цикл завершён.")
                break

            _iter_emit(f"  📋 Найдено {len(questions)} открытых вопросов", level="questions",
                       questions=questions)

            # ── Ждём выбора пользователя ────────────────────────────────────
            _iter_state["status"] = "waiting"
            _iter_state["selected"] = []
            _iter_selection_event.clear()
            _iter_emit("  ⏳ Ожидаю выбор вопросов...", level="waiting", questions=questions)
            _iter_selection_event.wait()   # блокируемся до POST /api/iterative/select

            if _iter_stop_flag or not _iter_state["selected"]:
                _iter_emit("  ⛔ Цикл остановлен пользователем.")
                break

            selected = _iter_state["selected"]
            _iter_emit(f"  ✔ Выбрано вопросов: {len(selected)}")

            # ── Сбор источников ─────────────────────────────────────────────
            _iter_state["status"] = "collecting"
            _iter_emit(f"\n📥 Сбор источников по {len(selected)} вопросам...")
            total_new = 0
            for q in selected:
                if _iter_stop_flag:
                    break
                total_new += _iter_collect_question(
                    q, req.topic or "iterative", req.sources, req.max_per_query, agent
                )

            _iter_emit(f"\n  Итого новых чанков: {total_new}")
            if total_new == 0:
                _iter_emit("  ⚠ Новых данных не найдено. Завершаю цикл.")
                break

        _iter_state["status"] = "done"
        _iter_emit(f"\n✅ Итеративный RAG завершён. Итераций: {iteration}", level="ok", done=True)

    except Exception as e:
        _iter_state["status"] = "error"
        _iter_state["error"] = str(e)
        _iter_emit(f"❌ Ошибка: {e}", level="error", done=True)


@app.post("/api/iterative/start")
async def iterative_start(req: IterativeRequest, background_tasks: BackgroundTasks):
    global _iter_stop_flag
    if _iter_state["status"] in ("running_rag", "waiting", "collecting"):
        return JSONResponse({"error": "Итеративный RAG уже запущен"}, status_code=409)
    _iter_stop_flag = False
    _iter_state.update({"status": "running_rag", "iteration": 0,
                         "questions": [], "selected": [], "error": None})
    background_tasks.add_task(_run_iterative, req)
    return {"status": "started"}


@app.post("/api/iterative/select")
async def iterative_select(body: dict):
    """Пользователь передаёт выбранные вопросы (или пустой список = стоп)."""
    global _iter_stop_flag
    selected = body.get("questions", [])
    if not selected:
        _iter_stop_flag = True
    _iter_state["selected"] = selected
    _iter_selection_event.set()
    return {"status": "ok", "selected": len(selected)}


@app.post("/api/iterative/stop")
async def iterative_stop():
    global _iter_stop_flag
    _iter_stop_flag = True
    _iter_selection_event.set()   # разблокируем поток если он ждёт
    return {"status": "stopping"}


@app.get("/api/iterative/status")
async def iterative_status():
    return {
        "status":    _iter_state["status"],
        "iteration": _iter_state["iteration"],
        "questions": _iter_state["questions"],
        "chunks_before": _iter_state["chunks_before"],
        "chunks_after":  _iter_state["chunks_after"],
        "error":     _iter_state["error"],
    }


@app.get("/api/iterative/stream")
async def iterative_stream():
    return StreamingResponse(
        sse_generator(_iter_bus, timeout=7200),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ─── /api/telegram ────────────────────────────────────────────────────────────

@app.post("/api/telegram/start")
async def telegram_start():
    global _telegram_process
    if _telegram_process and _telegram_process.poll() is None:
        return JSONResponse({"error": "Бот уже запущен"}, status_code=409)
    bot_script = BASE_DIR / "telegram_bot.py"
    if not bot_script.exists():
        return JSONResponse({"error": "telegram_bot.py не найден"}, status_code=404)
    _telegram_process = subprocess.Popen(
        [sys.executable, str(bot_script)],
        cwd=str(BASE_DIR),
    )
    return {"status": "started", "pid": _telegram_process.pid}


@app.post("/api/telegram/stop")
async def telegram_stop():
    global _telegram_process
    if not _telegram_process or _telegram_process.poll() is not None:
        return JSONResponse({"error": "Бот не запущен"}, status_code=404)
    _telegram_process.terminate()
    _telegram_process = None
    return {"status": "stopped"}


@app.get("/api/telegram/status")
async def telegram_status():
    running = _telegram_process and _telegram_process.poll() is None
    return {"status": "running" if running else "stopped"}


class SendFileRequest(BaseModel):
    path: str
    caption: Optional[str] = None


@app.post("/api/telegram/send_file")
async def telegram_send_file(req: SendFileRequest):
    """Отправляет файл в Telegram-чат через Bot API (без запуска бота)."""
    import httpx
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")

    token   = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")

    if not token:
        return JSONResponse({"error": "TELEGRAM_BOT_TOKEN не задан в .env"}, status_code=400)
    if not chat_id:
        return JSONResponse({"error": "TELEGRAM_CHAT_ID не задан в .env. Добавь строку TELEGRAM_CHAT_ID=ваш_id"}, status_code=400)

    file_path = Path(req.path)
    if not file_path.exists():
        return JSONResponse({"error": f"Файл не найден: {req.path}"}, status_code=404)

    caption = req.caption or file_path.name
    url = f"https://api.telegram.org/bot{token}/sendDocument"

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            with open(file_path, "rb") as f:
                resp = await client.post(url, data={"chat_id": chat_id, "caption": caption},
                                         files={"document": (file_path.name, f, "text/markdown")})
        data = resp.json()
        if data.get("ok"):
            return {"status": "sent", "file": file_path.name}
        return JSONResponse({"error": data.get("description", "Неизвестная ошибка Telegram")}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
