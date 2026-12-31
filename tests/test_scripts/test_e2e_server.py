from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import StreamingResponse

from opentrainer.config import load_config
from opentrainer.db.migrate import apply_migrations
from scripts import e2e_server


def _config_path(tmp_path: Path) -> Path:
    root = tmp_path / "opentrainer-e2e-test"
    root.mkdir()
    config = root / "config.toml"
    config.write_text("placeholder", encoding="utf-8")
    return config


def _web_root(tmp_path: Path) -> Path:
    root = tmp_path / "web-dist"
    root.mkdir()
    (root / "index.html").write_text("<div id='root'></div>", encoding="utf-8")
    return root


def _real_config_path(tmp_path: Path, *, data_dir: Path | None = None) -> Path:
    root = tmp_path / "opentrainer-e2e-real"
    root.mkdir()
    data_dir = data_dir or root / "data"
    config = root / "config.toml"
    config.write_text(
        f"""
[paths]
data_dir = "{data_dir.as_posix()}"
db_path = "{(data_dir / 'tracker.db').as_posix()}"
raw_dir = "{(data_dir / 'raw').as_posix()}"
log_dir = "{(data_dir / 'logs').as_posix()}"

[garmin]
email = "e2e@example.com"

[sync]
backfill_since = "2026-01-01"
daily_overlap_days = 1

[fit]
mount_candidates = []
""",
        encoding="utf-8",
    )
    return config


def test_disposable_e2e_server_cleans_root_after_normal_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_path(tmp_path)
    web_root = _web_root(tmp_path)
    monkeypatch.setattr(e2e_server, "_make_config", lambda: config)
    monkeypatch.setattr(
        e2e_server,
        "_create_e2e_app",
        lambda _config_path, *, web_root: ("app", web_root),
    )
    monkeypatch.setattr(e2e_server.uvicorn, "run", lambda *args, **kwargs: None)

    e2e_server.run_disposable_server("127.0.0.1", 4173, web_root=web_root)

    assert not config.parent.exists()


def test_disposable_e2e_server_cleans_root_when_startup_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_path(tmp_path)
    web_root = _web_root(tmp_path)
    monkeypatch.setattr(e2e_server, "_make_config", lambda: config)
    monkeypatch.setattr(
        e2e_server,
        "_create_e2e_app",
        lambda _config_path, *, web_root: ("app", web_root),
    )

    def fail_start(*args, **kwargs):
        raise RuntimeError("port is busy")

    monkeypatch.setattr(e2e_server.uvicorn, "run", fail_start)

    with pytest.raises(RuntimeError, match="port is busy"):
        e2e_server.run_disposable_server("127.0.0.1", 4173, web_root=web_root)

    assert not config.parent.exists()


def test_disposable_e2e_server_requires_an_existing_vite_build(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing-dist"

    with pytest.raises(FileNotFoundError, match="Vite build is missing"):
        e2e_server.run_disposable_server("127.0.0.1", 4173, web_root=missing)


def test_disposable_e2e_server_rejects_non_loopback_bind(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="only accepts a loopback host"):
        e2e_server.run_disposable_server(
            "0.0.0.0",
            4173,
            web_root=_web_root(tmp_path),
        )


def test_e2e_reset_restores_database_and_removes_raw_state(tmp_path: Path) -> None:
    config_path = _real_config_path(tmp_path)
    config = load_config(config_path)
    config.data_dir.mkdir()
    apply_migrations(config.db_path)
    e2e_server._seed_database(config.db_path)
    config.raw_dir.mkdir()
    (config.raw_dir / "mutation.gpx").write_text("not canonical", encoding="utf-8")
    with closing(sqlite3.connect(config.db_path)) as conn, conn:
        conn.execute(
            "UPDATE activity_annotations SET title = 'mutated' WHERE activity_id = 1"
        )
        conn.commit()

    app = e2e_server._create_e2e_app(config_path, web_root=_web_root(tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/__e2e__/reset")

    assert response.status_code == 200
    assert response.json() == {"status": "reset"}
    assert not config.raw_dir.exists()
    with closing(sqlite3.connect(config.db_path)) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone() == (4,)
        assert conn.execute(
            "SELECT COUNT(*) FROM activities WHERE sport = 'cycling'"
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT title FROM activity_annotations WHERE activity_id = 1"
        ).fetchone() == ("E2E Long Run",)


def test_e2e_reset_refuses_data_outside_temporary_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    config_path = _real_config_path(tmp_path, data_dir=outside)

    with pytest.raises(RuntimeError, match="outside the E2E temporary root"):
        e2e_server._reset_database(config_path)

    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_e2e_reset_waits_for_complete_inflight_api_response() -> None:
    async def scenario() -> None:
        app = FastAPI()
        request_entered = asyncio.Event()
        release_request = asyncio.Event()
        reset_entered = asyncio.Event()
        order: list[str] = []

        @app.get("/api/v1/hold")
        async def hold_request() -> StreamingResponse:
            async def body() -> AsyncIterator[bytes]:
                order.append("request-start")
                request_entered.set()
                yield b"first"
                await release_request.wait()
                order.append("request-end")
                yield b"second"

            return StreamingResponse(body())

        @app.post("/__e2e__/reset")
        async def reset() -> dict[str, str]:
            order.append("reset")
            reset_entered.set()
            return {"status": "reset"}

        transport = httpx.ASGITransport(app=e2e_server._SerializedE2EApp(app))
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost",
        ) as client:
            request_task = asyncio.create_task(client.get("/api/v1/hold"))
            await asyncio.wait_for(request_entered.wait(), timeout=1)
            reset_task = asyncio.create_task(client.post("/__e2e__/reset"))
            await asyncio.sleep(0.02)
            assert not reset_entered.is_set()

            release_request.set()
            request_response, reset_response = await asyncio.gather(
                request_task,
                reset_task,
            )

        assert request_response.status_code == 200
        assert reset_response.status_code == 200
        assert order == ["request-start", "request-end", "reset"]

    asyncio.run(scenario())


def test_e2e_api_request_waits_until_reset_response_finishes() -> None:
    async def scenario() -> None:
        app = FastAPI()
        reset_entered = asyncio.Event()
        release_reset = asyncio.Event()
        request_entered = asyncio.Event()
        order: list[str] = []

        @app.post("/__e2e__/reset")
        async def reset() -> dict[str, str]:
            order.append("reset-start")
            reset_entered.set()
            await release_reset.wait()
            order.append("reset-end")
            return {"status": "reset"}

        @app.get("/api/v1/after-reset")
        async def after_reset() -> dict[str, str]:
            order.append("request")
            request_entered.set()
            return {"status": "done"}

        transport = httpx.ASGITransport(app=e2e_server._SerializedE2EApp(app))
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost",
        ) as client:
            reset_task = asyncio.create_task(client.post("/__e2e__/reset"))
            await asyncio.wait_for(reset_entered.wait(), timeout=1)
            request_task = asyncio.create_task(client.get("/api/v1/after-reset"))
            await asyncio.sleep(0.02)
            assert not request_entered.is_set()

            release_reset.set()
            reset_response, request_response = await asyncio.gather(
                reset_task,
                request_task,
            )

        assert reset_response.status_code == 200
        assert request_response.status_code == 200
        assert order == ["reset-start", "reset-end", "request"]

    asyncio.run(scenario())
