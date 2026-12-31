"""Export the evidence corpus as a linked Markdown note tree.

The repo stays the single source of truth. These notes are a *generated view* —
regenerating overwrites them, so nothing here should be hand-edited and every
file says so in its own frontmatter. That is the only honest way to have the
same knowledge in two places: one of them has to be derived, and it has to
announce that it is.

Shape:

    <root>/
      運動科學知識庫.md            hub: what this is, how it is generated
      topics/<topic>.md            one per topic, links to its studies
      studies/<id>.md              one per study, links to its topics

Wiki-links go both ways so an Obsidian graph shows topic-to-study structure
rather than 42 unconnected nodes. Frontmatter follows the vault's own
conventions (title / type / tags) so Markdown knowledge tools can index them
note.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from opentrainer.analysis.planning import evidence, knowledge
from opentrainer.analysis.planning.evidence import Evidence

HUB_TITLE = "運動科學知識庫"
GENERATED_MARKER = "generated-by: opentrainer knowledge export"

TOPIC_ZH: dict[str, str] = {
    "intensity_distribution": "強度分佈",
    "periodization": "週期化",
    "interval_prescription": "間歇處方",
    "taper": "賽前減量",
    "deload": "減量週",
    "strength": "重量訓練",
    "cross_training": "交叉訓練",
    "injury": "傷病",
    "injury_prevention": "傷害預防",
    "return_to_sport": "回歸訓練",
    "load_monitoring": "負荷監控",
    "autoregulation": "自主調節",
    "sex_differences": "性別差異",
    "energy_availability": "能量可用性",
    "sleep": "睡眠",
    "nutrition": "營養",
    "environment": "環境適應",
    "ageing": "年齡",
    "equipment": "裝備",
    "recovery_modalities": "恢復手段",
    "performance_modelling": "表現模型",
    "endurance_determinants": "耐力決定因素",
    "sport_specific": "專項",
    "research_quality": "研究品質",
}
SPORT_ZH: dict[str, str] = {
    "any": "通用",
    "running": "跑步",
    "trail_running": "越野跑",
    "cycling": "自行車",
    "swimming": "游泳",
    "hiking": "健行",
    "hybrid": "混合體能",
    "strength": "重量訓練",
}
DESIGN_ZH: dict[str, str] = {
    "network_meta_analysis": "網絡統合分析",
    "meta_analysis": "統合分析",
    "systematic_review": "系統性回顧",
    "scoping_review": "範疇回顧",
    "rct": "隨機對照試驗",
    "observational": "觀察性研究",
    "narrative_review": "敘述性回顧",
}
STRENGTH_ZH: dict[str, str] = {
    "strong": "強",
    "moderate": "中等",
    "limited": "有限",
    "emerging": "初步",
    "none": "無",
}


def topic_title(topic: str) -> str:
    return f"運動科學 — {TOPIC_ZH.get(topic, topic)}"


def study_title(item: Evidence) -> str:
    return item.title_zh or item.id


@dataclass(frozen=True)
class VaultFile:
    relative_path: str
    content: str


def _frontmatter(title: str, note_type: str, tags: list[str]) -> str:
    lines = ["---", f"title: {title}", f"type: {note_type}", "tags:"]
    lines += [f"- {tag}" for tag in tags]
    lines += ["---", ""]
    return "\n".join(lines)


def _study_note(item: Evidence, as_of: date) -> VaultFile:
    tags = ["sports-science", "generated", *item.topics]
    body = [
        _frontmatter(study_title(item), "note", tags),
        f"# {study_title(item)}",
        "",
        "> [!info] 這是產生的筆記，請勿手動編輯。"
        f"來源：`analysis/planning/evidence.py`（{item.id}）",
        "",
        "## 發現",
        "",
        item.summary_zh or item.claim,
        "",
        "## 研究對象",
        "",
        item.population_zh or item.population,
        "",
        "## 限制",
        "",
        f"> {item.caveat_zh or item.caveat}",
        "",
        "## 本系統的應用",
        "",
    ]
    if item.informs:
        body += [f"- `{name}`" for name in item.informs]
    else:
        body.append("僅供參考——已讀、已記錄，刻意沒有接到任何排課參數。")
    body += [
        "",
        "## 出處",
        "",
        f"- {item.citation}",
        f"- <{item.url}>",
        "",
        "### 原文（發現）",
        "",
        item.claim,
        "",
        "### 原文（限制）",
        "",
        item.caveat,
        "",
        "## Observations",
        "",
        f"- [study_id] {item.id}",
        f"- [year] {item.year}",
        f"- [design] {DESIGN_ZH.get(item.design, item.design)}",
        f"- [evidence_strength] {STRENGTH_ZH.get(item.strength, item.strength)}",
        f"- [sports] {'、'.join(SPORT_ZH.get(s, s) for s in item.sports)}",
        f"- [drives_a_parameter] {'yes' if item.drives_a_parameter else 'no'}",
        f"- [as_of] {as_of.isoformat()}",
        f"- [{GENERATED_MARKER.split(': ')[0]}] {GENERATED_MARKER.split(': ')[1]}",
        "",
        "## Relations",
        "",
        f"- part_of [[{HUB_TITLE}]]",
    ]
    body += [f"- topic [[{topic_title(topic)}]]" for topic in item.topics]
    # A disagreement is only visible in a graph if both ends point at it.
    body += [
        f"- disagrees_with [[{study_title(evidence.get(other))}]]"
        for other in item.contradicts
    ]
    return VaultFile(f"studies/{item.id}.md", "\n".join(body) + "\n")


def _topic_note(topic: str, items: tuple[Evidence, ...], as_of: date) -> VaultFile:
    row = next(r for r in knowledge.coverage() if r.topic == topic)
    thin = "是" if row.is_thin else "否"
    body = [
        _frontmatter(topic_title(topic), "note", ["sports-science", "generated", topic]),
        f"# {topic_title(topic)}",
        "",
        "> [!info] 這是產生的筆記，請勿手動編輯。來源：`analysis/planning/evidence.py`",
        "",
        f"共 {row.count} 筆研究，其中 {row.applied} 筆驅動排課參數。"
        f"最佳證據等級：{STRENGTH_ZH.get(row.best_strength, row.best_strength)}。",
        "",
    ]
    if row.is_thin:
        body += [
            "> [!warning] 這是薄弱主題",
            "> 只有一筆研究，或最佳證據等級只到「有限」。"
            "由它驅動的參數比表面上脆弱。",
            "",
        ]
    body += ["## 研究", ""]
    for item in items:
        marker = "" if item.drives_a_parameter else "（僅供參考）"
        body.append(
            f"- [[{study_title(item)}]] — "
            f"{STRENGTH_ZH.get(item.strength, item.strength)}／{item.year}{marker}"
        )
    if not items:
        body.append("目前沒有登錄任何研究。")
    body += [
        "",
        "## Observations",
        "",
        f"- [topic] {topic}",
        f"- [entry_count] {row.count}",
        f"- [applied_count] {row.applied}",
        f"- [best_strength] {row.best_strength}",
        f"- [is_thin] {thin}",
        f"- [as_of] {as_of.isoformat()}",
        f"- [{GENERATED_MARKER.split(': ')[0]}] {GENERATED_MARKER.split(': ')[1]}",
        "",
        "## Relations",
        "",
        f"- part_of [[{HUB_TITLE}]]",
    ]
    return VaultFile(f"topics/{topic}.md", "\n".join(body) + "\n")


def _hub_note(as_of: date) -> VaultFile:
    stats = knowledge.summary()
    rows = knowledge.coverage()
    body = [
        _frontmatter(HUB_TITLE, "index", ["sports-science", "generated", "index"]),
        f"# {HUB_TITLE}",
        "",
        "> [!info] 這整棵樹是產生的，請勿手動編輯。",
        "> 真實來源是 OpenTrainer repo 的 `analysis/planning/evidence.py`；",
        "> 重新產生會覆蓋這裡的所有檔案。要修改內容請改 repo，再重跑",
        "> `opentrainer knowledge export`。",
        "",
        "訓練計畫每一個排課數字的證據來源。每一筆研究都附原始連結、繁體中文摘要、"
        "原文，以及**該研究作者自己陳述的限制**。",
        "",
        "## 現況",
        "",
        f"- {stats.entries} 筆研究，{stats.oldest_year}–{stats.newest_year}",
        f"- {stats.applied} 筆驅動排課參數，{stats.held} 筆僅供參考",
        f"- 主題覆蓋 {stats.topics_covered}／{stats.topics_total}，"
        f"其中 {len(stats.thin_topics)} 個薄弱",
        f"- 記錄在案的分歧 {stats.contradictions} 組",
        "",
        "## 為什麼保留用不到的研究",
        "",
        f"{stats.held} 筆條目刻意沒有接到任何參數。語料庫如果每一筆都剛好支持某個參數，"
        "那它只留下了方便的發現。",
        "",
        "## 主題",
        "",
        "| 主題 | 研究數 | 最佳證據 | 已驅動參數 |",
        "|---|---|---|---|",
    ]
    for row in rows:
        flag = " ⚠️薄弱" if row.is_thin else ""
        body.append(
            f"| [[{topic_title(row.topic)}]]{flag} | {row.count} | "
            f"{STRENGTH_ZH.get(row.best_strength, row.best_strength)} | {row.applied} |"
        )
    body += ["", "## 記錄在案的分歧", "", "記錄分歧，不裁決分歧。", ""]
    for first, second in knowledge.contradictions():
        body.append(f"- [[{study_title(first)}]] ⟷ [[{study_title(second)}]]")
    body += [
        "",
        "## Observations",
        "",
        "- [status] authoritative",
        "- [scope] OpenTrainer 排課參數的運動科學證據語料庫（由 repo 產生）",
        f"- [as_of] {as_of.isoformat()}",
        "- [refresh_rule] repo 的 evidence.py 變動後重跑 opentrainer knowledge export",
        "- [member_type] note",
        f"- [entry_count] {stats.entries}",
        f"- [{GENERATED_MARKER.split(': ')[0]}] {GENERATED_MARKER.split(': ')[1]}",
        "",
        "## Relations",
        "",
        "- produced_by [[OpenTrainer 與訓練規劃]]",
    ]
    return VaultFile("運動科學知識庫.md", "\n".join(body) + "\n")


def render(as_of: date) -> tuple[VaultFile, ...]:
    """Every file the export would write, without touching the filesystem."""
    files = [_hub_note(as_of)]
    for topic in evidence.TOPICS:
        items = knowledge.search(topic=topic)
        files.append(_topic_note(topic, items, as_of))
    files.extend(_study_note(item, as_of) for item in knowledge.corpus())
    return tuple(files)


def write(root: Path, as_of: date, *, prune: bool = True) -> tuple[list[Path], list[Path]]:
    """Write the tree under ``root``. Returns (written, removed).

    ``prune`` removes generated files that no longer correspond to an entry —
    but only files this exporter wrote, identified by their own marker. A note
    someone added by hand is left alone rather than deleted by a regeneration
    they did not expect.
    """
    files = render(as_of)
    expected = {root / item.relative_path for item in files}
    written: list[Path] = []
    for item in files:
        path = root / item.relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(item.content, encoding="utf-8")
        written.append(path)

    removed: list[Path] = []
    if prune and root.exists():
        for path in sorted(root.rglob("*.md")):
            if path in expected:
                continue
            try:
                if GENERATED_MARKER.split(": ")[1] in path.read_text(encoding="utf-8"):
                    path.unlink()
                    removed.append(path)
            except OSError:
                continue
    return written, removed
