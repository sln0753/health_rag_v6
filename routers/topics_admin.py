# health_rag_v6/routers/topics_admin.py
# Dashboard "Topics" tab — CRUD + LLM planning over data/custom_topics.json.

"""
routers.topics_admin
====================

Topic-management endpoints used by the dashboard:

- ``POST /api/topics`` — create a topic from a payload.
- ``DELETE /api/topics/{key}`` — remove a topic.
- ``POST /api/topics/{key}/name`` — rename a topic.
- ``POST /api/topics/plan`` — LLM-generated full source plan for a new topic
  (delegates to :func:`services.autonomous_collect.plan_topic_via_llm`).
- ``POST /api/topics/append-sources`` — LLM-generated extra sources for an
  existing topic.

Storage layer: :mod:`services.topics_admin_service`.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import bootstrap  # noqa: F401

from services import topics_admin_service
from services.autonomous_collect import (
    append_sources_via_llm,
    plan_topic_via_llm,
    topic_key_from_query,
)
from services.perplexity_source_service import (
    append_sources_via_perplexity,
    plan_topic_via_perplexity,
)
from adapters.perplexity_adapter import PerplexityError


router = APIRouter(tags=["topics-admin"])


class TopicCreateRequest(BaseModel):
    key: str
    name_ru: str
    emoji: str = ""
    sources: list[dict[str, Any]] = []


class TopicRenameRequest(BaseModel):
    name_ru: str


class TopicPlanRequest(BaseModel):
    query: str
    model: Optional[str] = None
    topic_key: Optional[str] = None
    save: bool = False
    name_ru: Optional[str] = None
    engine: str = "llm"  # llm | perplexity
    max_results: int = 20
    max_queries: int = 5


class AppendSourcesRequest(BaseModel):
    key: str
    query: str
    model: Optional[str] = None
    save: bool = True
    engine: str = "llm"  # llm | perplexity
    max_results: int = 20
    max_queries: int = 5


def _admin_response(result: dict[str, Any]) -> JSONResponse:
    if result.get("ok"):
        return JSONResponse(status_code=200, content=result)
    reason = result.get("reason") or ""
    if reason in {"not_found"}:
        code = 404
    elif reason in {"key_exists"}:
        code = 409
    elif reason.endswith("_required") or reason in {"empty_sources"}:
        code = 400
    else:
        code = 500
    return JSONResponse(status_code=code, content=result)


@router.post("/api/topics")
def create_topic(req: TopicCreateRequest):
    return _admin_response(
        topics_admin_service.create_topic(
            key=req.key,
            name_ru=req.name_ru,
            emoji=req.emoji,
            sources=req.sources,
        )
    )


@router.delete("/api/topics/{key}")
def delete_topic(key: str):
    return _admin_response(topics_admin_service.delete_topic(key=key))


@router.post("/api/topics/{key}/name")
def rename_topic(key: str, req: TopicRenameRequest):
    return _admin_response(
        topics_admin_service.rename_topic(key=key, name_ru=req.name_ru)
    )


@router.post("/api/topics/plan")
def topic_plan(req: TopicPlanRequest):
    query = (req.query or "").strip()
    if not query:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "reason": "query_required"},
        )
    topic_key = (req.topic_key or "").strip() or topic_key_from_query(query)
    engine = (req.engine or "llm").strip().lower()
    try:
        if engine == "perplexity":
            plan = plan_topic_via_perplexity(
                topic_key=topic_key,
                search_query=query,
                max_results=req.max_results,
                max_queries=req.max_queries,
            )
        else:
            plan = plan_topic_via_llm(
                topic_key=topic_key,
                search_query=query,
                model=req.model or None,
            )
    except PerplexityError as exc:
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "reason": "perplexity_error",
                "error": str(exc),
                "topic_key": topic_key,
            },
        )
    except Exception as exc:
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "reason": "llm_error",
                "error": str(exc),
                "topic_key": topic_key,
            },
        )
    if plan and (plan.get("key") or "").strip():
        topic_key = str(plan["key"]).strip()
    response: dict[str, Any] = {
        "ok": bool(plan and plan.get("sources")),
        "topic_key": topic_key,
        "plan": plan,
    }
    if not response["ok"]:
        response["reason"] = "empty_plan"
        response["error"] = (
            "Perplexity не нашёл источников"
            if engine == "perplexity"
            else "LLM не вернул план источников (попробуйте другую модель)"
        )
        return JSONResponse(status_code=502, content=response)

    if req.save:
        name_ru = req.name_ru or plan.get("name_ru") or topic_key
        save_result = topics_admin_service.create_topic(
            key=topic_key,
            name_ru=name_ru,
            emoji=str(plan.get("emoji") or "📚"),
            sources=list(plan.get("sources") or []),
        )
        if not save_result.get("ok") and save_result.get("reason") == "key_exists":
            save_result = topics_admin_service.append_sources_to_topic(
                key=topic_key,
                new_sources=list(plan.get("sources") or []),
            )
        response["save_result"] = save_result
    return JSONResponse(status_code=200, content=response)


@router.post("/api/topics/append-sources")
def append_sources(req: AppendSourcesRequest):
    query = (req.query or "").strip()
    key = (req.key or "").strip()
    if not key or not query:
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "reason": "key_and_query_required",
                "error": "Укажите тему и уточнение",
            },
        )
    catalog = topics_admin_service.list_topics()
    if key not in catalog:
        return JSONResponse(
            status_code=404,
            content={
                "ok": False,
                "reason": "not_found",
                "error": f"Тема '{key}' не найдена",
            },
        )
    topic_name = (catalog.get(key) or {}).get("name_ru") or key
    engine = (req.engine or "llm").strip().lower()
    try:
        if engine == "perplexity":
            sources = append_sources_via_perplexity(
                topic_key=key,
                topic_name=topic_name,
                search_query=query,
                max_results=req.max_results,
                max_queries=req.max_queries,
            )
        else:
            sources = append_sources_via_llm(
                topic_key=key,
                topic_name=topic_name,
                search_query=query,
                model=req.model or None,
            )
    except PerplexityError as exc:
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "reason": "perplexity_error",
                "error": str(exc),
                "topic_key": key,
            },
        )
    except Exception as exc:
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "reason": "llm_error",
                "error": str(exc),
                "topic_key": key,
            },
        )
    if not sources:
        return JSONResponse(
            status_code=502,
            content={
                "ok": False,
                "reason": "empty_plan",
                "error": (
                    "Perplexity не нашёл новых источников"
                    if engine == "perplexity"
                    else "LLM не вернул источники (попробуйте другую модель)"
                ),
                "topic_key": key,
            },
        )
    if not req.save:
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "topic_key": key,
                "proposed_sources": sources,
                "added": 0,
                "total": len((catalog.get(key) or {}).get("sources") or []),
                "new_sources": [],
            },
        )
    save_result = topics_admin_service.append_sources_to_topic(
        key=key,
        new_sources=sources,
    )
    if not save_result.get("ok"):
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "reason": save_result.get("reason") or "append_failed",
                "error": save_result.get("reason") or "append_failed",
                "topic_key": key,
            },
        )
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "status": "ok",
            "topic_key": key,
            "added": save_result.get("added", 0),
            "total": save_result.get("total", 0),
            "new_sources": save_result.get("new_sources") or [],
            "proposed_sources": sources,
            "save_result": save_result,
        },
    )
