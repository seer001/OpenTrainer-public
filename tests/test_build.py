from __future__ import annotations

import json
from pathlib import Path

from opentrainer import build


class _Resources:
    def __init__(self, root: Path) -> None:
        self.root = root

    def joinpath(self, name: str) -> Path:
        return self.root / name


def test_build_manifest_falls_back_for_source_checkout(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(build.resources, "files", lambda _package: _Resources(tmp_path))

    manifest = build.load_build_manifest()

    assert manifest["source"] == "development"
    assert manifest["build_id"] == "development"
    assert manifest["package_version"] == build.package_version()


def test_build_manifest_loads_packaged_provenance(tmp_path, monkeypatch) -> None:
    value = {
        "package_version": "0.2.0",
        "git_sha": "a" * 40,
        "build_id": "0.2.0-aaaaaaaaaaaa",
        "build_time_utc": "2026-07-25T00:00:00Z",
        "frontend_tree_hash": "b" * 64,
        "schema_head": 22,
        "algorithm_versions": {"daily_bundle": "daily-bundle:v2"},
        "toolchain": {"python": "Python 3.11.15"},
    }
    (tmp_path / build.BUILD_MANIFEST_NAME).write_text(json.dumps(value), encoding="utf-8")
    monkeypatch.setattr(build.resources, "files", lambda _package: _Resources(tmp_path))

    assert build.load_build_manifest() == {**value, "source": "manifest"}


def test_build_manifest_rejects_non_string_nested_provenance(tmp_path, monkeypatch) -> None:
    value = {
        "package_version": "0.2.0",
        "git_sha": "a" * 40,
        "build_id": "0.2.0-aaaaaaaaaaaa",
        "build_time_utc": "2026-07-25T00:00:00Z",
        "frontend_tree_hash": "b" * 64,
        "schema_head": 22,
        "algorithm_versions": {"daily_bundle": 2},
        "toolchain": {"python": "Python 3.11.15"},
    }
    (tmp_path / build.BUILD_MANIFEST_NAME).write_text(json.dumps(value), encoding="utf-8")
    monkeypatch.setattr(build.resources, "files", lambda _package: _Resources(tmp_path))

    assert build.load_build_manifest()["source"] == "development"
