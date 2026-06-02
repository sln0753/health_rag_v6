# health_rag_v6/tests/test_web_csv_collector.py
# Tests for web URL CSV parser.

from pathlib import Path

from collectors.web_csv_collector import parse_web_url_csv

FIXTURE = Path(__file__).resolve().parents[2] / "health_rag_v6" / "tests" / "fixtures" / "web_urls_sample.csv"


def test_parse_web_url_csv_sample(tmp_path):
    p = tmp_path / "urls.csv"
    p.write_text(
        "title,url,region,year\n"
        "Test article,https://example.com/a,Russia,2024\n"
        "No url row,,,\n",
        encoding="utf-8",
    )
    rows = parse_web_url_csv(p)
    assert len(rows) == 1
    assert rows[0].url == "https://example.com/a"
    assert rows[0].title == "Test article"
    assert rows[0].year == "2024"
