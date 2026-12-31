"""The evidence corpus as a knowledge base: taxonomy, search, coverage, conflicts.

The integrity tests matter more than the query tests. A corpus that silently
drifts out of step with the code citing it is worse than no corpus, because it
looks like provenance.
"""
from __future__ import annotations

import pytest

from opentrainer.analysis.planning import (
    advisory,
    evidence,
    injury,
    knowledge,
    philosophy,
)

# --- corpus integrity -----------------------------------------------------------


def test_every_entry_is_filed_under_a_known_topic_sport_and_year():
    for item in knowledge.corpus():
        assert item.topics, f"{item.id} has no topic"
        assert all(t in evidence.TOPICS for t in item.topics), item.id
        assert all(s in evidence.SPORTS for s in item.sports), item.id
        assert 1990 <= item.year <= 2100, f"{item.id} year {item.year}"


def test_the_taxonomy_is_a_closed_list():
    # An open vocabulary would let a thin area hide behind a topic nobody reuses.
    with pytest.raises(ValueError):
        evidence._e(
            id="bogus", year=2024, topics=("astrology",), sports=("any",),
            citation="x", url="https://example.org", design="rct", strength="strong",
            claim="x", population="x", caveat="x",
        )


def test_an_entry_without_a_topic_is_rejected():
    with pytest.raises(ValueError):
        evidence._e(
            id="bogus", year=2024, topics=(), sports=("any",),
            citation="x", url="https://example.org", design="rct", strength="strong",
            claim="x", population="x", caveat="x",
        )


def test_a_contradiction_points_at_a_real_entry():
    for item in knowledge.corpus():
        for other in item.contradicts:
            assert other in evidence.BY_ID, f"{item.id} disagrees with unknown {other}"
            assert other != item.id


# --- the corpus and the code stay in step ---------------------------------------


def _cited_by_code() -> set[str]:
    cited: set[str] = set()
    for school in philosophy.catalogue():
        cited.update(school.evidence_ids)
    for state in ("niggle", "acute", "returning"):
        for tissue in (None, "bone_stress"):
            cited.update(injury.constrain(injury.InjuryStatus(state, tissue=tissue)).evidence_ids)
    context = advisory.AthleteContext(
        sex="female", age=50, hormonal_contraception=True,
        previous_injury_12mo=True, low_energy_availability_flags=2,
    )
    for note in advisory.advisories(context):
        cited.update(note.evidence_ids)
    return cited


def test_everything_the_code_cites_exists_in_the_corpus():
    for evidence_id in _cited_by_code():
        assert evidence_id in evidence.BY_ID, evidence_id


def test_an_entry_the_code_cites_declares_that_it_drives_something():
    # Otherwise `held_for_reference` lies: it would list entries that are in fact
    # load-bearing, and the coverage report would understate what rests on what.
    for evidence_id in _cited_by_code():
        item = evidence.get(evidence_id)
        assert item.informs, f"{evidence_id} is cited by code but claims to drive nothing"


def test_held_for_reference_entries_are_genuinely_unwired():
    cited = _cited_by_code()
    for item in knowledge.held_for_reference():
        assert item.id not in cited, f"{item.id} is wired in but filed as held"


def test_applied_and_held_partition_the_corpus():
    assert len(knowledge.applied()) + len(knowledge.held_for_reference()) == len(
        knowledge.corpus()
    )


def test_the_corpus_keeps_findings_it_does_not_use():
    # A corpus where every entry justifies a parameter kept only the convenient
    # findings. Cold water immersion, super shoes and detraining are all real and
    # all currently drive nothing.
    assert len(knowledge.held_for_reference()) >= 5


# --- search ---------------------------------------------------------------------


def test_search_without_arguments_returns_everything_newest_first():
    hits = knowledge.search()
    assert len(hits) == len(knowledge.corpus())
    years = [item.year for item in hits]
    assert years == sorted(years, reverse=True)


def test_search_matches_claim_text_and_topics():
    assert any(i.id == "taper_2023_meta" for i in knowledge.search("taper"))
    assert knowledge.search(topic="sex_differences")


def test_sport_filter_includes_general_findings():
    # A finding about all endurance athletes applies to runners too.
    running = knowledge.search(sport="running")
    assert any("any" in i.sports for i in running)
    assert any("running" in i.sports and "any" not in i.sports for i in running)


def test_filters_compose_and_narrow():
    broad = knowledge.search(topic="injury")
    narrow = knowledge.search(topic="injury", strength="strong")
    assert 0 < len(narrow) < len(broad)
    assert all(i.strength == "strong" for i in narrow)


def test_since_filter_bounds_by_year():
    assert all(i.year >= 2024 for i in knowledge.search(since=2024))


def test_unknown_filter_values_raise_rather_than_returning_nothing():
    # Silently returning zero rows would read as "no evidence exists".
    for kwargs in ({"topic": "vibes"}, {"sport": "quidditch"}, {"strength": "certain"},
                   {"design": "anecdote"}):
        with pytest.raises(ValueError):
            knowledge.search(**kwargs)  # type: ignore[arg-type]


def test_search_can_isolate_what_drives_nothing():
    held = knowledge.search(drives_a_parameter=False)
    assert held and all(not i.informs for i in held)


# --- coverage -------------------------------------------------------------------


def test_coverage_lists_every_topic_including_empty_ones():
    rows = knowledge.coverage()
    assert len(rows) == len(evidence.TOPICS)
    assert {r.topic for r in rows} == set(evidence.TOPICS)


def test_coverage_is_ordered_thinnest_first():
    counts = [row.count for row in knowledge.coverage()]
    assert counts == sorted(counts)


def test_a_single_entry_topic_is_flagged_thin_however_strong_it_is():
    # One strong meta-analysis is still one paper. Taper is exactly this case.
    taper = next(r for r in knowledge.coverage() if r.topic == "taper")
    assert taper.count == 1 and taper.best_strength == "strong"
    assert taper.is_thin


def test_coverage_counts_how_many_entries_actually_drive_something():
    for row in knowledge.coverage():
        assert row.applied <= row.count


def test_thin_topics_is_not_empty_and_is_honest_about_it():
    # If this ever returns nothing, either the corpus got very good or the
    # threshold got very lenient. Both deserve a look.
    assert knowledge.thin_topics()


# --- conflicts and provenance ---------------------------------------------------


def test_contradictions_are_listed_once_per_pair():
    pairs = knowledge.contradictions()
    keys = [frozenset({a.id, b.id}) for a, b in pairs]
    assert len(keys) == len(set(keys))


def test_the_known_disagreements_are_recorded():
    keys = {frozenset({a.id, b.id}) for a, b in knowledge.contradictions()}
    assert frozenset({"frandsen_2025_session_spike", "buist_2008_ten_percent"}) in keys
    assert frozenset({"hrv_guided_meta_2021", "roete_2021_overreaching_markers"}) in keys


def test_informed_by_finds_a_parameter_s_sources():
    assert knowledge.informed_by("TaperPolicy")
    assert knowledge.informed_by("SESSION_SPIKE_FACTOR")
    assert knowledge.informed_by("philosophy")


def test_informed_by_returns_nothing_for_an_unsourced_name():
    assert knowledge.informed_by("a_parameter_nobody_justified") == ()


def test_the_return_protocol_is_sourced():
    # The coverage report caught this: injury.py had a six-stage return protocol
    # and nothing in the corpus behind it.
    assert knowledge.informed_by("injury.RETURN_STAGES")


# --- summary --------------------------------------------------------------------


def test_summary_is_internally_consistent():
    stats = knowledge.summary()
    assert stats.entries == len(knowledge.corpus())
    assert stats.applied + stats.held == stats.entries
    assert sum(stats.by_design.values()) == stats.entries
    assert sum(stats.by_strength.values()) == stats.entries
    assert stats.oldest_year <= stats.newest_year
    assert stats.topics_covered <= stats.topics_total


def test_every_entry_is_readable_in_the_interface_language():
    # The page is written in Traditional Chinese for a Chinese-reading athlete.
    # Handing them 42 English abstracts would be a worse product than not
    # building the page.
    for item in knowledge.corpus():
        assert item.summary_zh.strip(), f"{item.id} has no Chinese summary"
        assert item.caveat_zh.strip(), f"{item.id} has no Chinese caveat"
        assert item.population_zh.strip(), f"{item.id} has no Chinese population"


def test_glossing_the_finding_without_the_limitation_is_rejected():
    with pytest.raises(ValueError):
        evidence._e(
            id="bogus", year=2024, topics=("taper",), sports=("any",),
            citation="x", url="https://example.org", design="rct", strength="strong",
            claim="x", population="x", caveat="x", summary_zh="有發現",
        )
