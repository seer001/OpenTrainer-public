from __future__ import annotations

import json
import re
import tarfile
import zipfile
from pathlib import Path

import pytest

import scripts.build_release as build_release
from scripts.build_release import (
    BuildError,
    algorithm_versions,
    changed_python_paths,
    enforce_frontend_chunk_budget,
    project_version,
    schema_head,
    tree_hash,
    wheel_content_hash,
)

PROJECT = Path(__file__).resolve().parents[2]


SEMVER_LIKE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")


def test_release_metadata_comes_from_project_sources() -> None:
    assert SEMVER_LIKE.fullmatch(project_version(PROJECT))
    assert schema_head(PROJECT) >= 18
    versions = algorithm_versions(PROJECT)
    assert versions["daily_bundle"].startswith("daily-bundle:")


def test_changed_python_paths_come_from_exact_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_git_value(repo: Path, *arguments: str) -> str:
        assert repo == PROJECT
        calls.append(arguments)
        assert "exact-release-sha" in arguments
        if arguments[0] == "show":
            return "first-parent-sha"
        return "\n".join(
            (
                "src/opentrainer/build.py",
                "src/opentrainer/build_manifest.json",
                "README.md",
            )
        )

    monkeypatch.setattr(build_release, "_git_value", fake_git_value)

    assert changed_python_paths(PROJECT, "exact-release-sha") == (
        "src/opentrainer/build.py",
    )
    assert calls == [
        ("show", "-s", "--format=%P", "exact-release-sha"),
        (
            "diff",
            "--name-only",
            "--diff-filter=ACMR",
            "first-parent-sha",
            "exact-release-sha",
            "--",
            "src/opentrainer",
        ),
    ]


def test_changed_python_paths_use_global_baseline_for_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(build_release, "_git_value", lambda *_args: "")

    assert changed_python_paths(PROJECT, "root-release-sha") == ()


def test_changed_python_paths_compare_merge_with_first_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_git_value(_repo: Path, *arguments: str) -> str:
        calls.append(arguments)
        if arguments[0] == "show":
            return "first-parent-sha second-parent-sha"
        return "src/opentrainer/build.py\n"

    monkeypatch.setattr(build_release, "_git_value", fake_git_value)

    assert changed_python_paths(PROJECT, "merge-release-sha") == (
        "src/opentrainer/build.py",
    )
    assert calls[1][3:5] == ("first-parent-sha", "merge-release-sha")


def test_tree_hash_is_path_and_content_sensitive(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "asset.js").write_text("same", encoding="utf-8")
    (second / "asset.js").write_text("same", encoding="utf-8")
    assert tree_hash(first) == tree_hash(second)

    (second / "asset.js").write_text("changed", encoding="utf-8")
    assert tree_hash(first) != tree_hash(second)


def _wheel(path: Path, *, timestamp: tuple[int, int, int, int, int, int]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        info = zipfile.ZipInfo("opentrainer/build_manifest.json", timestamp)
        archive.writestr(info, json.dumps({"build_id": "same"}))


def test_unpacked_wheel_hash_ignores_zip_metadata(tmp_path: Path) -> None:
    first = tmp_path / "first.whl"
    second = tmp_path / "second.whl"
    _wheel(first, timestamp=(2020, 1, 1, 0, 0, 0))
    _wheel(second, timestamp=(2026, 7, 25, 12, 0, 0))
    assert first.read_bytes() != second.read_bytes()
    assert wheel_content_hash(first) == wheel_content_hash(second)


def test_unpacked_wheel_hash_rejects_traversal(tmp_path: Path) -> None:
    wheel = tmp_path / "unsafe.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("../secret", "no")
    with pytest.raises(BuildError, match="unsafe path"):
        wheel_content_hash(wheel)


def test_frontend_chunk_budget_checks_gzip_bytes(tmp_path: Path) -> None:
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_bytes(b"const value = 1;" * 20)
    sizes = enforce_frontend_chunk_budget(tmp_path, limit=100)
    assert 0 < sizes["assets/app.js"] <= 100

    (assets / "random.js").write_bytes(bytes(range(256)))
    with pytest.raises(BuildError, match="gzip chunk budget exceeded"):
        enforce_frontend_chunk_budget(tmp_path, limit=100)


def test_frontend_chunk_budget_requires_javascript(tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="no JavaScript chunks"):
        enforce_frontend_chunk_budget(tmp_path)


def test_git_archive_extraction_rejects_symbolic_links(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    destination = tmp_path / "source"
    archive_path = tmp_path / "source.tar"
    with tarfile.open(archive_path, "w") as archive:
        member = tarfile.TarInfo("src/opentrainer/escaped")
        member.type = tarfile.SYMTYPE
        member.linkname = "../../../private"
        archive.addfile(member)
    monkeypatch.setattr(build_release, "_run", lambda *_args, **_kwargs: "")

    with pytest.raises(BuildError, match="unsupported link or special file"):
        build_release._extract_git_archive(tmp_path, "HEAD", destination)

    assert list(destination.iterdir()) == []
