# health_rag_v6/adapters/graph_adapter.py
# Lazy-loaded adapter over collectors/graph_* and knowledge_base/knowledge_graph.

"""
adapters.graph_adapter
======================

Thin facade over the shared knowledge-graph stack:

- :class:`collectors.graph_store.GraphStore` — NetworkX-backed triple store.
- :class:`collectors.graph_builder.GraphBuilder` — entity/relation
  extractor that reads ChromaDB.
- :class:`collectors.graph_extractor.SchemaGenerator` — LLM-driven
  entity-schema generator.
- :class:`collectors.hypergraph_builder.HyperGraphBuilder` — hyperedge
  store across topics.

The adapter exposes a stable, narrow surface that the v6 services and
routers can call without knowing the shared module names. All imports
are lazy so the rest of v6 still works on machines that never installed
the graph optional deps.
"""

from __future__ import annotations

import threading
from typing import Any

import bootstrap  # noqa: F401


_LOCK = threading.RLock()
_RETRIEVER = None  # cached GraphRetriever singleton


def _load_store() -> Any | None:
    try:
        from collectors.graph_store import GraphStore  # type: ignore[import-not-found]
    except ImportError:
        return None
    store = GraphStore()
    try:
        store.load()
    except Exception:
        pass
    return store


def _load_hyper() -> Any | None:
    try:
        from collectors.hypergraph_builder import HyperGraphBuilder  # type: ignore[import-not-found]
    except ImportError:
        return None
    hgb = HyperGraphBuilder()
    try:
        hgb.load()
    except Exception:
        pass
    return hgb


def graph_stats() -> dict[str, Any]:
    """Return stats payload identical to legacy ``/api/graph/stats``."""
    store = _load_store()
    hyper = _load_hyper()
    payload: dict[str, Any] = {
        "nodes": 0,
        "edges": 0,
        "communities": 0,
        "density": 0.0,
        "node_types": {},
        "hyperedges": 0,
        "hyper_chunks": 0,
        "cross_topic_edges": 0,
    }
    if store is None:
        payload["error"] = "graph_store_missing"
        return payload
    try:
        s = store.stats()
        payload.update(
            {
                "nodes": s.get("nodes", 0),
                "edges": s.get("edges", 0),
                "communities": s.get("communities", 0),
                "density": s.get("density", 0.0),
                "node_types": s.get("node_types", {}),
            }
        )
    except Exception as exc:
        payload["error"] = str(exc)
    if hyper is not None:
        try:
            hs = hyper.stats()
            payload["hyperedges"] = hs.get("total_edges", 0)
            payload["hyper_chunks"] = hs.get("total_chunks", 0)
            payload["cross_topic_edges"] = hs.get("cross_topic_edges", 0)
        except Exception:
            pass
    return payload


def graph_data(*, max_nodes: int = 80) -> dict[str, Any]:
    """Return D3-friendly nodes/edges payload for the monitor tab."""
    store = _load_store()
    if store is None:
        return {"nodes": [], "edges": [], "stats": {}, "error": "graph_store_missing"}
    g = store.graph
    if g.number_of_nodes() == 0:
        return {"nodes": [], "edges": [], "stats": {}}
    degrees = dict(g.degree())
    top_nodes = sorted(degrees, key=degrees.get, reverse=True)[:max_nodes]
    top_set = set(top_nodes)
    nodes_out = []
    for node in top_nodes:
        data = g.nodes[node]
        community = -1
        try:
            community = store.get_community_of(node) or 0
        except Exception:
            community = 0
        nodes_out.append(
            {
                "id": node,
                "label": data.get("label", node),
                "type": data.get("type", "OTHER"),
                "community": community,
                "degree": degrees[node],
                "chunk_count": len(data.get("chunk_ids", [])),
                "topics": list(data.get("topics", [])),
                "description": (data.get("description") or "")[:100],
            }
        )
    edges_out = []
    seen: set = set()
    for src, tgt, data in g.edges(data=True):
        if src in top_set and tgt in top_set:
            key = (src, tgt)
            if key in seen:
                continue
            seen.add(key)
            edges_out.append(
                {
                    "source": src,
                    "target": tgt,
                    "relation": data.get("relation", ""),
                    "weight": round(data.get("weight", 0.5), 2),
                }
            )
    return {
        "nodes": nodes_out,
        "edges": edges_out,
        "stats": {
            "total_nodes": g.number_of_nodes(),
            "total_edges": g.number_of_edges(),
            "shown_nodes": len(nodes_out),
            "shown_edges": len(edges_out),
        },
    }


def list_entities(
    *,
    type: str = "",
    search: str = "",
    limit: int = 300,
) -> dict[str, Any]:
    """Filtered list of entities for the monitor 'entities' subtab."""
    store = _load_store()
    if store is None:
        return {"entities": [], "total": 0, "types": [], "error": "graph_store_missing"}
    if store.graph.number_of_nodes() == 0:
        return {"entities": [], "total": 0, "types": []}
    entities: list[dict[str, Any]] = []
    type_counts: dict[str, int] = {}
    type_norm = (type or "").upper().strip()
    search_norm = (search or "").lower().strip()
    for node, data in store.graph.nodes(data=True):
        etype = data.get("type", "OTHER")
        label = data.get("label", node)
        type_counts[etype] = type_counts.get(etype, 0) + 1
        if type_norm and etype != type_norm:
            continue
        if search_norm and search_norm not in label.lower():
            continue
        community = -1
        if hasattr(store, "get_community_of"):
            try:
                community = store.get_community_of(node)
            except Exception:
                community = -1
        entities.append(
            {
                "name": label,
                "type": etype,
                "description": (data.get("description") or "")[:120],
                "chunk_count": len(data.get("chunk_ids", [])),
                "topics": list(data.get("topics", [])),
                "community": community,
                "degree": store.graph.degree(node),
            }
        )
    entities.sort(key=lambda x: x["degree"], reverse=True)
    return {
        "entities": entities[:limit],
        "total": len(entities),
        "types": sorted(type_counts.items(), key=lambda x: -x[1]),
    }


def list_schemas() -> dict[str, Any]:
    """Return the list of generated entity schemas."""
    try:
        from collectors.graph_extractor import SchemaGenerator  # type: ignore[import-not-found]
    except ImportError:
        return {"schemas": [], "error": "schema_generator_missing"}
    try:
        sg = SchemaGenerator()
        return {"schemas": sg.list_schemas()}
    except Exception as exc:
        return {"schemas": [], "error": str(exc)}


def generate_schema(
    *,
    topic: str,
    schema_model: str = "",
    n_samples: int = 200,
) -> dict[str, Any]:
    """LLM-driven schema generation for a given topic."""
    try:
        from collectors.graph_extractor import SchemaGenerator  # type: ignore[import-not-found]
    except ImportError:
        return {"ok": False, "error": "schema_generator_missing"}
    sg = SchemaGenerator(model=schema_model)
    try:
        schema = sg.generate_from_chromadb(
            topic=topic,
            chroma_path=_chroma_path(),
            n_samples=n_samples,
        )
        sg.save(schema)
        return {
            "ok": True,
            "topic": schema.topic,
            "entity_types": schema.entity_types,
            "descriptions": schema.descriptions,
            "rationale": schema.rationale,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def build_graph(
    *,
    topic: str | None = None,
    mode: str = "resume",
    communities: bool = True,
    hypergraph: bool = False,
    extractor_model: str = "",
    emit_callback=None,
    stop_cb=None,
) -> dict[str, Any]:
    """Build / rebuild the graph; ``emit_callback`` mirrors the legacy SSE log."""
    try:
        from collectors.graph_builder import GraphBuilder  # type: ignore[import-not-found]
        from collectors.graph_store import GraphStore  # type: ignore[import-not-found]
        from collectors.hypergraph_builder import HyperGraphBuilder  # type: ignore[import-not-found]
    except ImportError as exc:
        return {"ok": False, "error": f"graph_module_missing: {exc}"}

    def emit(msg: str, **extra: Any) -> None:
        if emit_callback is not None:
            try:
                emit_callback(msg, **extra)
            except Exception:
                pass

    def should_stop() -> bool:
        if stop_cb is None:
            return False
        try:
            return bool(stop_cb())
        except Exception:
            return False

    chroma_path = _chroma_path()
    model_info = f", модель: {extractor_model}" if extractor_model else ", модель: авто"
    emit(f"🕸 Инициализация GraphBuilder (режим: {mode}{model_info})...")
    try:
        builder = GraphBuilder(chroma_path=chroma_path, extractor_model=extractor_model or None)
    except TypeError:
        builder = GraphBuilder(chroma_path=chroma_path)

    if mode == "rebuild":
        emit("⚠ REBUILD: граф будет перестроен с нуля")

    if topic:
        emit(f"📌 Строим граф для темы: «{topic}»")
        builder.store.load()
        if mode == "rebuild":
            nodes_to_remove = [
                n for n, d in builder.store.graph.nodes(data=True) if topic in d.get("topics", [])
            ]
            builder.store.graph.remove_nodes_from(nodes_to_remove)
            emit(f"  Удалено {len(nodes_to_remove)} узлов темы")
        result = builder.build_topic(topic, resume=(mode == "resume"))
        emit(
            f"  ✅ Тема «{topic}»: {result.get('chunks_processed', 0)} чанков, "
            f"+{result.get('entities_added', 0)} узлов, +{result.get('edges_added', 0)} рёбер"
        )
    else:
        emit("🌐 Строим граф по всем темам...")
        if mode == "rebuild":
            builder.store = GraphStore()
            emit("  Граф сброшен")
        results = builder.build_all(compute_communities=communities)
        total_chunks = sum(r.get("chunks_processed", 0) for r in results)
        total_entities = sum(r.get("entities_added", 0) for r in results)
        total_edges = sum(r.get("edges_added", 0) for r in results)
        emit(
            f"  ✅ Всего: {len(results)} тем, {total_chunks} чанков, "
            f"+{total_entities} узлов, +{total_edges} рёбер"
        )

    if should_stop():
        emit("⛔ Остановлено пользователем")
        return {"ok": True, "stopped": True}

    stats = builder.store.stats()
    emit(
        f"📊 Граф: {stats.get('nodes', 0)} узлов, {stats.get('edges', 0)} рёбер, "
        f"{stats.get('communities', 0)} сообществ"
    )

    if communities and topic:
        emit("🔵 Вычисляем сообщества (Louvain)...")
        try:
            communities_map = builder.store.compute_communities()
            builder.store.save()
            emit(f"  ✅ {len(communities_map)} сообществ")
        except Exception as exc:
            emit(f"⚠ Сообщества: {exc}")

    if hypergraph:
        emit("🕸 Строим HyperGraph...")
        try:
            hgb = HyperGraphBuilder(min_chunks=2, min_topics=1)
            n = hgb.build_from_store(builder.store)
            hgb.save()
            h_stats = hgb.stats()
            emit(
                f"  ✅ {n} гиперрёбер, {h_stats.get('cross_topic_edges', 0)} cross-topic, "
                f"{h_stats.get('total_chunks', 0)} чанков охвачено"
            )
        except Exception as exc:
            emit(f"⚠ HyperGraph: {exc}")

    invalidate_retriever()
    return {"ok": True, "stats": stats}


def get_retriever() -> Any | None:
    """Return a cached :class:`collectors.graph_retriever.GraphRetriever`."""
    global _RETRIEVER
    with _LOCK:
        if _RETRIEVER is not None:
            return _RETRIEVER
        try:
            from collectors.graph_retriever import GraphRetriever  # type: ignore[import-not-found]
        except ImportError:
            return None
        try:
            r = GraphRetriever(chroma_path=_chroma_path())
            r.load()
            _RETRIEVER = r
            return _RETRIEVER
        except Exception:
            return None


def invalidate_retriever() -> None:
    """Drop the cached :func:`get_retriever` instance."""
    global _RETRIEVER
    with _LOCK:
        _RETRIEVER = None


def _chroma_path() -> str:
    import os
    from pathlib import Path

    candidates = [os.getenv("CHROMA_DIR"), os.getenv("CHROMA_PATH")]
    for cand in candidates:
        if cand:
            return cand
    base = Path(__file__).resolve().parent.parent.parent
    candidates_paths = [
        base / "data" / "chroma",
        base / "data" / "chroma_db",
    ]
    for p in candidates_paths:
        if p.exists():
            return str(p)
    return str(candidates_paths[0])


__all__ = [
    "build_graph",
    "generate_schema",
    "get_retriever",
    "graph_data",
    "graph_stats",
    "invalidate_retriever",
    "list_entities",
    "list_schemas",
]
