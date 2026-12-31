"""Typed contracts for the training-science knowledge base.

The corpus is source code, not database rows, so these routes need no schema
guard and stay available while the database is mid-migration. That is deliberate:
the one thing an athlete can always read is why the app believes what it believes.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class EvidenceResponse(BaseModel):
    id: str
    citation: str
    url: str
    design: str
    strength: str
    year: int
    claim: str
    population: str
    caveat: str
    # Reader-facing gloss in the interface language. `claim` and `caveat` stay
    # authoritative; these exist so a Chinese-reading athlete is not handed 42
    # English abstracts on a page written for them.
    summary_zh: str
    caveat_zh: str
    population_zh: str
    topics: list[str]
    sports: list[str]
    informs: list[str]
    contradicts: list[str]
    # Denormalised so a list view does not have to reimplement the rule.
    drives_a_parameter: bool


class EvidenceListResponse(BaseModel):
    items: list[EvidenceResponse]
    total: int = Field(ge=0)
    matched: int = Field(ge=0)


class TopicCoverageResponse(BaseModel):
    topic: str
    count: int = Field(ge=0)
    best_strength: str
    applied: int = Field(ge=0)
    newest_year: int = Field(ge=0)
    is_thin: bool


class TopicsResponse(BaseModel):
    items: list[TopicCoverageResponse]


class ConflictResponse(BaseModel):
    """A recorded disagreement. The API reports it; it does not adjudicate."""

    first: EvidenceResponse
    second: EvidenceResponse


class ConflictsResponse(BaseModel):
    items: list[ConflictResponse]


class KnowledgeSummaryResponse(BaseModel):
    entries: int = Field(ge=0)
    applied: int = Field(ge=0)
    held: int = Field(ge=0)
    topics_covered: int = Field(ge=0)
    topics_total: int = Field(ge=0)
    thin_topics: list[str]
    contradictions: int = Field(ge=0)
    oldest_year: int = Field(ge=0)
    newest_year: int = Field(ge=0)
    by_design: dict[str, int]
    by_strength: dict[str, int]


class VocabularyResponse(BaseModel):
    """The closed lists the filters are built from."""

    topics: list[str]
    sports: list[str]
    designs: list[str]
    strengths: list[str]
