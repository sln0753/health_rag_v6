# health_knowledge_system/collectors/pubmed_csv_collector.py
# Import PubMed article lists exported as CSV (PubMed → Send to → Citation manager).

from __future__ import annotations

import csv
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import requests
from loguru import logger

from collectors.failure_logger import log_failure
from collectors.pubmed_collector import PubMedArticle, PubMedCollector

PMC_FULLTEXT_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
_PMC_RE = re.compile(r"^PMC\d+$", re.I)


@dataclass
class PubMedCsvRow:
    """One row from a PubMed CSV export."""

    pmid: str
    title: str
    authors: str
    citation: str
    first_author: str
    journal: str
    year: str
    create_date: str
    pmcid: str
    nihms_id: str
    doi: str
    url: str = field(default="")

    def __post_init__(self) -> None:
        if not self.url and self.pmid:
            self.url = f"https://pubmed.ncbi.nlm.nih.gov/{self.pmid}/"


def normalize_pmcid(raw: str) -> str:
    """Return ``PMC12345`` or empty string."""
    value = (raw or "").strip()
    if not value:
        return ""
    if value.upper().startswith("PMC"):
        return "PMC" + value[3:].strip()
    if value.isdigit():
        return f"PMC{value}"
    return value


def parse_pubmed_csv(path: str | Path) -> list[PubMedCsvRow]:
    """Parse PubMed CSV export (PMID, Title, Authors, …)."""
    csv_path = Path(path).expanduser()
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV not found: {csv_path}")

    rows: list[PubMedCsvRow] = []
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames or "PMID" not in reader.fieldnames:
            raise ValueError("Expected PubMed CSV with PMID column")
        for raw in reader:
            pmid = (raw.get("PMID") or "").strip().strip('"')
            if not pmid or not pmid.isdigit():
                continue
            rows.append(
                PubMedCsvRow(
                    pmid=pmid,
                    title=(raw.get("Title") or "").strip(),
                    authors=(raw.get("Authors") or "").strip(),
                    citation=(raw.get("Citation") or "").strip(),
                    first_author=(raw.get("First Author") or "").strip(),
                    journal=(raw.get("Journal/Book") or "").strip(),
                    year=(raw.get("Publication Year") or "").strip(),
                    create_date=(raw.get("Create Date") or "").strip(),
                    pmcid=normalize_pmcid(raw.get("PMCID") or ""),
                    nihms_id=(raw.get("NIHMS ID") or "").strip(),
                    doi=(raw.get("DOI") or "").strip(),
                )
            )
    logger.info(f"PubMed CSV: {len(rows)} rows from {csv_path.name}")
    return rows


def _xml_body_text(xml_text: str) -> str:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return ""
    parts = [t.strip() for t in root.itertext() if t and t.strip()]
    return "\n".join(parts).strip()


class PubMedCsvCollector:
    """
    Load articles listed in a PubMed CSV export.

    For each PMID: fetch abstract via NCBI efetch; optionally append Europe PMC
    full text when PMCID is present and open access.
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        delay: float = 0.4,
        fetch_pmc_fulltext: bool = True,
        min_text_len: int = 80,
        session: Optional[requests.Session] = None,
        pubmed_factory: Callable[..., PubMedCollector] | None = None,
    ) -> None:
        key = api_key or os.getenv("NCBI_API_KEY") or os.getenv("PUBMED_API_KEY")
        self.pubmed = (pubmed_factory or PubMedCollector)(
            delay=delay,
            api_key=key or None,
        )
        self.delay = delay
        self.fetch_pmc_fulltext = fetch_pmc_fulltext
        self.min_text_len = min_text_len
        self.session = session or requests.Session()
        self.session.headers.setdefault(
            "User-Agent",
            "HealthKnowledgeBot/1.0 (PubMed CSV import)",
        )

    def fetch_pmc_fulltext(self, pmcid: str) -> str:
        pid = normalize_pmcid(pmcid)
        if not pid or not _PMC_RE.match(pid):
            return ""
        url = PMC_FULLTEXT_URL.format(pmcid=pid)
        try:
            resp = self.session.get(url, timeout=45)
            if resp.status_code != 200:
                return ""
            text = _xml_body_text(resp.text)
            if len(text) < self.min_text_len:
                return ""
            return text
        except Exception as exc:
            logger.debug(f"PMC fulltext {pid}: {exc}")
            return ""

    def build_record(
        self,
        row: PubMedCsvRow,
        *,
        topic: str = "",
        article: Optional[PubMedArticle] = None,
        pmc_text: str = "",
    ) -> Optional[dict]:
        title = (article.title if article else "") or row.title
        authors = ", ".join(article.authors[:5]) if article else row.authors
        if article and len(article.authors) > 5:
            authors += " et al."
        journal = (article.journal if article else "") or row.journal
        year = (article.year if article else "") or row.year
        abstract = (article.abstract if article else "").strip()
        pmid = row.pmid

        body_parts = [
            f"Title: {title}",
            f"Authors: {authors}",
            f"Journal: {journal} ({year})",
            f"PMID: {pmid}",
        ]
        if row.doi:
            body_parts.append(f"DOI: {row.doi}")
        if row.pmcid:
            body_parts.append(f"PMCID: {row.pmcid}")

        has_fulltext = False
        if pmc_text:
            body_parts.append(f"\nFull text (PMC):\n{pmc_text}")
            has_fulltext = True
        elif abstract:
            body_parts.append(f"\nAbstract:\n{abstract}")
        else:
            return None

        text = "\n".join(body_parts).strip()
        if len(text) < self.min_text_len:
            return None

        return {
            "text": text,
            "title": title,
            "url": row.url,
            "topic": topic,
            "extra": {
                "pmid": pmid,
                "pmcid": row.pmcid,
                "doi": row.doi,
                "year": year,
                "journal": journal,
                "has_fulltext": str(has_fulltext),
                "source": "pubmed_csv",
            },
        }

    def fetch_row(
        self,
        row: PubMedCsvRow,
        *,
        topic: str = "",
    ) -> Optional[dict]:
        article = self.pubmed.fetch_article(row.pmid)
        time.sleep(self.delay)

        pmc_text = ""
        if self.fetch_pmc_fulltext and row.pmcid:
            pmc_text = self.fetch_pmc_fulltext(row.pmcid)
            if pmc_text:
                time.sleep(self.delay)

        record = self.build_record(row, topic=topic, article=article, pmc_text=pmc_text)
        if record:
            return record

        if not article:
            log_failure(
                source_type="pubmed_csv",
                url=row.url,
                name=row.title[:120],
                reason="efetch failed",
                topic=topic,
            )
        else:
            log_failure(
                source_type="pubmed_csv",
                url=row.url,
                name=row.title[:120],
                reason="no abstract and no PMC full text",
                topic=topic,
            )
        return None

    def collect_csv(
        self,
        path: str | Path,
        *,
        topic: str = "",
        progress_fn: Callable[[str], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> list[dict]:
        rows = parse_pubmed_csv(path)
        out: list[dict] = []
        total = len(rows)
        for i, row in enumerate(rows, 1):
            if should_stop and should_stop():
                break
            label = row.title[:55] or row.pmid
            if progress_fn:
                progress_fn(f"[{i}/{total}] PMID {row.pmid}: {label}")
            rec = self.fetch_row(row, topic=topic)
            if rec:
                out.append(rec)
                logger.success(f"  + [{i}/{total}] {label}")
            else:
                logger.warning(f"  − [{i}/{total}] {label}")
        return out
