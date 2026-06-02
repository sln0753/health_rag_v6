# health_knowledge_system/query_rag.py
# Универсальный RAG-запрос к базе знаний.
# Модель сама решает как структурировать ответ на основе TOC документов.
#
# Примеры запуска:
#   python query_rag.py "сделай обзор по митофагии"
#   python query_rag.py "как митохондрии связаны со старением?"
#   python query_rag.py "практические советы для улучшения митохондрий" --model qwen3.5:4b
#   python query_rag.py "сравни влияние аэробных и силовых нагрузок на митохондрии" --model qwen3.6:35b

import sys
import json
import re
import argparse
from pathlib import Path
from datetime import datetime
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent))

from knowledge_base.vector_store import get_vector_store
from core.llm_router import get_router
from core.config import TaskComplexity

# ─── Промпты ─────────────────────────────────────────────────────────────────

PLANNER_SYSTEM = """Ты — научный редактор. Анализируешь запрос пользователя
и содержимое базы знаний, затем составляешь оптимальный план ответа.
Отвечай строго в формате JSON — без пояснений, только JSON."""

PLANNER_PROMPT = """Пользователь задал запрос: «{query}»

Ниже — оглавления всех документов из базы знаний:
{toc_map}

Составь план ответа: от 3 до 7 разделов, которые наилучшим образом
раскрывают тему запроса на основе имеющихся данных.

Для каждого раздела укажи:
- "title": название раздела на русском языке
- "query": поисковый запрос для получения нужных данных из базы

Ответь ТОЛЬКО валидным JSON:
[
  {{"title": "Название", "query": "поисковый запрос"}},
  ...
]"""

WRITER_SYSTEM = """Ты — научный редактор. Пишешь развёрнутый раздел строго на основе
предоставленного контекста из базы знаний.
Требования к ответу:
- Язык: русский, научно-популярный стиль
- Формат: связный текст без вложенных заголовков и маркированных списков
- Детализация: давай максимально подробный ответ — раскрой механизмы, примеры, сравнения, цифры — всё что есть в контексте
- Если данных недостаточно — честно укажи это и используй то что есть
- При ссылке на источник используй его номер в квадратных скобках: [1], [2], [3] и т.д.
  Номера соответствуют номерам источников в начале каждого блока контекста."""

WRITER_PROMPT = """Контекст из базы знаний:
{context}

Напиши раздел: «{title}»
Раскрой тему в контексте общего запроса: «{query}»"""

SOURCES_SYSTEM = """Ты — научный редактор. Оформляешь список источников в виде
структурированной библиографии на русском языке.
Группируй источники: сначала научные статьи (PubMed), затем энциклопедические (Wikipedia)."""

SOURCES_PROMPT = """Запрос пользователя был: «{query}»

Ниже — сырой список источников, использованных при подготовке ответа:
{raw_sources}

Оформи их как аккуратный список литературы в формате Markdown.
Добавь краткий вводный абзац (1-2 предложения) о том, какие типы источников использованы.
Группировка: сначала научные статьи (PubMed), затем энциклопедические (Wikipedia)."""


# Системные промпты под формат ответа
FORMAT_SYSTEMS = {
    "brief": (
        "Ты эксперт-аналитик. Дай краткий, чёткий ответ на основе контекста из базы знаний. "
        "Пиши на русском языке. Объём: 2-3 абзаца, только самое важное."
    ),
    "detailed": (
        "Ты эксперт-аналитик. Давай максимально подробный и развёрнутый ответ. "
        "Раскрой все аспекты вопроса, которые есть в контексте: "
        "механизмы, преимущества, недостатки, сравнения, примеры. "
        "Пиши на русском языке. Если в контексте нет нужной информации — явно скажи об этом."
    ),
    "presentation": (
        "Ты эксперт-аналитик. Оформи ответ в формате структурированной презентации на русском языке. "
        "Используй заголовки ## для слайдов, маркированные списки для ключевых тезисов. "
        "Каждый слайд: заголовок + 3-5 коротких тезисов. Итоговый слайд: Ключевые выводы."
    ),
}


DEFAULT_MODEL = "qwen3.5:9b"


# ─── Шаг 1: планирование структуры ответа ────────────────────────────────────

def plan_response(query: str, model: str, topic: str = None) -> list[dict]:
    """Модель анализирует TOC базы и строит план ответа под конкретный запрос."""
    store  = get_vector_store()
    router = get_router()

    # Получаем TOC-чанки (с фильтром по теме если указана)
    where_filter = {"chunk_type": {"$eq": "toc"}}
    if topic:
        where_filter = {"$and": [{"chunk_type": {"$eq": "toc"}}, {"topic": {"$eq": topic}}]}

    toc_data = store.collection.get(
        where=where_filter,
        include=["documents", "metadatas"],
    )

    if not toc_data["documents"]:
        print("⚠ TOC не найдены. Запусти backfill_toc.py")
        return []

    # Форматируем карту знаний для модели
    entries = []
    for text, meta in zip(toc_data["documents"], toc_data["metadatas"]):
        source  = meta.get("source", "?")
        title   = meta.get("title", "—")
        year    = meta.get("year", "")
        lang    = meta.get("lang", "")
        toc_lines = text.split("\n", 1)[1] if "\n" in text else text

        if source == "pubmed":
            header = f"[PubMed {year}] {title}"
        else:
            header = f"[Wikipedia/{lang}] {title}"

        entries.append(f"{header}\n{toc_lines}")

    toc_map = "\n\n".join(entries)

    print(f"  TOC-карта: {len(entries)} документов → планирую структуру ответа...", end=" ", flush=True)

    raw = router.complete_with_model(
        model_name=model,
        prompt=PLANNER_PROMPT.format(query=query, toc_map=toc_map),
        system_prompt=PLANNER_SYSTEM,
        temperature=0.2,
        max_tokens=800,
    )

    # Парсим JSON
    match = re.search(r'\[.*\]', raw, re.DOTALL)
    if match:
        try:
            sections = json.loads(match.group())
            if isinstance(sections, list) and all("title" in s and "query" in s for s in sections):
                print(f"✓ ({len(sections)} разделов)")
                return sections
        except json.JSONDecodeError:
            pass

    print("⚠ не удалось разобрать JSON, использую прямой поиск")
    return []


# ─── Шаг 2: генерация каждого раздела ────────────────────────────────────────

def generate_section(query: str, title: str, search_query: str, model: str, topic: str = None, hippo: bool = False,
                     n_results: int = 16, max_tokens: int = 8192, fmt: str = "detailed",
                     global_sources: list = None, extra_context: str = "") -> tuple[str, list[dict]]:
    """Генерирует один раздел ответа.

    Args:
        global_sources: общий список источников (dict) уже собранных — для сквозной нумерации.
                        Модифицируется на месте: новые источники добавляются в конец.
    Returns:
        (текст раздела, список новых источников-dict добавленных в этом разделе)
    """
    router = get_router()
    if global_sources is None:
        global_sources = []

    if hippo:
        from knowledge_base.hippo_retriever import get_hippo_retriever
        retriever = get_hippo_retriever(model=model, topic=topic)
        results = retriever.retrieve(search_query, n_results=n_results)
    else:
        store = get_vector_store()
        results = store.search(search_query, n_results=n_results, topic_filter=topic)

    if not results:
        return "_Данных по этой теме в базе не найдено._", []

    # Строим пронумерованный контекст — номер = позиция в global_sources + 1
    seen_titles = {s["title"]: s["num"] for s in global_sources}
    new_sources: list[dict] = []
    context_parts: list[str] = []

    for r in results:
        src     = r["metadata"].get("source", "?")
        title_r = r["metadata"].get("title", "?")
        url     = r["metadata"].get("url", "")
        year    = r["metadata"].get("year", "")
        journal = r["metadata"].get("journal", "")
        pmid    = r["metadata"].get("pmid", "")

        if title_r not in seen_titles:
            num = len(global_sources) + len(new_sources) + 1
            seen_titles[title_r] = num
            new_sources.append({
                "num":     num,
                "source":  src,
                "title":   title_r,
                "url":     url,
                "year":    str(year),
                "journal": journal,
                "pmid":    str(pmid),
            })
        else:
            num = seen_titles[title_r]

        context_parts.append(
            f"[{num}] [{src} | {title_r[:60]}]\n{r['text']}"
        )

    # Добавляем новые источники в глобальный список
    global_sources.extend(new_sources)

    context_parts_all = context_parts
    if extra_context:
        context_parts_all = [f"[Граф знаний]\n{extra_context}"] + context_parts
    context = "\n\n".join(context_parts_all)
    writer_sys = FORMAT_SYSTEMS.get(fmt, WRITER_SYSTEM)
    text = router.complete_with_model(
        model_name=model,
        prompt=WRITER_PROMPT.format(context=context, title=title, query=query),
        system_prompt=writer_sys,
        temperature=0.2,
        max_tokens=max_tokens,
    )

    return text.strip(), new_sources


# ─── Fallback: прямой RAG без планировщика ───────────────────────────────────

def direct_rag(query: str, model: str, topic: str = None, hippo: bool = False,
               n_results: int = 16, max_tokens: int = 8192, fmt: str = "detailed",
               extra_context: str = "") -> tuple[str, list[dict]]:
    """Простой RAG-ответ без структурирования — если планировщик не сработал.

    Returns:
        (текст ответа, список источников как dict)
    """
    router = get_router()

    if hippo:
        from knowledge_base.hippo_retriever import get_hippo_retriever
        retriever = get_hippo_retriever(model=model, topic=topic)
        results = retriever.retrieve(query, n_results=n_results)
    else:
        store = get_vector_store()
        results = store.search(query, n_results=n_results, topic_filter=topic)

    # Собираем пронумерованные источники
    seen_titles: dict[str, int] = {}
    sources: list[dict] = []
    context_parts: list[str] = []

    for r in results:
        src     = r["metadata"].get("source", "?")
        title_r = r["metadata"].get("title", "?")
        url     = r["metadata"].get("url", "")
        year    = r["metadata"].get("year", "")
        journal = r["metadata"].get("journal", "")
        pmid    = r["metadata"].get("pmid", "")

        if title_r not in seen_titles:
            num = len(sources) + 1
            seen_titles[title_r] = num
            sources.append({
                "num":     num,
                "source":  src,
                "title":   title_r,
                "url":     url,
                "year":    str(year),
                "journal": journal,
                "pmid":    str(pmid),
            })
        else:
            num = seen_titles[title_r]

        context_parts.append(f"[{num}] [{src} | {title_r[:60]}]\n{r['text']}")

    full_context = (f"[Граф знаний]\n{extra_context}\n\n" if extra_context else "") + \
                   "\n\n".join(context_parts)
    system = FORMAT_SYSTEMS.get(fmt, FORMAT_SYSTEMS["detailed"])
    text = router.complete_with_model(
        model_name=model,
        prompt=f"Контекст:\n{full_context}\n\nВопрос/запрос: {query}",
        system_prompt=system,
        temperature=0.2,
        max_tokens=max_tokens,
    )
    return text, sources


# ─── Шаг 3: форматирование списка источников ─────────────────────────────────

def format_sources_section(sources: list[dict]) -> str:
    """Форматирует пронумерованный список источников в Markdown без LLM."""
    if not sources:
        return "_Источники не найдены._"

    pubmed_lines = []
    wiki_lines   = []
    other_lines  = []

    for s in sources:
        num     = s["num"]
        title   = s["title"]
        url     = s.get("url", "")
        src     = s.get("source", "")
        year    = s.get("year", "")
        journal = s.get("journal", "")
        pmid    = s.get("pmid", "")

        if src == "pubmed":
            line = f"[{num}] {title}"
            if journal:
                line += f" // {journal}"
            if year:
                line += f" ({year})"
            if url:
                line += f" — [PubMed]({url})"
            if pmid:
                line += f" (PMID: {pmid})"
            pubmed_lines.append(line)
        elif src == "wikipedia":
            line = f"[{num}] {title}"
            if url:
                line += f" — [Wikipedia]({url})"
            wiki_lines.append(line)
        else:
            line = f"[{num}] {title}"
            if url:
                line += f" — [{src}]({url})"
            other_lines.append(line)

    parts = []
    if pubmed_lines:
        parts.append("**Научные статьи (PubMed)**\n\n" + "\n\n".join(pubmed_lines))
    if wiki_lines:
        parts.append("**Энциклопедические источники (Wikipedia)**\n\n" + "\n\n".join(wiki_lines))
    if other_lines:
        parts.append("**Прочие источники**\n\n" + "\n\n".join(other_lines))

    return "\n\n".join(parts)


# ─── Сборка и сохранение ─────────────────────────────────────────────────────

def _save_result(text: str, query: str, fmt: str, hippo: bool) -> str | None:
    """Сохраняет результат в файл с timestamp. Возвращает путь или None."""
    try:
        safe_name   = re.sub(r'[^\w\-]', '_', query[:40]).strip('_')
        mode_suffix = "_hippo" if hippo else ""
        fmt_suffix  = f"_{fmt}" if fmt != "detailed" else ""
        ts          = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path    = Path(__file__).parent / "data" / f"rag_{safe_name}{mode_suffix}{fmt_suffix}_{ts}.txt"
        out_path.parent.mkdir(exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"\n✅ Сохранено: {out_path}")
        return str(out_path)
    except Exception as e:
        print(f"\n⚠ Не удалось сохранить: {e}")
        return None


def run(query: str, model: str = DEFAULT_MODEL, save: bool = True, topic: str = None, hippo: bool = False,
        fmt: str = "detailed", n_results: int = 16, max_tokens: int = 8192,
        extra_context: str = "") -> tuple[str, str | None, list[dict]]:
    """Выполняет RAG-запрос.

    Returns:
        (full_text, saved_path, sources)
        sources — список dict: {num, source, title, url, year, journal, pmid}
    """
    print(f"\n{'='*65}")
    print(f"Запрос: {query}")
    print(f"{'='*65}\n")

    mode = "HippoRAG" if hippo else "RAG"
    print(f"  Модель: {model} | Режим: {mode} | Формат: {fmt} | Чанков: {n_results} | MaxTok: {max_tokens}" + (f" | Тема: {topic}" if topic else ""))

    # Формат brief — сразу прямой ответ без плана
    if fmt == "brief":
        print("\nРежим: краткий ответ...")
        result, sources = direct_rag(query, model, topic=topic, hippo=hippo,
                                     n_results=n_results, max_tokens=max_tokens, fmt=fmt,
                                     extra_context=extra_context)
        full = result + "\n\n## Источники\n\n" + format_sources_section(sources) if sources else result
        print(f"\n{result}")
        saved_path = _save_result(full, query, fmt, hippo) if save else None
        return full, saved_path, sources

    # Планирование
    sections = plan_response(query, model, topic=topic)

    if not sections:
        print("\nПрямой RAG-ответ...")
        result, sources = direct_rag(query, model, topic=topic, hippo=hippo,
                                     n_results=n_results, max_tokens=max_tokens, fmt=fmt,
                                     extra_context=extra_context)
        full = result + "\n\n## Источники\n\n" + format_sources_section(sources) if sources else result
        print(f"\n{result}")
        saved_path = _save_result(full, query, fmt, hippo) if save else None
        return full, saved_path, sources

    # Генерация разделов — сквозной список источников для правильной нумерации
    print(f"\nГенерирую {len(sections)} разделов...\n")
    global_sources: list[dict] = []   # пополняется внутри generate_section
    sections_md: list[str] = []

    for i, section in enumerate(sections, 1):
        title   = section["title"]
        s_query = section["query"]
        print(f"  [{i}/{len(sections)}] {title}...", end=" ", flush=True)
        # extra_context передаём только в первый раздел — чтобы не дублировать
        text, _ = generate_section(
            query, title, s_query, model,
            topic=topic, hippo=hippo,
            n_results=n_results, max_tokens=max_tokens, fmt=fmt,
            global_sources=global_sources,
            extra_context=extra_context if i == 1 else "",
        )
        sections_md.append(f"## {i}. {title}\n\n{text}")
        print("✓")

    # Сборка документа
    date_str = datetime.now().strftime("%d.%m.%Y %H:%M")
    store = get_vector_store()
    header = (
        f"# {query}\n\n"
        f"_Дата: {date_str} | Модель: {model} | База: {store.count()} чанков_\n\n"
        f"---\n\n"
    )
    print("\n  Формирую список источников...", end=" ", flush=True)
    sources_text = format_sources_section(global_sources)
    sources_md = "\n## Источники\n\n" + sources_text
    print("✓")
    full_text = header + "\n\n".join(sections_md) + "\n\n" + sources_md

    # Сохранение
    saved_path = _save_result(full_text, query, fmt, hippo) if save else None

    return full_text, saved_path, global_sources


def main():
    parser = argparse.ArgumentParser(description="RAG-запрос к базе знаний")
    parser.add_argument("query", help="Запрос или тема")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollama модель (default: {DEFAULT_MODEL})")
    parser.add_argument("--topic", default=None, help="Фильтр по теме (mitochondria, hipporag, yoga, ...)")
    parser.add_argument("--hippo", action="store_true", help="Использовать HippoRAG (граф знаний + PPR)")
    parser.add_argument("--no-save", action="store_true", help="Не сохранять файл")
    args = parser.parse_args()

    run(args.query, model=args.model, save=not args.no_save, topic=args.topic, hippo=args.hippo)


if __name__ == "__main__":
    main()
