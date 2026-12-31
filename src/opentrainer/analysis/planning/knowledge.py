"""Query layer over the evidence corpus.

`evidence.py` holds the records. This holds the questions worth asking of them,
and three of those questions are the reason the knowledge base exists at all
rather than a constants file with footnotes:

* **What is thin?** `coverage()` counts entries per topic and grades the best
  design behind each. A topic with one narrative review is not the same as a
  topic with a network meta-analysis, and a parameter set that cannot tell them
  apart will keep treating both as settled.
* **What did we read and not use?** `held_for_reference()` lists entries that
  drive nothing. Keeping them is deliberate: a corpus where every entry happens
  to justify a parameter is a corpus that only kept the convenient findings.
* **Where does the evidence disagree?** `contradictions()` surfaces recorded
  conflicts instead of resolving them silently in favour of whichever paper was
  read last.

Search is plain substring matching over the fields a person would actually
recall — no index, no ranking. Forty-one entries do not need either, and a
scoring function nobody can explain is worse than a list you can read.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from opentrainer.analysis.planning import evidence
from opentrainer.analysis.planning.evidence import Evidence

_SEARCHABLE = ("id", "citation", "claim", "population", "caveat")


def corpus() -> tuple[Evidence, ...]:
    """Every entry, newest first, then by id so the order is stable."""
    return tuple(sorted(evidence.BY_ID.values(), key=lambda e: (-e.year, e.id)))


def _matches(item: Evidence, needle: str) -> bool:
    lowered = needle.lower()
    if any(lowered in str(getattr(item, field)).lower() for field in _SEARCHABLE):
        return True
    return any(lowered in value.lower() for value in item.topics + item.sports + item.informs)


def search(
    query: str | None = None,
    *,
    topic: str | None = None,
    sport: str | None = None,
    strength: str | None = None,
    design: str | None = None,
    since: int | None = None,
    drives_a_parameter: bool | None = None,
) -> tuple[Evidence, ...]:
    """Filter the corpus. Every argument narrows; none of them rank.

    ``sport`` matches entries filed under that sport AND entries filed as "any",
    because a finding about all endurance athletes applies to runners too.
    """
    if topic is not None and topic not in evidence.TOPICS:
        raise ValueError(f"unknown topic {topic!r}; known: {evidence.TOPICS}")
    if sport is not None and sport not in evidence.SPORTS:
        raise ValueError(f"unknown sport {sport!r}; known: {evidence.SPORTS}")
    if strength is not None and strength not in evidence.STRENGTHS:
        raise ValueError(f"unknown strength {strength!r}; known: {evidence.STRENGTHS}")
    if design is not None and design not in evidence.DESIGNS:
        raise ValueError(f"unknown design {design!r}; known: {evidence.DESIGNS}")

    out = corpus()
    if query:
        out = tuple(item for item in out if _matches(item, query))
    if topic is not None:
        out = tuple(item for item in out if topic in item.topics)
    if sport is not None:
        out = tuple(item for item in out if sport in item.sports or "any" in item.sports)
    if strength is not None:
        out = tuple(item for item in out if item.strength == strength)
    if design is not None:
        out = tuple(item for item in out if item.design == design)
    if since is not None:
        out = tuple(item for item in out if item.year >= since)
    if drives_a_parameter is not None:
        out = tuple(item for item in out if item.drives_a_parameter is drives_a_parameter)
    return out


@dataclass(frozen=True)
class TopicCoverage:
    topic: str
    count: int
    best_strength: str
    applied: int  # entries under this topic that drive something
    newest_year: int

    @property
    def is_thin(self) -> bool:
        """One entry, or nothing better than a narrative review behind it."""
        return self.count <= 1 or self.best_strength in ("limited", "emerging")


def coverage() -> tuple[TopicCoverage, ...]:
    """One row per topic in the vocabulary, thinnest first.

    Topics with no entries are included on purpose. A knowledge base that only
    lists what it has cannot show you what it is missing.
    """
    rows: list[TopicCoverage] = []
    for topic in evidence.TOPICS:
        items = search(topic=topic)
        rows.append(
            TopicCoverage(
                topic=topic,
                count=len(items),
                best_strength=evidence.strongest(tuple(i.id for i in items)),
                applied=sum(1 for i in items if i.drives_a_parameter),
                newest_year=max((i.year for i in items), default=0),
            )
        )
    order = {name: index for index, name in enumerate(evidence.STRENGTHS)}
    return tuple(
        sorted(rows, key=lambda r: (r.count, -order.get(r.best_strength, 99), r.topic))
    )


def thin_topics() -> tuple[str, ...]:
    return tuple(row.topic for row in coverage() if row.is_thin)


def held_for_reference() -> tuple[Evidence, ...]:
    """Entries deliberately wired to nothing."""
    return search(drives_a_parameter=False)


def applied() -> tuple[Evidence, ...]:
    return search(drives_a_parameter=True)


def contradictions() -> tuple[tuple[Evidence, Evidence], ...]:
    """Recorded disagreements, each pair listed once."""
    seen: set[frozenset[str]] = set()
    out: list[tuple[Evidence, Evidence]] = []
    for item in corpus():
        for other_id in item.contradicts:
            key = frozenset({item.id, other_id})
            if key in seen:
                continue
            seen.add(key)
            out.append((item, evidence.get(other_id)))
    return tuple(out)


def informed_by(parameter: str) -> tuple[Evidence, ...]:
    """Which entries an implementation detail rests on.

    Matches on substring so `informed_by("philosophy")` gathers the whole module
    and `informed_by("philosophy.TaperPolicy")` narrows to one policy.
    """
    lowered = parameter.lower()
    return tuple(
        item for item in corpus() if any(lowered in name.lower() for name in item.informs)
    )


@dataclass(frozen=True)
class Summary:
    entries: int
    applied: int
    held: int
    topics_covered: int
    topics_total: int
    thin_topics: tuple[str, ...]
    contradictions: int
    oldest_year: int
    newest_year: int
    by_design: dict[str, int]
    by_strength: dict[str, int]


def summary() -> Summary:
    items = corpus()
    years = [item.year for item in items]
    rows = coverage()
    return Summary(
        entries=len(items),
        applied=len(applied()),
        held=len(held_for_reference()),
        topics_covered=sum(1 for row in rows if row.count),
        topics_total=len(evidence.TOPICS),
        thin_topics=thin_topics(),
        contradictions=len(contradictions()),
        oldest_year=min(years, default=0),
        newest_year=max(years, default=0),
        by_design={
            name: sum(1 for i in items if i.design == name) for name in evidence.DESIGNS
        },
        by_strength={
            name: sum(1 for i in items if i.strength == name) for name in evidence.STRENGTHS
        },
    )


def cite(items: Iterable[Evidence]) -> tuple[str, ...]:
    """Citation lines for display, in corpus order."""
    return tuple(f"{item.citation} {item.url}" for item in items)
