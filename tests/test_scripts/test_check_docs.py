from __future__ import annotations

from pathlib import Path

from scripts.check_docs import PROJECT_ROOT, _relative_link_target, validate_documentation


def test_authoritative_documentation_is_release_ready() -> None:
    assert validate_documentation(PROJECT_ROOT) == []


def test_relative_link_target_ignores_external_and_fragment_links(tmp_path: Path) -> None:
    document = tmp_path / "docs" / "index.md"
    assert _relative_link_target(document, "https://example.com/doc") is None
    assert _relative_link_target(document, "#section") is None
    assert _relative_link_target(document, "../ROADMAP.md#scope") == (
        tmp_path / "ROADMAP.md"
    ).resolve()
