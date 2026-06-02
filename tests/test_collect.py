# health_rag_v6/tests/test_collect.py
# Unit tests for adapters.collect_adapter + services.collect_service + adapters.sse_reader.

from adapters.collect_adapter import collect_local
from adapters.sse_reader import (
    extract_message,
    is_terminal_event,
    parse_sse_lines,
    read_sse_stream,
)
from services.collect_service import collect_articles


class _FakeIngestResult:
    def __init__(self, chunks: int = 3, skipped: bool = False):
        self.chunks_added = chunks
        self.skipped = skipped


class _FakeAgent:
    def __init__(self):
        self.raw_calls: list[dict] = []
        self.pubmed_calls: list[object] = []
        self.wiki_calls: list[object] = []

    def ingest_raw(self, **kwargs):
        self.raw_calls.append(kwargs)
        return _FakeIngestResult(chunks=2)

    def ingest_pubmed(self, art):
        self.pubmed_calls.append(art)
        return _FakeIngestResult(chunks=5)

    def ingest_wikipedia(self, art):
        self.wiki_calls.append(art)
        return _FakeIngestResult(chunks=1)


class _FakeCore:
    def __init__(self, papers):
        self._papers = papers

    def search(self, query, max_results, topic):  # noqa: ARG002
        return self._papers


class _FakePubmedArticle:
    def __init__(self, title):
        self.title = title
        self.topic = None


class _FakePubmed:
    def __init__(self, pmids, articles):
        self._pmids = pmids
        self._articles = {pmid: _FakePubmedArticle(f"Article {pmid}") for pmid in articles}

    def search_pmids(self, query, max_per_query):  # noqa: ARG002
        return self._pmids

    def fetch_article(self, pmid):
        return self._articles.get(pmid)


class _FakeWikiArticle:
    def __init__(self, title):
        self.title = title
        self.topic = None


class _FakeWiki:
    def __init__(self, articles_by_query):
        self._articles = articles_by_query

    def search_and_collect(self, query, lang, limit):  # noqa: ARG002
        return self._articles.get(query, [])


# ──────────────────────────────────────────────────────────────────────────────
# SSE reader unit tests
# ──────────────────────────────────────────────────────────────────────────────


def test_parse_sse_lines_skips_garbage():
    events = list(parse_sse_lines([
        "",
        ":heartbeat",
        "data:",
        "data: not-json",
        'data: {"message": "ok"}',
        "data:    ",
    ]))
    assert events == [{"message": "ok"}]


def test_is_terminal_event_done():
    assert is_terminal_event({"done": True}) is True
    assert is_terminal_event({"status": "finished"}) is True
    assert is_terminal_event({"error": "bad"}) is True
    assert is_terminal_event({"message": "hi"}) is False


def test_extract_message_priority():
    assert extract_message({"message": "m"}) == "m"
    assert extract_message({"text": "t"}) == "t"
    assert extract_message({}) == ""


def test_read_sse_stream_returns_messages_and_stops_on_done(monkeypatch):
    class _FakeResp:
        def __init__(self, lines):
            self._lines = lines

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self, decode_unicode=True):  # noqa: ARG002
            yield from self._lines

    def fake_get(url, stream, timeout):  # noqa: ARG001
        return _FakeResp([
            'data: {"message": "first"}',
            'data: {"text": "second"}',
            'data: {"done": true}',
            'data: {"message": "ignored"}',
        ])

    monkeypatch.setattr("adapters.sse_reader.requests.get", fake_get)
    msgs = read_sse_stream("http://example/stream", timeout=5)
    assert msgs == ["first", "second"]


# ──────────────────────────────────────────────────────────────────────────────
# collect_local
# ──────────────────────────────────────────────────────────────────────────────


def test_collect_local_empty_input_returns_skipped():
    outcome = collect_local(
        topics=[],
        pubmed_queries=[],
        core_queries=[],
        wiki_queries=[],
        max_per_query=5,
        sources=["pubmed"],
        ingestion_agent=_FakeAgent(),
        collectors={"pubmed": _FakePubmed([], [])},
    )
    assert outcome.mode == "skipped"
    assert "Не найдено" in outcome.summary


def test_collect_local_runs_pubmed_and_wikipedia():
    agent = _FakeAgent()
    pubmed = _FakePubmed(pmids=["1", "2"], articles=["1", "2"])
    wiki = _FakeWiki({"acupuncture": [_FakeWikiArticle("Wiki 1"), _FakeWikiArticle("Wiki 2")]})
    progress: list[str] = []

    outcome = collect_local(
        topics=["mito"],
        pubmed_queries=["mitochondria"],
        core_queries=[],
        wiki_queries=[("acupuncture", "en")],
        max_per_query=10,
        sources=["pubmed", "wikipedia"],
        ingestion_agent=agent,
        collectors={"pubmed": pubmed, "wikipedia": wiki},
        progress_fn=progress.append,
    )
    assert outcome.mode == "local"
    assert "Добавлено чанков" in outcome.summary
    assert len(agent.pubmed_calls) == 2
    assert len(agent.wiki_calls) == 2
    assert any("PubMed" in line for line in progress)
    assert any("Wikipedia" in line for line in progress)


def test_collect_local_runs_core_with_dedup():
    agent = _FakeAgent()
    papers = [
        {"text": "abc", "title": "Paper 1", "url": "u1"},
        {"text": "def", "title": "Paper 2", "url": "u2"},
    ]
    outcome = collect_local(
        topics=["mito"],
        pubmed_queries=[],
        core_queries=["bge embedding"],
        wiki_queries=[],
        max_per_query=10,
        sources=["core"],
        ingestion_agent=agent,
        collectors={"core": _FakeCore(papers=papers)},
    )
    assert outcome.mode == "local"
    assert len(agent.raw_calls) == 2


# ──────────────────────────────────────────────────────────────────────────────
# services.collect_service.collect_articles
# ──────────────────────────────────────────────────────────────────────────────


def test_collect_articles_unknown_source_rejected():
    result = collect_articles(
        topics=["mito"],
        sources=["pubmed", "totally-fake-source"],
    )
    assert result["ok"] is False
    assert result["mode"] == "error"
    assert any("unknown_sources" in e for e in result["errors"])


def test_collect_articles_delegates_to_full_collect(monkeypatch):
    captured: dict = {}

    def fake_run(**kwargs):
        captured.update(kwargs)
        return {
            "ok": True,
            "mode": "local",
            "summary": "Сбор завершён. Добавлено чанков: 9",
            "messages": ["mock line"],
            "topics": kwargs.get("topics") or [],
            "sources": kwargs.get("sources") or [],
            "added_chunks": 9,
            "added": 9,
            "errors": [],
        }

    monkeypatch.setattr("services.collect_service.run_full_collect", fake_run)

    result = collect_articles(
        topics=["mito"],
        pubmed_queries=["mitochondria"],
        sources=["pubmed", "wikipedia", "arxiv"],
        main_query="mito query",
        progress_fn=lambda m: None,
    )
    assert result["mode"] == "local"
    assert result["ok"] is True
    assert captured["topics"] == ["mito"]
    assert captured["sources"] == ["pubmed", "wikipedia", "arxiv"]
    assert captured["main_query"] == "mito query"
    assert captured["pubmed_queries"] == ["mitochondria"]


def test_collect_articles_merges_core_queries_into_main_query(monkeypatch):
    captured: dict = {}

    def fake_run(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "mode": "local", "summary": "ok", "messages": [], "errors": [], "added_chunks": 0}

    monkeypatch.setattr("services.collect_service.run_full_collect", fake_run)

    collect_articles(
        topics=["mito"],
        core_queries=["bge embedding"],
        sources=["core"],
    )
    assert captured["main_query"] == "bge embedding"
