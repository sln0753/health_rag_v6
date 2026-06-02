# health_rag_v6/tests/test_pubmed_csv_collector.py
# Unit tests for PubMed CSV import parser.

from __future__ import annotations

from pathlib import Path

import pytest

from collectors.pubmed_csv_collector import (
    PubMedCsvCollector,
    normalize_pmcid,
    parse_pubmed_csv,
)

FIXTURE = Path(__file__).parent / "fixtures" / "pubmed_export_sample.csv"


def test_normalize_pmcid():
    assert normalize_pmcid("PMC11812118") == "PMC11812118"
    assert normalize_pmcid("11812118") == "PMC11812118"
    assert normalize_pmcid("") == ""


def test_parse_pubmed_csv_sample():
    rows = parse_pubmed_csv(FIXTURE)
    assert len(rows) == 3
    assert rows[0].pmid == "39743381"
    assert "Global consensus" in rows[0].title
    assert rows[0].pmcid == "PMC11812118"
    assert rows[0].doi == "10.1016/j.jnha.2024.100401"
    assert rows[0].url == "https://pubmed.ncbi.nlm.nih.gov/39743381/"


def test_parse_missing_file():
    with pytest.raises(FileNotFoundError):
        parse_pubmed_csv("/no/such/file.csv")


def test_build_record_with_abstract():
    rows = parse_pubmed_csv(FIXTURE)
    from collectors.pubmed_collector import PubMedArticle

    article = PubMedArticle(
        pmid=rows[0].pmid,
        title=rows[0].title,
        abstract="Sample abstract text for testing purposes.",
        authors=["Izquierdo M"],
        year="2025",
        journal="J Nutr Health Aging",
        url=rows[0].url,
    )
    collector = PubMedCsvCollector(fetch_pmc_fulltext=False, delay=0)
    rec = collector.build_record(rows[0], article=article, pmc_text="")
    assert rec is not None
    assert "Sample abstract" in rec["text"]
    assert rec["extra"]["has_fulltext"] == "False"


def test_build_record_with_pmc_fulltext():
    rows = parse_pubmed_csv(FIXTURE)
    from collectors.pubmed_collector import PubMedArticle

    article = PubMedArticle(
        pmid=rows[0].pmid,
        title=rows[0].title,
        abstract="Short abstract.",
        authors=["A Author"],
        year="2025",
        journal="Journal",
        url=rows[0].url,
    )
    collector = PubMedCsvCollector(fetch_pmc_fulltext=False, delay=0)
    pmc = "Introduction\n\nThis is open access full text body with enough characters."
    rec = collector.build_record(rows[0], article=article, pmc_text=pmc)
    assert rec is not None
    assert "Full text (PMC)" in rec["text"]
    assert rec["extra"]["has_fulltext"] == "True"
