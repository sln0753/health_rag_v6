# health_knowledge_system/collectors/pdf_collector.py
# Извлечение текста, таблиц и подписей изображений из PDF-файлов.
# Стратегия:
#   1. pdfplumber  — основной: извлекает текст + таблицы (→ Markdown)
#   2. pymupdf     — дополнение: title/author из метаданных, блоки текста
#   3. pytesseract — OCR для страниц без текстового слоя (сканы)
# Результат: единая строка текста, готовая для IngestionAgent.ingest_raw()

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@dataclass
class PdfDocument:
    """Результат извлечения текста из PDF."""
    title:      str
    text:       str
    source:     str = "pdf"
    topic:      str = ""
    url:        str = ""
    n_pages:    int = 0
    n_tables:   int = 0
    n_ocr_pages: int = 0
    author:     str = ""
    extra:      dict = field(default_factory=dict)


class PdfCollector:
    """
    Извлекает текст из PDF-файлов с поддержкой таблиц и OCR.

    Таблицы конвертируются в Markdown-формат и вставляются
    в поток текста на своём месте для сохранения контекста.
    """

    # Минимальное количество символов на странице —
    # если меньше, считаем страницу изображением и запускаем OCR
    MIN_TEXT_LEN = 80
    # Разрешение рендеринга для OCR (DPI)
    OCR_DPI = 200

    def __init__(self, ocr: bool = True, lang: str = "rus+eng"):
        """
        Args:
            ocr:  Включить OCR для страниц без текстового слоя
            lang: Язык(и) для pytesseract (через '+')
        """
        self.ocr  = ocr
        self.lang = lang

    def collect(
        self,
        path: str | Path,
        title: Optional[str] = None,
        topic: str = "",
        source: str = "pdf",
        url: str = "",
    ) -> PdfDocument:
        """
        Извлекает весь текст из PDF-файла.

        Args:
            path:   Путь к PDF
            title:  Название документа (если None — из метаданных или имени файла)
            topic:  Тема для RAG (slug)
            source: Тип источника (pdf, book, report, ...)
            url:    URL оригинала если есть

        Returns:
            PdfDocument с полным текстом
        """
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"PDF не найден: {path}")

        logger.info(f"Читаю PDF: {path.name}")

        # Метаданные через pymupdf
        meta   = self._get_meta_fitz(path)
        title  = title or meta.get("title") or path.stem
        author = meta.get("author", "")

        pages_text: list[str] = []
        n_tables   = 0
        n_ocr      = 0

        import pdfplumber
        with pdfplumber.open(path) as pdf:
            n_pages = len(pdf.pages)
            logger.info(f"  Страниц: {n_pages}")

            for i, page in enumerate(pdf.pages, 1):
                page_parts: list[str] = []

                # ── Таблицы ──────────────────────────────────────────────
                try:
                    tables = page.extract_tables()
                    for tbl in tables:
                        md = self._table_to_markdown(tbl)
                        if md:
                            page_parts.append(md)
                            n_tables += 1
                except Exception as e:
                    logger.debug(f"  Таблица на стр.{i}: {e}")

                # ── Текст ────────────────────────────────────────────────
                text = page.extract_text(x_tolerance=3, y_tolerance=3) or ""
                text = self._clean(text)

                if len(text) >= self.MIN_TEXT_LEN:
                    page_parts.append(text)
                elif self.ocr:
                    # Страница — скан или изображение → OCR
                    ocr_text = self._ocr_page(page)
                    if ocr_text:
                        page_parts.append(ocr_text)
                        n_ocr += 1
                        logger.debug(f"  OCR стр.{i}: {len(ocr_text)} символов")
                else:
                    if text:
                        page_parts.append(text)

                if page_parts:
                    pages_text.append(f"\n\n[Страница {i}]\n" + "\n\n".join(page_parts))

        full_text = "\n".join(pages_text).strip()
        logger.info(
            f"  Готово: {len(full_text)} симв. | "
            f"{n_tables} таблиц | {n_ocr} OCR-страниц"
        )

        return PdfDocument(
            title=title,
            text=full_text,
            source=source,
            topic=topic,
            url=url,
            n_pages=n_pages,
            n_tables=n_tables,
            n_ocr_pages=n_ocr,
            author=author,
            extra={"filename": path.name, "n_pages": n_pages},
        )

    # ─── Вспомогательные методы ──────────────────────────────────────────────

    @staticmethod
    def _get_meta_fitz(path: Path) -> dict:
        """Читает метаданные PDF через pymupdf."""
        try:
            import fitz
            doc  = fitz.open(str(path))
            meta = doc.metadata or {}
            doc.close()
            return {
                "title":  (meta.get("title") or "").strip(),
                "author": (meta.get("author") or "").strip(),
            }
        except Exception:
            return {}

    @staticmethod
    def _table_to_markdown(table: list[list]) -> str:
        """Конвертирует таблицу pdfplumber в Markdown."""
        if not table:
            return ""

        # Убираем None и очищаем ячейки
        rows = []
        for row in table:
            cleaned = [str(cell or "").replace("\n", " ").strip() for cell in row]
            rows.append(cleaned)

        if not rows:
            return ""

        # Выравниваем ширину столбцов
        n_cols = max(len(r) for r in rows)
        rows   = [r + [""] * (n_cols - len(r)) for r in rows]

        header    = rows[0]
        separator = ["---"] * n_cols
        body      = rows[1:] if len(rows) > 1 else []

        lines = [
            "| " + " | ".join(header)    + " |",
            "| " + " | ".join(separator) + " |",
        ]
        for row in body:
            lines.append("| " + " | ".join(row) + " |")

        return "\n".join(lines)

    def _ocr_page(self, page) -> str:
        """OCR одной страницы через pytesseract (рендерим через pdfplumber→PIL)."""
        try:
            import pytesseract
            img = page.to_image(resolution=self.OCR_DPI).original
            text = pytesseract.image_to_string(img, lang=self.lang)
            return self._clean(text)
        except Exception as e:
            logger.debug(f"OCR ошибка: {e}")
            return ""

    @staticmethod
    def _clean(text: str) -> str:
        """Базовая очистка текста."""
        if not text:
            return ""
        # Убираем висящие дефисы переноса
        text = re.sub(r'-\n(\w)', r'\1', text)
        # Несколько пустых строк → одна
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()
