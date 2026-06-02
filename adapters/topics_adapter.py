# health_rag_v6/adapters/topics_adapter.py
# Read-only topic catalog from shared custom_topics.json paths.

from adapters import status_adapter


def list_topics_raw() -> tuple[list[dict[str, str]], list[str]]:
    """Returns (topics, catalog_paths)."""
    catalog = status_adapter.load_topics_catalog()
    paths = [str(p) for p in status_adapter.topics_catalog_paths()]
    topics = [
        {
            "key": key,
            "name_ru": meta.get("name_ru", meta.get("name", key)),
        }
        for key, meta in sorted(catalog.items())
    ]
    return topics, paths
