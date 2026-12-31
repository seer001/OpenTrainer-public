from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import ceil
from time import perf_counter

from fastapi.testclient import TestClient

from opentrainer.analysis import db
from opentrainer.api.app import create_app


def test_activity_list_stays_scoped_with_5000_activities(cfg) -> None:
    with db.connect(cfg) as conn:
        start = datetime(2020, 1, 1, tzinfo=UTC)
        conn.executemany(
            "INSERT INTO activities (start_time, sport, duration_s, distance_m, avg_hr) "
            "VALUES (?, 'running', 1800, 5000, 145)",
            [((start + timedelta(minutes=index)).isoformat(),) for index in range(5000)],
        )
        conn.commit()
    client = TestClient(create_app(cfg), base_url="http://localhost")
    timings: list[float] = []
    for _ in range(15):
        began = perf_counter()
        response = client.get(
            "/api/v1/activities",
            params={"page": 1, "page_size": 50, "sort": "date_desc"},
        )
        timings.append(perf_counter() - began)
        assert response.status_code == 200
        assert len(response.json()["items"]) == 50
        assert response.json()["total"] == 5000
    p95 = sorted(timings)[ceil(len(timings) * 0.95) - 1]
    assert p95 < 0.3, f"activity list p95 exceeded 300ms: {p95:.3f}s"
