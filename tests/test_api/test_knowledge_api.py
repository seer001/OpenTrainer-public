"""Knowledge routes: readable without a database, honest about bad filters."""
from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.config import Config


@pytest.fixture
def client(cfg: Config) -> TestClient:
    return TestClient(create_app(cfg), base_url="http://localhost")


def test_summary_reports_a_populated_corpus(client: TestClient) -> None:
    body = client.get("/api/v1/knowledge/summary").json()
    assert body["entries"] > 0
    assert body["applied"] + body["held"] == body["entries"]
    assert body["topics_covered"] <= body["topics_total"]
    assert body["oldest_year"] <= body["newest_year"]


def test_vocabulary_gives_the_client_its_filter_options(client: TestClient) -> None:
    body = client.get("/api/v1/knowledge/vocabulary").json()
    for key in ("topics", "sports", "designs", "strengths"):
        assert body[key], key
    assert "injury" in body["topics"]


def test_entries_report_both_matched_and_total(client: TestClient) -> None:
    body = client.get("/api/v1/knowledge/entries").json()
    assert body["matched"] == body["total"] == len(body["items"])


def test_every_entry_carries_its_source_link_and_caveat(client: TestClient) -> None:
    # The page exists so a reader can go to the paper and see the limitation.
    for item in client.get("/api/v1/knowledge/entries").json()["items"]:
        assert item["url"].startswith("http"), item["id"]
        assert item["caveat"].strip(), item["id"]
        assert item["citation"].strip() and item["topics"]


def test_filters_narrow_the_result(client: TestClient) -> None:
    everything = client.get("/api/v1/knowledge/entries").json()["matched"]
    narrowed = client.get("/api/v1/knowledge/entries?topic=injury").json()
    assert 0 < narrowed["matched"] < everything
    assert all("injury" in item["topics"] for item in narrowed["items"])


def test_sport_filter_keeps_general_findings(client: TestClient) -> None:
    items = client.get("/api/v1/knowledge/entries?sport=running").json()["items"]
    assert any("any" in item["sports"] for item in items)


def test_applied_filter_separates_held_entries(client: TestClient) -> None:
    held = client.get("/api/v1/knowledge/entries?applied=false").json()["items"]
    assert held and all(not item["informs"] for item in held)
    assert all(item["drives_a_parameter"] is False for item in held)


def test_an_unknown_filter_value_is_a_400_not_an_empty_list(client: TestClient) -> None:
    # "No results" and "that category does not exist" mean very different things
    # when the subject is whether evidence exists.
    response = client.get("/api/v1/knowledge/entries?topic=astrology")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "unknown_filter_value"


def test_topics_include_every_topic_thinnest_first(client: TestClient) -> None:
    items = client.get("/api/v1/knowledge/topics").json()["items"]
    counts = [row["count"] for row in items]
    assert counts == sorted(counts)
    assert any(row["is_thin"] for row in items)


def test_conflicts_are_returned_as_resolved_pairs(client: TestClient) -> None:
    items = client.get("/api/v1/knowledge/conflicts").json()["items"]
    assert items
    for pair in items:
        assert pair["first"]["id"] != pair["second"]["id"]
        assert pair["first"]["citation"] and pair["second"]["citation"]


def test_a_single_entry_is_fetchable_and_a_missing_one_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/knowledge/entries/taper_2023_meta").status_code == 200
    missing = client.get("/api/v1/knowledge/entries/not_a_real_paper")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "evidence_not_found"


def test_the_corpus_stays_readable_when_the_schema_is_stale(
    older_schema_cfg: Config,
) -> None:
    # The corpus ships with the code, so it carries no schema guard. The one
    # thing an athlete can always read is why the app believes what it believes.
    client = TestClient(create_app(older_schema_cfg), base_url="http://localhost")
    assert client.get("/api/v1/knowledge/summary").status_code == 200
    assert client.get("/api/v1/knowledge/entries").status_code == 200


def test_the_corpus_stays_readable_with_no_database_at_all(cfg: Config) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DROP TABLE IF EXISTS activities")
    client = TestClient(create_app(cfg), base_url="http://localhost")
    assert client.get("/api/v1/knowledge/topics").status_code == 200
