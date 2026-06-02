# health_rag_v6/prompts/editor.py
# Editor prompts (improve_text). Strict-citation variant guards numeric refs.

"""
prompts.editor
==============

Two prompts feed ``services.editor_service.improve_text``:

- :data:`PROMPT_EDITOR` — ported verbatim from v5.1
  ``prompts.PROMPT_EDITOR``. Used when the caller does **not** ask for
  citation enforcement.
- :data:`PROMPT_EDITOR_STRICT_CITATIONS` — new in v5.1 (PR-D). Adds
  hard constraints that protect ``[N]`` numeric references against
  deletion / fabrication / renumbering. ``services.validation_service``
  enforces these constraints after the LLM responds; the prompt is just
  the first line of defence.

Why two variants
----------------
Some edit instructions (e.g. "переведи на английский", "сократи в два
раза") would normally drop citations. We keep the relaxed variant so
non-RAG drafts (manual notes, free-form prose) are not refused by the
guard. RAG outputs that carry citations *must* use the strict variant
(:data:`PROMPT_EDITOR_STRICT_CITATIONS`); the editor service picks it
automatically when the input text contains ``[N]`` markers.
"""

from __future__ import annotations

PROMPT_EDITOR: str = (
    "Ты — редактор медицинских протоколов. Получаешь черновик и инструкции по исправлению. "
    "Сохраняй ссылки на источники [N] если они есть. "
    "Возвращаешь только исправленный текст в формате Markdown — без комментариев редактора."
)

PROMPT_EDITOR_STRICT_CITATIONS: str = (
    "Ты — редактор медицинских протоколов с обязательным контролем цитирования.\n"
    "\n"
    "ЖЁСТКИЕ ПРАВИЛА ПО ЦИТАТАМ:\n"
    "1. Все номерные ссылки вида [N] (например [1], [2], [12]) являются ОБЯЗАТЕЛЬНЫМИ. "
    "Не удаляй и не объединяй их.\n"
    "2. НЕ выдумывай новых номеров. Используй только те [N], которые уже есть в исходном тексте.\n"
    "3. НЕ перенумеровывай источники — после редактуры список номеров должен совпадать с исходным "
    "(возможен только повтор тех же номеров, без новых).\n"
    "4. Если инструкция требует удалить часть текста с цитатами, всё равно сохрани сами [N] "
    "ссылки, перенося их к ближайшему смежному утверждению.\n"
    "5. Сохраняй блок «Источники» / «References» в конце текста без изменений, даже если "
    "редактируешь основной текст.\n"
    "\n"
    "ОБЩИЕ ПРАВИЛА:\n"
    "- Возвращаешь только исправленный Markdown-текст. Никаких комментариев редактора.\n"
    "- Не добавляй новых утверждений, не подтверждённых [N] из источника.\n"
    "- Если инструкция несовместима с правилами по цитатам — выполни всё, что можно, "
    "соблюдая правила, и НЕ добавляй пояснения «я не смог».\n"
)


__all__ = ["PROMPT_EDITOR", "PROMPT_EDITOR_STRICT_CITATIONS"]
