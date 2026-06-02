# health_rag_v6/services/topics_service.py
# Topic list DTO for /api/topics and list_topics tool.

from adapters import topics_adapter


def list_topics() -> dict:
    topics, paths = topics_adapter.list_topics_raw()
    result: dict = {
        "topics": topics,
        "count": len(topics),
        "catalog_paths": paths,
    }
    if not paths:
        result["warning"] = "custom_topics.json не найден"
    return result
