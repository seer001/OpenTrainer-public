"""Vault export: a generated view that says it is generated, and links both ways."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from opentrainer.analysis.planning import evidence, knowledge, vault

AS_OF = date(2026, 8, 27)


@pytest.fixture
def rendered() -> dict[str, str]:
    return {item.relative_path: item.content for item in vault.render(AS_OF)}


def test_one_note_per_study_plus_topics_plus_a_hub(rendered: dict[str, str]) -> None:
    assert len(rendered) == len(knowledge.corpus()) + len(evidence.TOPICS) + 1
    assert f"{vault.HUB_TITLE}.md" in rendered
    for item in knowledge.corpus():
        assert f"studies/{item.id}.md" in rendered
    for topic in evidence.TOPICS:
        assert f"topics/{topic}.md" in rendered


def test_every_file_says_it_is_generated(rendered: dict[str, str]) -> None:
    # A derived copy that does not announce itself invites someone to edit it and
    # lose the edit on the next export.
    marker = vault.GENERATED_MARKER.split(": ")[1]
    for path, content in rendered.items():
        assert marker in content, path
        assert "請勿手動編輯" in content, path


def test_every_study_note_carries_the_source_link_and_the_caveat(
    rendered: dict[str, str],
) -> None:
    for item in knowledge.corpus():
        content = rendered[f"studies/{item.id}.md"]
        assert item.url in content
        assert item.citation in content
        assert item.caveat_zh in content
        assert "## 限制" in content


def test_a_study_note_keeps_the_original_alongside_the_gloss(
    rendered: dict[str, str],
) -> None:
    # The gloss is for reading; the original is what a claim gets checked against.
    item = evidence.get("taper_2023_meta")
    content = rendered[f"studies/{item.id}.md"]
    assert item.summary_zh in content
    assert item.claim in content
    assert item.caveat in content


def test_wiki_links_go_both_ways(rendered: dict[str, str]) -> None:
    # Otherwise an Obsidian graph shows 42 unconnected nodes.
    item = evidence.get("frandsen_2025_session_spike")
    study = rendered[f"studies/{item.id}.md"]
    for topic in item.topics:
        assert f"[[{vault.topic_title(topic)}]]" in study
        assert f"[[{vault.study_title(item)}]]" in rendered[f"topics/{topic}.md"]


def test_a_disagreement_is_visible_from_both_ends(rendered: dict[str, str]) -> None:
    for first, second in knowledge.contradictions():
        assert f"[[{vault.study_title(second)}]]" in rendered[f"studies/{first.id}.md"]


def test_every_wiki_link_points_at_a_note_the_export_creates(
    rendered: dict[str, str],
) -> None:
    import re

    titles = {vault.HUB_TITLE}
    titles |= {vault.topic_title(topic) for topic in evidence.TOPICS}
    titles |= {vault.study_title(item) for item in knowledge.corpus()}
    dangling = sorted(
        {
            link
            for content in rendered.values()
            for link in re.findall(r"\[\[([^\]]+)\]\]", content)
            if link not in titles and link != "OpenTrainer 與訓練規劃"
        }
    )
    assert dangling == []


def test_a_held_entry_says_so_rather_than_showing_an_empty_section(
    rendered: dict[str, str],
) -> None:
    held = knowledge.held_for_reference()[0]
    assert "僅供參考" in rendered[f"studies/{held.id}.md"]


def test_a_thin_topic_warns_in_the_note_itself(rendered: dict[str, str]) -> None:
    thin = knowledge.thin_topics()[0]
    assert "薄弱主題" in rendered[f"topics/{thin}.md"]


def test_an_empty_topic_still_gets_a_note(rendered: dict[str, str]) -> None:
    # Same reason coverage() lists empty topics: a tree of what exists cannot
    # show what is missing.
    for topic in evidence.TOPICS:
        assert f"topics/{topic}.md" in rendered


def test_frontmatter_carries_title_type_and_tags(rendered: dict[str, str]) -> None:
    for path, content in rendered.items():
        assert content.startswith("---\ntitle: "), path
        assert "\ntype: " in content.split("---")[1], path
        assert "\ntags:" in content.split("---")[1], path


# --- writing ---------------------------------------------------------------------


def test_write_creates_the_tree_and_is_idempotent(tmp_path: Path) -> None:
    first, _ = vault.write(tmp_path, AS_OF)
    before = {path: path.read_text(encoding="utf-8") for path in first}
    second, removed = vault.write(tmp_path, AS_OF)
    assert sorted(second) == sorted(first)
    assert removed == []
    assert {path: path.read_text(encoding="utf-8") for path in second} == before


def test_pruning_removes_a_stale_generated_note(tmp_path: Path) -> None:
    vault.write(tmp_path, AS_OF)
    stale = tmp_path / "studies" / "retracted_2019.md"
    stale.write_text(
        f"---\ntitle: x\n---\n[{vault.GENERATED_MARKER}]\n", encoding="utf-8"
    )
    _, removed = vault.write(tmp_path, AS_OF)
    assert stale in removed
    assert not stale.exists()


def test_pruning_leaves_a_hand_written_note_alone(tmp_path: Path) -> None:
    # Regenerating must not delete something a person put here on purpose.
    vault.write(tmp_path, AS_OF)
    mine = tmp_path / "我的筆記.md"
    mine.write_text("---\ntitle: 我的筆記\n---\n自己寫的想法。\n", encoding="utf-8")
    _, removed = vault.write(tmp_path, AS_OF)
    assert mine.exists()
    assert mine not in removed


def test_render_touches_no_filesystem(tmp_path: Path) -> None:
    vault.render(AS_OF)
    assert list(tmp_path.iterdir()) == []
