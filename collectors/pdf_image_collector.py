# health_knowledge_system/collectors/pdf_image_collector.py
# Извлечение изображений из PDF и генерация текстовых описаний для RAG.
#
# Режимы (выбираются автоматически по доступности):
#   1. ollama — любая vision-модель через Ollama API (qwen3.5, llava, ...)
#              ~5-30 сек/картинка, подробные описания
#   2. text   — текстовый контекст вокруг картинки (±N строк) без модели
#              мгновенно, не требует LLM
#
# Результат: список ImageChunk — текстовое описание + метаданные для ChromaDB

import sys
import base64
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Callable
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MIN_IMAGE_SIZE  = 100    # пикселей по каждой стороне — игнорируем иконки
MIN_IMAGE_BYTES = 4096   # минимальный размер данных картинки


@dataclass
class ImageChunk:
    """Текстовое описание одного изображения из PDF."""
    doc_id:    str
    page:      int
    img_index: int
    caption:   str          # описание от модели или контекстный текст
    mode:      str          # "ollama" | "text_context"
    width:     int = 0
    height:    int = 0
    extra:     dict = field(default_factory=dict)


class PdfImageCollector:
    """
    Извлекает изображения из PDF и создаёт текстовые описания для индексации.

    Использует Ollama vision если доступен, иначе — текстовый контекст.
    """

    def __init__(
        self,
        mode: str = "auto",             # "auto" | "ollama" | "text"
        ollama_model: str = "qwen3.5:4b",  # vision-модель
        ollama_url: str = "http://localhost:11434",
        context_lines: int = 5,
        min_size: int = MIN_IMAGE_SIZE,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ):
        self.mode          = mode
        self.ollama_model  = ollama_model
        self.ollama_url    = ollama_url
        self.context_lines = context_lines
        self.min_size      = min_size
        self.progress_cb   = progress_cb
        self._actual_mode  = self._detect_mode()

    def _detect_mode(self) -> str:
        if self.mode == "text":
            logger.info("PDF-images: режим text_context")
            return "text"
        # Проверяем доступность Ollama
        try:
            import urllib.request
            req = urllib.request.urlopen(f"{self.ollama_url}/api/tags", timeout=3)
            req.read()
            logger.info(f"PDF-images: Ollama доступен → используем {self.ollama_model}")
            return "ollama"
        except Exception as e:
            if self.mode == "ollama":
                raise RuntimeError(f"Ollama недоступен: {e}")
            logger.warning(f"PDF-images: Ollama недоступен ({e}) → text_context")
            return "text"

    def collect(
        self,
        path: str | Path,
        doc_id: str,
        topic: str = "",
    ) -> list[ImageChunk]:
        """
        Извлекает изображения из PDF и возвращает список ImageChunk.

        Args:
            path:   путь к PDF
            doc_id: doc_id уже загруженного документа
            topic:  slug темы
        """
        import fitz  # PyMuPDF

        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"PDF не найден: {path}")

        doc = fitz.open(str(path))
        n_pages = len(doc)
        chunks: list[ImageChunk] = []

        total_images = sum(len(page.get_images(full=True)) for page in doc)
        logger.info(
            f"PDF-images: {path.name} | {n_pages} стр. "
            f"| ~{total_images} изображений | режим={self._actual_mode}"
        )

        processed = 0
        for page_num, page in enumerate(doc, 1):
            page_text = page.get_text("text") or ""
            images = page.get_images(full=True)

            for img_idx, img_info in enumerate(images):
                xref = img_info[0]
                try:
                    chunk = self._process_image(
                        doc, xref, page_num, img_idx,
                        page_text, doc_id, topic,
                    )
                    if chunk:
                        chunks.append(chunk)
                        logger.debug(
                            f"  стр.{page_num} img{img_idx}: "
                            f"{chunk.width}×{chunk.height}px → {chunk.caption[:60]}"
                        )
                except Exception as e:
                    logger.debug(f"  стр.{page_num} img{img_idx}: пропущено ({e})")

                processed += 1
                if self.progress_cb:
                    self.progress_cb(
                        processed, total_images,
                        f"Страница {page_num}/{n_pages}, изображение {img_idx+1}"
                    )

        doc.close()
        logger.info(
            f"PDF-images: готово — {len(chunks)} описаний "
            f"из {total_images} изображений"
        )
        return chunks

    # ─── Обработка одного изображения ────────────────────────────────────────

    def _process_image(
        self,
        doc,
        xref: int,
        page_num: int,
        img_idx: int,
        page_text: str,
        doc_id: str,
        topic: str,
    ) -> Optional[ImageChunk]:
        import fitz

        pix = fitz.Pixmap(doc, xref)

        # Конвертируем любой colorspace → RGB для единообразия (CMYK, Gray, DeviceN, None → RGB)
        try:
            if pix.colorspace is None or pix.colorspace.name != "DeviceRGB":
                pix = fitz.Pixmap(fitz.csRGB, pix)
        except Exception as e:
            raise RuntimeError(f"colorspace convert failed: {e}")

        w, h = pix.width, pix.height

        # Фильтрация мелких изображений (иконки, декоративные линии)
        if w < self.min_size or h < self.min_size:
            return None
        if len(pix.samples) < MIN_IMAGE_BYTES:
            return None

        if self._actual_mode == "ollama":
            caption = self._caption_ollama(pix, page_num, img_idx)
        else:
            caption = self._caption_text_context(page_text, page_num, img_idx)

        if not caption or len(caption.strip()) < 10:
            return None

        return ImageChunk(
            doc_id=doc_id,
            page=page_num,
            img_index=img_idx,
            caption=caption.strip(),
            mode=self._actual_mode,
            width=w,
            height=h,
            extra={"topic": topic, "xref": str(xref)},
        )

    # ─── Режим Ollama vision ──────────────────────────────────────────────────

    def _caption_ollama(self, pix, page_num: int, img_idx: int) -> str:
        """Описывает изображение через Ollama vision API."""
        import urllib.request, json

        # PNG → base64
        png_bytes = pix.tobytes("png")
        b64 = base64.b64encode(png_bytes).decode("utf-8")

        payload = {
            "model": self.ollama_model,
            "prompt": (
                "Describe this image in detail. "
                "Focus on anatomical structures, muscles, fascia, body systems, "
                "diagrams, charts, or any medical/scientific content visible. "
                "Be specific and concise (2-4 sentences)."
            ),
            "images": [b64],
            "stream": False,
            "options": {"temperature": 0.1},
        }

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.ollama_url}/api/generate",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read().decode("utf-8"))

        caption = result.get("response", "").strip()

        # Убираем thinking-теги если модель с reasoning
        caption = re.sub(r'<think>.*?</think>', '', caption, flags=re.DOTALL).strip()

        logger.debug(f"    Ollama[стр.{page_num}]: {caption[:80]}")
        return caption

    # ─── Режим text_context ───────────────────────────────────────────────────

    def _caption_text_context(
        self, page_text: str, page_num: int, img_idx: int
    ) -> str:
        """
        Извлекает текстовый контекст вокруг картинки.
        Ищет подписи Figure/Fig/Рис, иначе берёт первые строки страницы.
        """
        lines = [ln.strip() for ln in page_text.split("\n") if ln.strip()]

        fig_pattern = re.compile(
            r'(Fig(?:ure)?\.?\s*\d+|Рис(?:унок)?\.?\s*\d+|Image\s*\d+)',
            re.IGNORECASE,
        )
        fig_lines = [ln for ln in lines if fig_pattern.search(ln)]

        if fig_lines:
            target = fig_lines[min(img_idx, len(fig_lines) - 1)]
            idx = lines.index(target)
            start = max(0, idx - 1)
            end = min(len(lines), idx + self.context_lines)
            context = " ".join(lines[start:end])
            return f"[Страница {page_num}] {context}"

        context = " ".join(lines[:self.context_lines])
        if context:
            return f"[Страница {page_num}, рисунок {img_idx+1}] {context}"
        return ""
