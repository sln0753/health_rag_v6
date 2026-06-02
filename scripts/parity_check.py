# health_rag_v6/scripts/parity_check.py
# Compare v5.1 legacy server vs v5.1 modular server on a golden set of questions.

"""
scripts.parity_check
====================

End-to-end parity harness for the v5.1 cutover. Sends the same set of
questions to two HTTP endpoints (legacy v5 on :8051 and modular v6 on
:8006 by default) and reports differences across a small set of
auditable metrics:

- ``answer_present`` — both servers returned a non-empty answer.
- ``citations_diff`` — symmetric diff of ``[N]`` markers in the answers.
- ``intent_match`` — both planners recognised the same top-level intent
  (e.g. ``query_rag`` was the first tool called).

The harness is deliberately tolerant: the modular server has a
sufficiency gate and citation guard that the legacy server lacks, so we
expect some legacy answers to surface guard-refusals here. The output
helps decide whether the divergence is acceptable for cutover.

Usage::

    cd health_rag_v6
    python -m scripts.parity_check tests/golden/golden_rag.yaml \\
        --legacy http://localhost:8051 \\
        --modular http://localhost:8006 \\
        --report parity_report.json

The pure comparison helpers (``compare_answers``, ``aggregate_report``)
are unit-tested without network in :mod:`tests.test_parity_check`.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bootstrap  # noqa: F401, E402

from bot.v6_client import V6Client  # noqa: E402
from services.validation_service import build_citation_diff  # noqa: E402


@dataclass
class ParityItem:
    """One golden question with expected metadata."""

    id: str
    question: str
    expected_intent: str = "query_rag"
    expected_citations: list[int] = field(default_factory=list)
    notes: str = ""


@dataclass
class ParityRow:
    """Result of one parity comparison."""

    id: str
    question: str
    legacy_answer: str
    modular_answer: str
    legacy_intent: str
    modular_intent: str
    citations_diff: dict[str, Any]
    intent_match: bool
    answer_present: bool
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "legacy_intent": self.legacy_intent,
            "modular_intent": self.modular_intent,
            "intent_match": self.intent_match,
            "answer_present": self.answer_present,
            "citations_diff": self.citations_diff,
            "legacy_answer_preview": self.legacy_answer[:200],
            "modular_answer_preview": self.modular_answer[:200],
            "notes": self.notes,
        }


# ──────────────────────────────────────────────────────────────────────────────
# Pure functions (testable without network)
# ──────────────────────────────────────────────────────────────────────────────


def load_golden(path: str | Path) -> list[ParityItem]:
    """Parse a YAML golden set into :class:`ParityItem` records."""
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        return load_golden_from_json(path)

    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return _items_from_raw(raw)


def load_golden_from_json(path: str | Path) -> list[ParityItem]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return _items_from_raw(raw)


def _items_from_raw(raw: Any) -> list[ParityItem]:
    items_raw = raw if isinstance(raw, list) else raw.get("items", [])
    items: list[ParityItem] = []
    for r in items_raw or []:
        if not isinstance(r, dict):
            continue
        item_id = str(r.get("id") or "").strip()
        question = str(r.get("question") or "").strip()
        if not item_id or not question:
            continue
        items.append(
            ParityItem(
                id=item_id,
                question=question,
                expected_intent=str(r.get("expected_intent") or "query_rag"),
                expected_citations=[int(n) for n in (r.get("expected_citations") or [])],
                notes=str(r.get("notes") or ""),
            )
        )
    return items


def compare_answers(
    item: ParityItem,
    *,
    legacy_payload: dict[str, Any],
    modular_payload: dict[str, Any],
) -> ParityRow:
    """Compare a pair of server payloads for one golden item."""
    legacy_answer = _extract_answer(legacy_payload)
    modular_answer = _extract_answer(modular_payload)
    legacy_intent = _extract_intent(legacy_payload)
    modular_intent = _extract_intent(modular_payload)
    diff = build_citation_diff(legacy_answer, modular_answer).to_dict()
    answer_present = bool(legacy_answer.strip()) and bool(modular_answer.strip())
    intent_match = bool(legacy_intent) and (legacy_intent == modular_intent)
    return ParityRow(
        id=item.id,
        question=item.question,
        legacy_answer=legacy_answer,
        modular_answer=modular_answer,
        legacy_intent=legacy_intent,
        modular_intent=modular_intent,
        citations_diff=diff,
        intent_match=intent_match,
        answer_present=answer_present,
        notes=item.notes,
    )


def aggregate_report(rows: Iterable[ParityRow]) -> dict[str, Any]:
    """Aggregate parity rows into a summary block."""
    rows = list(rows)
    total = len(rows)
    if total == 0:
        return {
            "total": 0,
            "answers_present_pct": 0.0,
            "intent_match_pct": 0.0,
            "clean_citation_pct": 0.0,
            "rows": [],
        }
    answers = sum(1 for r in rows if r.answer_present)
    intent = sum(1 for r in rows if r.intent_match)
    clean_cite = sum(1 for r in rows if r.citations_diff.get("is_clean"))
    return {
        "total": total,
        "answers_present_pct": round(100.0 * answers / total, 1),
        "intent_match_pct": round(100.0 * intent / total, 1),
        "clean_citation_pct": round(100.0 * clean_cite / total, 1),
        "rows": [row.to_dict() for row in rows],
    }


def _extract_answer(payload: dict[str, Any]) -> str:
    """Best-effort answer extraction from heterogeneous server payloads."""
    for key in ("answer", "text", "content", "result"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val
    # /api/chat v6 wraps the answer in a body dict.
    if isinstance(payload.get("body"), dict):
        return _extract_answer(payload["body"])
    return ""


def _extract_intent(payload: dict[str, Any]) -> str:
    """Best-effort intent extraction (first tool call name)."""
    for key in ("intent", "mode"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    steps = payload.get("steps") or []
    for step in steps:
        if isinstance(step, dict):
            calls = step.get("tool_calls") or []
            if calls:
                first = calls[0]
                if isinstance(first, dict):
                    return str(first.get("function", {}).get("name") or first.get("name") or "")
                if isinstance(first, str):
                    return first
    return ""


# ──────────────────────────────────────────────────────────────────────────────
# Runner (network)
# ──────────────────────────────────────────────────────────────────────────────


def run_parity(
    items: list[ParityItem],
    *,
    legacy_url: str,
    modular_url: str,
    timeout: int = 600,
    chat_fn: Callable[[V6Client, str], dict[str, Any]] | None = None,
) -> list[ParityRow]:
    """Run parity comparison over ``items`` against two live servers."""
    legacy = V6Client(base_url=legacy_url, stream_timeout=timeout)
    modular = V6Client(base_url=modular_url, stream_timeout=timeout)
    call = chat_fn or (lambda c, q: c.chat_once(q, timeout=timeout))
    rows: list[ParityRow] = []
    for item in items:
        try:
            legacy_payload = call(legacy, item.question)
        except Exception as exc:
            legacy_payload = {"error": str(exc)}
        try:
            modular_payload = call(modular, item.question)
        except Exception as exc:
            modular_payload = {"error": str(exc)}
        rows.append(
            compare_answers(
                item,
                legacy_payload=legacy_payload,
                modular_payload=modular_payload,
            )
        )
    return rows


# ──────────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("golden_file", help="Path to golden_rag.yaml (or .json)")
    parser.add_argument("--legacy", default="http://localhost:8051")
    parser.add_argument("--modular", default="http://localhost:8006")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--report", default="", help="Optional JSON output path")
    args = parser.parse_args(argv)

    items = load_golden(args.golden_file)
    if not items:
        print(f"No golden items in {args.golden_file}", file=sys.stderr)
        return 2

    rows = run_parity(
        items,
        legacy_url=args.legacy,
        modular_url=args.modular,
        timeout=args.timeout,
    )
    report = aggregate_report(rows)
    if args.report:
        Path(args.report).write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print(json.dumps(
        {k: v for k, v in report.items() if k != "rows"},
        ensure_ascii=False,
        indent=2,
    ))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
