# health_rag_v6/tests/test_perplexity_source_service.py
# Unit tests for Perplexity → custom_topics source mapping.

from services.perplexity_source_service import (
    PERPLEXITY_MAX_RESULTS,
    append_sources_via_perplexity,
    build_search_queries,
    plan_topic_via_perplexity,
    search_sources_for_topic,
    url_hit_to_source,
)


def test_url_hit_youtube():
    src = url_hit_to_source(
        "https://www.youtube.com/watch?v=abc123",
        "Demo video",
    )
    assert src["type"] == "youtube"
    assert src["max_videos"] == 1


def test_url_hit_pubmed_pmid():
    src = url_hit_to_source(
        "https://pubmed.ncbi.nlm.nih.gov/40023438/",
        "Mitochondria paper",
    )
    assert src["type"] == "pubmed"
    assert src["query"] == "40023438"


def test_url_hit_generic_web():
    src = url_hit_to_source("https://example.org/paper", "Paper")
    assert src["type"] == "web"
    assert src["url"].startswith("https://")


def test_build_search_queries_includes_subtopics_and_domains():
    queries = build_search_queries(
        "mitochondria aging",
        topic_name="Митохондрии",
        max_queries=5,
    )
    assert len(queries) == 5
    assert any("site:pubmed.ncbi.nlm.nih.gov" in q for q in queries)
    assert any("systematic review" in q for q in queries)


def test_search_sources_multi_query_dedupes_urls():
    calls: list[str] = []

    def fake_search(query, max_results=10, **kwargs):
        calls.append(query)
        if "site:pubmed" in query:
            return [
                {
                    "title": "Dup paper",
                    "url": "https://pubmed.ncbi.nlm.nih.gov/22399429/",
                },
            ]
        return [
            {
                "title": "Mitochondria in aging",
                "url": "https://pubmed.ncbi.nlm.nih.gov/22399429/",
            },
            {
                "title": "Review site",
                "url": "https://example.org/review",
            },
        ]

    sources = search_sources_for_topic(
        "mitochondria aging",
        topic_name="Митохондрии",
        max_results=PERPLEXITY_MAX_RESULTS,
        max_queries=3,
        include_query_sources=False,
        search_fn=fake_search,
    )
    urls = [s.get("url") for s in sources if s.get("url")]
    assert len(urls) == len(set(urls))
    assert len(calls) == 3
    assert len(sources) == 2


def test_search_sources_maps_hits_and_query_batch():
    def fake_search(query, max_results=10, **kwargs):
        assert "mitochondria" in query.lower()
        return [
            {
                "title": "Mitochondria in aging",
                "url": "https://pubmed.ncbi.nlm.nih.gov/22399429/",
            },
            {
                "title": "Review site",
                "url": "https://example.org/review",
            },
        ]

    sources = search_sources_for_topic(
        "mitochondria aging",
        topic_name="Митохондрии",
        max_results=5,
        max_queries=1,
        include_query_sources=True,
        search_fn=fake_search,
    )
    types = {s["type"] for s in sources}
    assert "pubmed" in types
    assert "web" in types
    assert "core" in types
    assert len(sources) >= 4


def test_append_sources_skips_query_batch():
    def fake_search(query, max_results=10, **kwargs):
        return [{"title": "Site", "url": "https://example.org/a"}]

    sources = append_sources_via_perplexity(
        "mito",
        "Митохондрии",
        "oxidative stress",
        search_fn=fake_search,
    )
    assert all(s.get("type") in ("web", "youtube", "pubmed") for s in sources)
    assert not any(s.get("type") == "core" for s in sources)


def test_plan_topic_via_perplexity_shape():
    def fake_search(query, max_results=10, **kwargs):
        return [{"title": "T", "url": "https://example.org/x"}]

    plan = plan_topic_via_perplexity(
        "longevity",
        "human longevity interventions",
        search_fn=fake_search,
    )
    assert plan["key"] == "longevity"
    assert plan["sources"]
    assert plan["emoji"] == "🔍"
