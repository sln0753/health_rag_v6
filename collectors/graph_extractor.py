# health_knowledge_system/collectors/graph_extractor.py
# Извлекает сущности (Entity) и связи (Relation) из текстовых чанков через LLMRouter
# (Ollama локальные модели + DeepSeek API — без зависимости от anthropic).
# Используется graph_builder.py для построения графа знаний.
# Поддерживает адаптивную генерацию схемы типов через SchemaGenerator.
#
# Использование:
#   from collectors.graph_extractor import GraphExtractor, SchemaGenerator
#
#   # Фаза 1: генерируем типы под тему
#   sg = SchemaGenerator()
#   schema = sg.generate(sample_texts=texts, topic="mitochondria")
#   sg.save(schema, topic="mitochondria")
#
#   # Фаза 2: используем сгенерированные типы
#   extractor = GraphExtractor()
#   extractor.load_schema(topic="mitochondria")
#   result = extractor.extract(text="...", topic="mitochondria")

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from loguru import logger

from core.llm_router import get_router, TaskComplexity

# ── Типы сущностей для медицинской/научной предметной области ─────────────────
ENTITY_TYPES = [
    "DISEASE",       # болезнь, синдром
    "DRUG",          # препарат, лекарство
    "GENE",          # ген, белок
    "PATHWAY",       # биологический путь
    "SYMPTOM",       # симптом
    "TREATMENT",     # вид лечения, терапия
    "BIOMARKER",     # биомаркер, показатель
    "CONCEPT",       # общая научная концепция
    "ORGANISM",      # организм, микроб
    "ANATOMY",       # орган, ткань
    "STUDY",         # исследование, клиническое испытание
    "METRIC",        # метрика, показатель эффективности
    "OTHER",         # всё остальное значимое
]

# ── Промпт для извлечения ─────────────────────────────────────────────────────
_EXTRACT_PROMPT = """\
You are a knowledge graph extractor. Given a text chunk, extract:
1. Named entities of the specified types
2. Relations between entities

Available entity types: {entity_types}

Return ONLY valid JSON in this exact format:
{{
  "entities": [
    {{"name": "...", "type": "ONE_OF_THE_TYPES_ABOVE", "description": "brief 1-sentence description"}}
  ],
  "relations": [
    {{"source": "entity_name", "relation": "verb phrase", "target": "entity_name", "weight": 0.5-1.0}}
  ]
}}

Rules:
- Extract 3-15 entities per chunk (most important ones only)
- Extract 2-10 relations per chunk
- Entity names must be short noun phrases (1-4 words)
- Relation must be a short active verb phrase ("inhibits", "causes", "is_treated_by", etc.)
- Weight 1.0 = strong/direct relation, 0.5 = weak/indirect
- Use only entities you actually extracted in relations
- If an entity doesn't fit any type, use OTHER
- Topic context: {topic}

Text:
{text}"""


@dataclass
class Entity:
    """Именованная сущность из текстового чанка."""
    name:        str
    type:        str
    description: str = ""
    chunk_id:    str = ""   # ID чанка-источника
    topic:       str = ""


@dataclass
class Relation:
    """Направленная связь между двумя сущностями."""
    source:   str
    relation: str
    target:   str
    weight:   float = 0.7
    chunk_id: str   = ""
    topic:    str   = ""


@dataclass
class ExtractionResult:
    """Результат извлечения из одного чанка."""
    entities:  list[Entity]   = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    chunk_id:  str            = ""
    error:     str            = ""


class GraphExtractor:
    """
    Извлекает сущности и связи из текстовых чанков через LLMRouter
    (Ollama локальные модели / DeepSeek API).

    Args:
        max_tokens:  Максимум токенов в ответе
        retry:       Количество повторных попыток при ошибке
        delay:       Задержка между запросами (сек)
        complexity:  TaskComplexity для LLMRouter (default: SIMPLE → qwen3.5:4b)
    """

    def __init__(
        self,
        max_tokens: int            = 1024,
        retry:      int            = 3,
        delay:      float          = 0.5,
        complexity: TaskComplexity = TaskComplexity.SIMPLE,
        model:      Optional[str]  = None,
    ):
        self.max_tokens   = max_tokens
        self.retry        = retry
        self.delay        = delay
        self.complexity   = complexity
        self.model        = model   # если задан — bypasses routing, вызывает complete_with_model
        self._active_types: list[str] = []   # пусто = используем глобальный ENTITY_TYPES

    def load_schema(self, topic: str) -> bool:
        """
        Загружает сгенерированную схему типов для темы из data/graph/schemas/{topic}.json.
        Если схема не найдена — остаётся глобальный ENTITY_TYPES.
        Возвращает True если схема загружена успешно.
        """
        schema_file = SchemaGenerator.schema_path(topic)
        if not schema_file.exists():
            logger.warning(f"GraphExtractor: схема для «{topic}» не найдена, используем ENTITY_TYPES")
            self._active_types = []
            return False
        try:
            data = json.loads(schema_file.read_text(encoding="utf-8"))
            types = data.get("entity_types", [])
            if not types:
                self._active_types = []
                return False
            self._active_types = [t.upper() for t in types]
            logger.info(f"GraphExtractor: загружена схема для «{topic}»: {self._active_types}")
            return True
        except Exception as e:
            logger.error(f"GraphExtractor: ошибка загрузки схемы — {e}")
            self._active_types = []
            return False

    def set_schema(self, entity_types: list[str]) -> None:
        """Задаёт типы сущностей напрямую (без файла)."""
        self._active_types = [t.upper() for t in entity_types]
        logger.info(f"GraphExtractor: установлена схема вручную: {self._active_types}")

    def active_types(self) -> list[str]:
        """Возвращает текущий активный список типов."""
        return self._active_types or ENTITY_TYPES

    def extract(
        self,
        text:     str,
        topic:    str = "",
        chunk_id: str = "",
    ) -> ExtractionResult:
        """
        Извлекает сущности и связи из одного текстового чанка.

        Args:
            text:     Текст чанка (желательно 200-2000 символов)
            topic:    Тема (для контекста промпта)
            chunk_id: ID чанка (для трассировки)

        Returns:
            ExtractionResult с entities и relations
        """
        if not text or len(text.strip()) < 50:
            return ExtractionResult(chunk_id=chunk_id, error="текст слишком короткий")

        # Обрезаем слишком длинные чанки
        text_trunc = text[:3000] if len(text) > 3000 else text

        types_str = "|".join(self.active_types())
        prompt = _EXTRACT_PROMPT.format(
            entity_types=types_str,
            topic=topic or "general",
            text=text_trunc,
        )

        router = get_router()

        for attempt in range(self.retry):
            try:
                if self.model:
                    raw = router.complete_with_model(
                        model_name=self.model,
                        prompt=prompt,
                        max_tokens=self.max_tokens,
                    ).strip()
                else:
                    raw = router.complete(
                        prompt=prompt,
                        complexity=self.complexity,
                        max_tokens=self.max_tokens,
                    ).strip()

                # Вырезаем JSON из возможного markdown-блока
                if "```json" in raw:
                    raw = raw.split("```json")[1].split("```")[0].strip()
                elif "```" in raw:
                    raw = raw.split("```")[1].split("```")[0].strip()

                data = json.loads(raw)
                result = self._parse_result(data, chunk_id=chunk_id, topic=topic)
                logger.debug(
                    f"  GraphExtractor: {len(result.entities)} сущностей, "
                    f"{len(result.relations)} связей (chunk={chunk_id[:12]}...)"
                )
                time.sleep(self.delay)
                return result

            except json.JSONDecodeError as e:
                logger.warning(f"  GraphExtractor: JSON parse error (попытка {attempt+1}): {e}")
                if attempt < self.retry - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return ExtractionResult(chunk_id=chunk_id, error=f"JSON parse error: {e}")

            except Exception as e:
                err_str = str(e)
                logger.warning(f"  GraphExtractor: ошибка API (попытка {attempt+1}): {err_str[:80]}")
                if attempt < self.retry - 1:
                    time.sleep(3 * (attempt + 1))
                    continue
                return ExtractionResult(chunk_id=chunk_id, error=err_str[:120])

        return ExtractionResult(chunk_id=chunk_id, error="все попытки исчерпаны")

    def extract_batch(
        self,
        chunks:   list[dict],
        topic:    str = "",
        progress: bool = True,
    ) -> list[ExtractionResult]:
        """
        Извлекает сущности из списка чанков.

        Args:
            chunks:   [{"id": str, "text": str}, ...]
            topic:    Тема для контекста
            progress: Логировать прогресс

        Returns:
            Список ExtractionResult
        """
        results = []
        total   = len(chunks)
        for i, chunk in enumerate(chunks):
            if progress and i % 10 == 0:
                logger.info(f"  GraphExtractor: {i}/{total} чанков обработано")
            result = self.extract(
                text=chunk.get("text", ""),
                topic=topic,
                chunk_id=chunk.get("id", str(i)),
            )
            results.append(result)
        if progress:
            ok  = sum(1 for r in results if not r.error)
            err = sum(1 for r in results if r.error)
            logger.info(f"  GraphExtractor batch: {ok} OK, {err} ошибок из {total}")
        return results

    # ── Внутренние методы ─────────────────────────────────────────────────────

    def _parse_result(self, data: dict, chunk_id: str, topic: str) -> ExtractionResult:
        """Разбирает JSON-ответ LLM в dataclass-структуры."""
        entities  = []
        relations = []

        valid_types = set(self._active_types or ENTITY_TYPES)

        for e in data.get("entities", []):
            name = str(e.get("name", "")).strip()
            if not name:
                continue
            etype = str(e.get("type", "OTHER")).upper()
            if etype not in valid_types:
                etype = "OTHER"
            entities.append(Entity(
                name=name,
                type=etype,
                description=str(e.get("description", ""))[:200],
                chunk_id=chunk_id,
                topic=topic,
            ))

        entity_names = {e.name for e in entities}

        for r in data.get("relations", []):
            src = str(r.get("source", "")).strip()
            tgt = str(r.get("target", "")).strip()
            rel = str(r.get("relation", "")).strip()
            if not src or not tgt or not rel:
                continue
            # Пропускаем связи с несуществующими сущностями
            if src not in entity_names or tgt not in entity_names:
                continue
            try:
                w = float(r.get("weight", 0.7))
                w = max(0.1, min(1.0, w))
            except (TypeError, ValueError):
                w = 0.7
            relations.append(Relation(
                source=src,
                relation=rel,
                target=tgt,
                weight=w,
                chunk_id=chunk_id,
                topic=topic,
            ))

        return ExtractionResult(
            entities=entities,
            relations=relations,
            chunk_id=chunk_id,
        )


# ══════════════════════════════════════════════════════════════════════════════
# SchemaGenerator — адаптивная генерация типов сущностей под тему
# ══════════════════════════════════════════════════════════════════════════════

_SCHEMA_PROMPT = """\
You are a knowledge graph schema designer. Analyze the sample texts below and \
design the optimal set of named entity types for building a knowledge graph \
about this topic.

Topic: {topic}

Sample texts:
{samples}

Your task:
1. Identify what kinds of named concepts appear most frequently and usefully
2. Design 8-15 entity types that best cover this domain
3. Each type should be: distinct, useful for retrieval, specific enough to be meaningful
4. Always include OTHER as the last type for edge cases

Return ONLY valid JSON:
{{
  "entity_types": ["TYPE1", "TYPE2", ..., "OTHER"],
  "descriptions": {{
    "TYPE1": "what this type covers (1 sentence)",
    "TYPE2": "..."
  }},
  "rationale": "brief explanation of why these types fit this topic"
}}

Rules:
- Type names: UPPERCASE, 1-2 words, no spaces (use underscore: DRUG_TARGET)
- 8-15 types total (including OTHER)
- Types must be mutually exclusive where possible
- Optimise for the specific topic, not generic NER
"""


@dataclass
class TopicSchema:
    """Схема типов сущностей для конкретной темы."""
    topic:        str
    entity_types: list[str]
    descriptions: dict[str, str] = field(default_factory=dict)
    rationale:    str            = ""
    generated_by: str            = ""   # модель


class SchemaGenerator:
    """
    Генерирует оптимальные типы сущностей для конкретной темы через LLMRouter
    (Ollama / DeepSeek API — без зависимости от anthropic).

    Рабочий процесс (двухфазный):
        Фаза 1 — генерация (один раз на тему):
            sg = SchemaGenerator()
            schema = sg.generate(sample_texts=[...], topic="economics")
            sg.save(schema)

        Фаза 2 — использование (при каждом запуске):
            extractor = GraphExtractor()
            extractor.load_schema(topic="economics")
            result = extractor.extract(text="...", topic="economics")

    Схемы хранятся в: data/graph/schemas/{topic}.json

    Args:
        complexity:  TaskComplexity для LLMRouter (default: CLOUD → DeepSeek, лучшее качество схем)
    """

    _SCHEMAS_DIR = Path(os.environ.get(
        "RAG_DATA_DIR",
        Path(__file__).resolve().parent.parent / "data"
    )) / "graph" / "schemas"

    def __init__(
        self,
        complexity: TaskComplexity = TaskComplexity.CLOUD,
        model:      Optional[str]  = None,
    ):
        self.complexity = complexity
        self.model      = model   # если задан — bypasses routing, вызывает complete_with_model

    def generate(
        self,
        sample_texts: list[str],
        topic:        str,
        n_samples:    int = 5,
    ) -> TopicSchema:
        """
        Анализирует сэмплы текстов и генерирует оптимальную схему типов.

        Args:
            sample_texts: Список текстов (чанков) по теме — достаточно 3-10 штук
            topic:        Название темы (для имени файла и промпта)
            n_samples:    Сколько сэмплов передать LLM (берёт первые n_samples)

        Returns:
            TopicSchema с entity_types, descriptions и rationale
        """
        if not sample_texts:
            raise ValueError("SchemaGenerator: нужен хотя бы один сэмпл текста")

        # Берём сэмплы, обрезаем до 500 симв каждый
        samples = sample_texts[:n_samples]
        samples_str = "\n\n---\n\n".join(
            f"[Sample {i+1}]\n{t[:500]}" for i, t in enumerate(samples)
        )

        prompt = _SCHEMA_PROMPT.format(topic=topic, samples=samples_str)

        logger.info(f"SchemaGenerator: генерируем схему для «{topic}» ({len(samples)} сэмплов)...")

        router = get_router()
        try:
            if self.model:
                raw = router.complete_with_model(
                    model_name=self.model,
                    prompt=prompt,
                    max_tokens=1024,
                ).strip()
            else:
                raw = router.complete(
                    prompt=prompt,
                    complexity=self.complexity,
                    max_tokens=1024,
                ).strip()

            if "```json" in raw:
                raw = raw.split("```json")[1].split("```")[0].strip()
            elif "```" in raw:
                raw = raw.split("```")[1].split("```")[0].strip()

            data = json.loads(raw)

            types = [t.upper() for t in data.get("entity_types", [])]
            if "OTHER" not in types:
                types.append("OTHER")

            schema = TopicSchema(
                topic=topic,
                entity_types=types,
                descriptions=data.get("descriptions", {}),
                rationale=data.get("rationale", ""),
                generated_by=f"llm_router:{self.complexity.value}",
            )
            logger.success(
                f"SchemaGenerator: сгенерировано {len(types)} типов для «{topic}»: {types}"
            )
            return schema

        except json.JSONDecodeError as e:
            logger.error(f"SchemaGenerator: JSON parse error — {e}")
            return self._fallback_schema(topic)
        except Exception as e:
            logger.error(f"SchemaGenerator: ошибка API — {e}")
            return self._fallback_schema(topic)

    def generate_from_chromadb(
        self,
        topic:       str,
        chroma_path: str,
        collection:  str = "health_knowledge",
        n_samples:   int = 8,
    ) -> TopicSchema:
        """
        Удобный метод: берёт сэмплы прямо из ChromaDB по теме и генерирует схему.

        Args:
            topic:       Ключ темы в ChromaDB
            chroma_path: Путь к ChromaDB
            collection:  Имя коллекции
            n_samples:   Сколько чанков взять для анализа
        """
        try:
            import chromadb
            client = chromadb.PersistentClient(path=chroma_path)
            col    = client.get_or_create_collection(collection)
            result = col.get(
                where={"topic": topic},
                include=["documents"],
                limit=n_samples,
            )
            docs = [d for d in (result.get("documents") or []) if d]
            if not docs:
                logger.warning(f"SchemaGenerator: нет чанков для темы «{topic}» в ChromaDB")
                return self._fallback_schema(topic)
            logger.info(f"SchemaGenerator: взято {len(docs)} чанков из ChromaDB для «{topic}»")
            return self.generate(sample_texts=docs, topic=topic, n_samples=n_samples)
        except Exception as e:
            logger.error(f"SchemaGenerator: ошибка ChromaDB — {e}")
            return self._fallback_schema(topic)

    def save(self, schema: TopicSchema) -> Path:
        """
        Сохраняет схему в data/graph/schemas/{topic}.json.
        Возвращает путь к файлу.
        """
        path = self.schema_path(schema.topic)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "topic":        schema.topic,
            "entity_types": schema.entity_types,
            "descriptions": schema.descriptions,
            "rationale":    schema.rationale,
            "generated_by": schema.generated_by,
        }
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(f"SchemaGenerator: схема сохранена → {path}")
        return path

    def load(self, topic: str) -> Optional[TopicSchema]:
        """
        Загружает схему для темы из файла.
        Возвращает None если файл не найден.
        """
        path = self.schema_path(topic)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return TopicSchema(
                topic=data["topic"],
                entity_types=data.get("entity_types", []),
                descriptions=data.get("descriptions", {}),
                rationale=data.get("rationale", ""),
                generated_by=data.get("generated_by", ""),
            )
        except Exception as e:
            logger.error(f"SchemaGenerator: ошибка загрузки схемы «{topic}» — {e}")
            return None

    def list_schemas(self) -> list[str]:
        """Возвращает список тем, для которых есть сохранённые схемы."""
        if not self._SCHEMAS_DIR.exists():
            return []
        return [p.stem for p in self._SCHEMAS_DIR.glob("*.json")]

    @classmethod
    def schema_path(cls, topic: str) -> Path:
        """Возвращает путь к файлу схемы для темы."""
        safe = topic.replace(" ", "_").replace("/", "_")
        return cls._SCHEMAS_DIR / f"{safe}.json"

    # ── Внутренние методы ─────────────────────────────────────────────────────

    def _fallback_schema(self, topic: str) -> TopicSchema:
        """Возвращает глобальный ENTITY_TYPES как запасную схему."""
        logger.warning(f"SchemaGenerator: используем fallback ENTITY_TYPES для «{topic}»")
        return TopicSchema(
            topic=topic,
            entity_types=ENTITY_TYPES,
            rationale="fallback: глобальный список типов",
        )
