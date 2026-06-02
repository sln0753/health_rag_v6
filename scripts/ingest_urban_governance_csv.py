# health_rag_v6/scripts/ingest_urban_governance_csv.py
# Ingestion script: loads AI urban governance articles from CSV into ChromaDB.
# Usage: cd health_rag_v6 && python scripts/ingest_urban_governance_csv.py [--topic ai_urban_governance] [--no-toc] [--dry-run]

"""
Загружает CSV со статьями по AI urban governance в RAG-базу через
существующий web_csv_service.ingest_web_csv().

Ожидаемый формат CSV: title, url, region, year
Источник: data/ingest_staging/ai_urban_governance_articles_complete.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# ── Bootstrap: добавляем shared root + v6 root в sys.path ─────────────────────
V6_DIR = Path(__file__).resolve().parents[1]          # health_rag_v6/
sys.path.insert(0, str(V6_DIR))
import bootstrap  # noqa: F401  (добавляет shared root = health_knowledge_system/)
# ──────────────────────────────────────────────────────────────────────────────

DEFAULT_CSV = (
    V6_DIR.parent / "data" / "ingest_staging" / "ai_urban_governance_articles_complete.csv"
)
DEFAULT_TOPIC = "ai_urban_governance"


def _progress(msg: str) -> None:
    print(msg, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ingest AI urban governance articles CSV into ChromaDB"
    )
    parser.add_argument(
        "--csv",
        default=str(DEFAULT_CSV),
        help=f"Путь к CSV-файлу (default: {DEFAULT_CSV})",
    )
    parser.add_argument(
        "--topic",
        default=DEFAULT_TOPIC,
        help=f"Тема для ChromaDB (default: {DEFAULT_TOPIC})",
    )
    parser.add_argument(
        "--no-toc",
        dest="extract_toc",
        action="store_false",
        default=True,
        help="Отключить извлечение оглавления (быстрее, но менее полно)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Только предпросмотр CSV, без загрузки в базу",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.exists():
        print(f"❌ CSV-файл не найден: {csv_path}", file=sys.stderr)
        print(
            "   Поместите файл в: data/ingest_staging/ai_urban_governance_articles_complete.csv",
            file=sys.stderr,
        )
        return 1

    # ── Dry-run: только предпросмотр ──────────────────────────────────────────
    if args.dry_run:
        from services.web_csv_service import preview_web_csv

        result = preview_web_csv(str(csv_path))
        if not result.get("ok"):
            print(f"❌ {result.get('summary', 'Ошибка')}", file=sys.stderr)
            return 1

        print(f"\n📋 CSV: {csv_path.name}")
        print(f"   Всего URL: {result['total']}")
        print(f"   Тема:      {args.topic}")
        print("\n   Первые строки:")
        for row in result.get("sample", []):
            year = f" ({row['year']})" if row.get("year") else ""
            region = f" [{row['region']}]" if row.get("region") else ""
            print(f"   • {row['title'][:70]}{year}{region}")
            print(f"     {row['url'][:90]}")
        print(
            "\n   Запустите без --dry-run для загрузки в базу."
        )
        return 0

    # ── Реальная загрузка ─────────────────────────────────────────────────────
    from services.web_csv_service import ingest_web_csv

    print(f"\n🚀 Начало загрузки: {csv_path.name}")
    print(f"   Тема:        {args.topic}")
    print(f"   Extract TOC: {args.extract_toc}")
    print("-" * 60)

    result = ingest_web_csv(
        file_path=str(csv_path),
        topic=args.topic,
        extract_toc=args.extract_toc,
        progress_fn=_progress,
    )

    print("-" * 60)
    if result.get("ok"):
        print(f"\n✅ {result['summary']}")
    else:
        print(f"\n⚠️  {result['summary']}")

    if result.get("errors"):
        print(f"\nОшибки ({len(result['errors'])}):")
        for err in result["errors"][:10]:
            print(f"  • {err}")
        if len(result["errors"]) > 10:
            print(f"  … ещё {len(result['errors']) - 10} ошибок")

    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
