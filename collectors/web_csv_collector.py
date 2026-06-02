# health_knowledge_system/collectors/web_csv_collector.py
# Parse CSV exports with web article links (title, url, …) for bulk RAG ingest.

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass
class WebCsvRow:
    """One row from a title/url CSV export."""

    title: str
    url: str
    region: str = ""
    year: str = ""


def parse_web_url_csv(path: str | Path) -> list[WebCsvRow]:
    """
    Parse CSV with at least a ``url`` column (case-insensitive).
    Optional: title, region, year.
    """
    csv_path = Path(path).expanduser()
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV not found: {csv_path}")

    rows: list[WebCsvRow] = []
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError("CSV пуст или без заголовка")
        fields = {f.lower().strip(): f for f in reader.fieldnames}
        url_key = fields.get("url")
        if not url_key:
            raise ValueError("Ожидается колонка url (ваш формат: title, url, region, year)")
        title_key = fields.get("title") or fields.get("name")
        region_key = fields.get("region")
        year_key = fields.get("year")

        for raw in reader:
            url = (raw.get(url_key) or "").strip()
            if not url.lower().startswith(("http://", "https://")):
                continue
            title = (raw.get(title_key) or "").strip() if title_key else ""
            if not title:
                title = url[:80]
            rows.append(
                WebCsvRow(
                    title=title,
                    url=url,
                    region=(raw.get(region_key) or "").strip() if region_key else "",
                    year=(raw.get(year_key) or "").strip() if year_key else "",
                )
            )
    return rows
