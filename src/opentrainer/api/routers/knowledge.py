"""Read-only routes over the training-science evidence corpus.

No database, no athlete data, no schema guard — the corpus ships with the code.
An unknown filter value returns 400 rather than an empty list, because "no
results" and "you asked for a category that does not exist" mean very different
things when the subject is whether evidence exists.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query

from opentrainer.analysis.planning import evidence, knowledge
from opentrainer.api.errors import ApiError
from opentrainer.api.schemas.knowledge import (
    ConflictsResponse,
    EvidenceListResponse,
    EvidenceResponse,
    KnowledgeSummaryResponse,
    TopicsResponse,
    VocabularyResponse,
)

router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


def _entry(item: evidence.Evidence) -> dict[str, Any]:
    return {
        "id": item.id,
        "citation": item.citation,
        "url": item.url,
        "design": item.design,
        "strength": item.strength,
        "year": item.year,
        "claim": item.claim,
        "population": item.population,
        "caveat": item.caveat,
        "summary_zh": item.summary_zh,
        "caveat_zh": item.caveat_zh,
        "population_zh": item.population_zh,
        "topics": list(item.topics),
        "sports": list(item.sports),
        "informs": list(item.informs),
        "contradicts": list(item.contradicts),
        "drives_a_parameter": item.drives_a_parameter,
    }


@router.get("/vocabulary", response_model=VocabularyResponse)
def vocabulary() -> dict[str, Any]:
    """The closed lists the client builds its filters from."""
    return {
        "topics": list(evidence.TOPICS),
        "sports": list(evidence.SPORTS),
        "designs": list(evidence.DESIGNS),
        "strengths": list(evidence.STRENGTHS),
    }


@router.get("/summary", response_model=KnowledgeSummaryResponse)
def summary() -> dict[str, Any]:
    stats = knowledge.summary()
    return {
        "entries": stats.entries,
        "applied": stats.applied,
        "held": stats.held,
        "topics_covered": stats.topics_covered,
        "topics_total": stats.topics_total,
        "thin_topics": list(stats.thin_topics),
        "contradictions": stats.contradictions,
        "oldest_year": stats.oldest_year,
        "newest_year": stats.newest_year,
        "by_design": dict(stats.by_design),
        "by_strength": dict(stats.by_strength),
    }


@router.get("/topics", response_model=TopicsResponse)
def topics() -> dict[str, Any]:
    """Every topic in the vocabulary, thinnest first, empty ones included."""
    return {
        "items": [
            {
                "topic": row.topic,
                "count": row.count,
                "best_strength": row.best_strength,
                "applied": row.applied,
                "newest_year": row.newest_year,
                "is_thin": row.is_thin,
            }
            for row in knowledge.coverage()
        ]
    }


@router.get("/conflicts", response_model=ConflictsResponse)
def conflicts() -> dict[str, Any]:
    return {
        "items": [
            {"first": _entry(first), "second": _entry(second)}
            for first, second in knowledge.contradictions()
        ]
    }


@router.get("/entries", response_model=EvidenceListResponse)
def entries(
    q: Annotated[str | None, Query(max_length=200)] = None,
    topic: Annotated[str | None, Query(max_length=64)] = None,
    sport: Annotated[str | None, Query(max_length=64)] = None,
    strength: Annotated[str | None, Query(max_length=32)] = None,
    design: Annotated[str | None, Query(max_length=64)] = None,
    since: Annotated[int | None, Query(ge=1990, le=2100)] = None,
    applied: Annotated[bool | None, Query()] = None,
) -> dict[str, Any]:
    try:
        hits = knowledge.search(
            q,
            topic=topic,
            sport=sport,
            strength=strength,
            design=design,
            since=since,
            drives_a_parameter=applied,
        )
    except ValueError as exc:
        raise ApiError("unknown_filter_value", str(exc), status_code=400) from exc
    return {
        "items": [_entry(item) for item in hits],
        "total": len(knowledge.corpus()),
        "matched": len(hits),
    }


@router.get("/entries/{entry_id}", response_model=EvidenceResponse)
def entry(entry_id: str) -> dict[str, Any]:
    try:
        return _entry(evidence.get(entry_id))
    except KeyError as exc:
        raise ApiError(
            "evidence_not_found", f"unknown evidence id {entry_id!r}", status_code=404
        ) from exc
