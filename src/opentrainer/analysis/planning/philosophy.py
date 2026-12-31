"""Training philosophies — named parameter sets that drive the scheduler.

ADR-0012 made every scheduling decision a parameter. This module supplies those
parameters as coherent, citable *sets* rather than loose constants, so that
choosing "polarized" or "Norwegian threshold" changes the plan the way a coach
changing approach would: distribution, quality type, session count, deload rule
and taper all move together, and each carries the evidence it rests on.

The honest starting point is Rosenblat et al. (2025), a network meta-analysis of
individual participant data that found **no significant ranking** between the
distribution models for VO2max or time-trial performance. That result is why this
module offers a menu instead of a winner. Its exploratory subgroups — competitive
athletes tending to respond to polarized, recreational athletes to pyramidal —
drive the *recommendation order*, never a lock.

Two consequences worth stating plainly:

* A philosophy is a hypothesis about one athlete, in Kiely's sense. `recommend`
  ranks; it does not decide. The athlete chooses, and may choose against the
  ranking.
* Nothing here claims a philosophy is better than another in general. The
  differences that ARE well supported are narrower and mostly about mechanism:
  taper cuts volume and not intensity; heavy strength beats plyometric for
  running economy; short intervals accumulate more time near VO2max.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from opentrainer.analysis.planning import evidence

PHASES = ("base", "build", "peak", "taper")


@dataclass(frozen=True)
class PhaseIntent:
    """What one phase is trying to be, under one philosophy."""

    distribution: Mapping[str, float]  # z1/z2/z3 share of training TIME
    quality_slots: int
    z2_type: str
    z3_type: str


@dataclass(frozen=True)
class DeloadPolicy:
    """How recovery weeks are triggered and what they change.

    `mode="hybrid"` is the default because the two lines of evidence point in
    different directions: a calendar deload applied to an athlete who is not
    fatigued cost strength gains (deload_2024_rct), while accumulated fatigue
    left unaddressed is what non-functional overreaching is. A scheduled deload
    as a backstop, which readiness can pull earlier, satisfies both.
    """

    mode: str  # "scheduled" | "reactive" | "hybrid"
    every_n_weeks: int | None
    long_scale: float
    drop_quality: bool
    # Composition does most of the work; this keeps a recovery week from being
    # the longest week of the block.
    volume_scale: float = 0.85


@dataclass(frozen=True)
class TaperPolicy:
    """Volume falls, intensity and frequency do not (taper_2023_meta)."""

    volume_scale: tuple[float, ...]  # index 0 furthest from race, last = race week
    hold_intensity: bool
    hold_frequency: bool


@dataclass(frozen=True)
class StrengthPolicy:
    """Strength work alongside endurance. Not scheduled by this engine yet —
    surfaced as a prescription the athlete places themselves."""

    sessions_per_week: int
    emphasis: str  # "heavy" | "plyometric" | "mixed" | "muscular_endurance"
    min_hours_from_endurance: float
    note: str


@dataclass(frozen=True)
class Applicability:
    """When this philosophy is a defensible choice — used to rank, not to forbid."""

    min_weekly_hours: float | None
    max_weekly_hours: float | None
    min_sessions_per_week: int
    sports: frozenset[str] | None  # None = any
    calibre: frozenset[str]  # "recreational" | "competitive"


@dataclass(frozen=True)
class Philosophy:
    id: str
    name: str  # Traditional Chinese, shown in the interface
    summary: str
    phases: Mapping[str, PhaseIntent]
    deload: DeloadPolicy
    taper: TaperPolicy
    strength: StrengthPolicy
    applies: Applicability
    evidence_ids: tuple[str, ...]
    rationale: str
    tradeoff: str  # what the athlete gives up by choosing this

    def intent(self, phase_type: str) -> PhaseIntent:
        return self.phases.get(phase_type, self.phases["base"])

    @property
    def evidence(self) -> tuple[evidence.Evidence, ...]:
        return evidence.resolve(self.evidence_ids)

    @property
    def evidence_strength(self) -> str:
        return evidence.strongest(self.evidence_ids)


def _dist(z1: float, z2: float, z3: float) -> Mapping[str, float]:
    total = z1 + z2 + z3
    if abs(total - 100.0) > 1e-6:
        raise ValueError(f"distribution must sum to 100, got {total}")
    return MappingProxyType({"z1": z1 / 100.0, "z2": z2 / 100.0, "z3": z3 / 100.0})


# Taper table: the final entry is race week. 0.45 is a 55% volume cut, inside the
# 41-60% band the taper meta-analysis found effective; the ramp down covers the
# 8-14 day window that produced the largest effect.
_STANDARD_TAPER = TaperPolicy(
    volume_scale=(0.75, 0.60, 0.45), hold_intensity=True, hold_frequency=True
)
_HYBRID_DELOAD = DeloadPolicy(
    mode="hybrid", every_n_weeks=4, long_scale=0.7, drop_quality=True
)
# Heavy, near-maximal, twice weekly, kept away from the endurance session.
_ENDURANCE_STRENGTH = StrengthPolicy(
    sessions_per_week=2,
    emphasis="heavy",
    min_hours_from_endurance=6.0,
    note=(
        "重量訓練以大重量為主（≥90% 1RM 或 ≤4RM），至少持續 10 週才看得到跑步經濟性的改變。"
        "與耐力課至少間隔 6 小時；跑步造成的干擾比自行車大。"
    ),
)


_CATALOGUE: tuple[Philosophy, ...] = (
    Philosophy(
        id="pyramidal_to_polarized",
        name="序列式（金字塔 → 兩極化）",
        summary="基礎期以中低強度堆量，接近比賽時把中強度換成高強度。",
        phases=MappingProxyType(
            {
                "base": PhaseIntent(_dist(82, 13, 5), 1, "tempo", "reps"),
                "build": PhaseIntent(_dist(80, 10, 10), 2, "tempo", "vo2"),
                "peak": PhaseIntent(_dist(78, 5, 17), 2, "cruise", "vo2"),
                "taper": PhaseIntent(_dist(80, 5, 15), 1, "cruise", "vo2"),
            }
        ),
        deload=_HYBRID_DELOAD,
        taper=_STANDARD_TAPER,
        strength=_ENDURANCE_STRENGTH,
        applies=Applicability(None, None, 3, None, frozenset({"recreational", "competitive"})),
        evidence_ids=(
            "frontiers_2025_tid_models",
            "rosenblat_2025_tid_nma",
            "oliveira_2024_polarized_meta",
            "taper_2023_meta",
        ),
        rationale=(
            "把兩個模型當成階段而不是陣營。金字塔在基礎期讓中強度承擔堆量，兩極化在接近比賽時"
            "把時間讓給高強度。這個順序在一項 60 人的試驗中產生了最大的 5 公里進步（1.5%），也"
            "同時符合 Rosenblat 網絡統合分析「模型之間沒有顯著排序」的結論——因為它沒有押注在"
            "任何一個模型上。"
        ),
        tradeoff="沒有任何一個階段把單一模型做到極致；追求極端刺激的人會覺得不夠。",
    ),
    Philosophy(
        id="pyramidal",
        name="金字塔",
        summary="低強度為主，中強度多於高強度，全年維持同一形狀。",
        phases=MappingProxyType(
            {
                "base": PhaseIntent(_dist(84, 12, 4), 1, "tempo", "reps"),
                "build": PhaseIntent(_dist(80, 13, 7), 2, "tempo", "vo2"),
                "peak": PhaseIntent(_dist(78, 13, 9), 2, "cruise", "vo2"),
                "taper": PhaseIntent(_dist(80, 12, 8), 1, "cruise", "vo2"),
            }
        ),
        deload=_HYBRID_DELOAD,
        taper=_STANDARD_TAPER,
        strength=_ENDURANCE_STRENGTH,
        applies=Applicability(None, None, 3, None, frozenset({"recreational"})),
        evidence_ids=(
            "rosenblat_2025_tid_nma",
            "frontiers_2025_tid_models",
            "swimming_tid_review",
        ),
        rationale=(
            "Rosenblat 網絡統合分析的探索性次群組顯示，休閒級運動員對金字塔的反應較好。它的"
            "中強度比重也讓每小時的訓練效益高於嚴格兩極化，對時間有限的人比較划算。"
        ),
        tradeoff="高強度刺激較少，接近比賽時可能缺少最後一段速度。次群組結論是探索性的，不是主要結果。",
    ),
    Philosophy(
        id="polarized",
        name="兩極化",
        summary="幾乎只有很輕與很重兩種課，刻意避開中間強度。",
        phases=MappingProxyType(
            {
                "base": PhaseIntent(_dist(85, 8, 7), 1, "tempo", "vo2"),
                "build": PhaseIntent(_dist(80, 5, 15), 2, "cruise", "vo2"),
                "peak": PhaseIntent(_dist(78, 4, 18), 2, "cruise", "vo2"),
                "taper": PhaseIntent(_dist(80, 5, 15), 1, "cruise", "vo2"),
            }
        ),
        deload=_HYBRID_DELOAD,
        taper=_STANDARD_TAPER,
        strength=_ENDURANCE_STRENGTH,
        applies=Applicability(4.0, None, 4, None, frozenset({"competitive"})),
        evidence_ids=(
            "oliveira_2024_polarized_meta",
            "rosenblat_2025_tid_nma",
            "frontiers_2025_tid_models",
            "interval_review_2024",
        ),
        rationale=(
            "統合分析顯示兩極化對 VO2peak 有小幅優勢（SMD 0.24），且 Rosenblat 的次群組顯示"
            "競技級運動員反應較好。高強度課採短間歇，因為短間歇累積的 ≥90% VO2max 時間比"
            "等強度的長間歇多。"
        ),
        tradeoff=(
            "VO2peak 的優勢在 12 週以上的介入會消失，而且從未延伸到計時表現。低訓練量的人"
            "把 80% 的時間放在很輕的強度，總刺激可能不足。"
        ),
    ),
    Philosophy(
        id="threshold_norwegian",
        name="閾值密集（挪威式）",
        summary="高頻率、嚴格控制強度的閾值課，靠次數而不是單次強度累積刺激。",
        phases=MappingProxyType(
            {
                "base": PhaseIntent(_dist(85, 13, 2), 2, "cruise", "reps"),
                "build": PhaseIntent(_dist(82, 15, 3), 3, "cruise", "vo2"),
                "peak": PhaseIntent(_dist(80, 14, 6), 3, "cruise", "vo2"),
                "taper": PhaseIntent(_dist(82, 13, 5), 2, "cruise", "vo2"),
            }
        ),
        deload=_HYBRID_DELOAD,
        taper=_STANDARD_TAPER,
        strength=_ENDURANCE_STRENGTH,
        applies=Applicability(6.0, None, 6, None, frozenset({"competitive"})),
        evidence_ids=("frontiers_2025_tid_models", "kiely_2018_periodization"),
        rationale=(
            "把閾值刺激拆成多次、每次都控制在不產生過度乳酸堆積的強度，藉此累積遠多於一般"
            "課表的閾值時間。這是目前菁英中長跑最受注意的做法。"
        ),
        tradeoff=(
            "**這是本系統中證據最薄弱的選項。** 它的公開描述多來自菁英選手的訓練紀錄與教練"
            "敘述，沒有對照試驗支持。它也預設你能量測強度（乳酸或可靠的心率閾值），否則"
            "「控制強度」會變成猜測，而猜錯就是灰色地帶訓練。需要每週至少 6 次課。"
        ),
    ),
    Philosophy(
        id="sweetspot_compressed",
        name="甜蜜點（時間壓縮）",
        summary="時間很少時，把大部分課放在中高強度以換取每小時最大效益。",
        phases=MappingProxyType(
            {
                "base": PhaseIntent(_dist(70, 27, 3), 2, "sweetspot", "reps"),
                "build": PhaseIntent(_dist(68, 27, 5), 2, "sweetspot", "vo2"),
                "peak": PhaseIntent(_dist(68, 22, 10), 2, "threshold", "vo2"),
                "taper": PhaseIntent(_dist(72, 20, 8), 1, "threshold", "vo2"),
            }
        ),
        deload=DeloadPolicy(mode="hybrid", every_n_weeks=3, long_scale=0.7, drop_quality=True),
        taper=_STANDARD_TAPER,
        strength=StrengthPolicy(
            sessions_per_week=1,
            emphasis="heavy",
            min_hours_from_endurance=6.0,
            note="時間有限時仍保留一次大重量訓練；它對經濟性的效益不需要很多次數。",
        ),
        applies=Applicability(None, 6.0, 3, None, frozenset({"recreational", "competitive"})),
        evidence_ids=("frontiers_2025_tid_models", "kiely_2018_periodization"),
        rationale=(
            "訓練量低的運動員本來就會自然落在接近閾值的分佈——每年約 350 小時的族群通常呈現"
            "閾值型態，要到 750 小時以上才會轉向兩極化或金字塔。時間是瓶頸的時候，中高強度"
            "的每小時刺激高於輕鬆有氧。"
        ),
        tradeoff=(
            "**這是短期工具，不是常年做法。** 長期停在中高強度就是灰色地帶訓練：不夠輕鬆到"
            "能恢復，也不夠重到能產生高強度適應。減量週因此設為每 3 週一次而非 4 週。"
        ),
    ),
    Philosophy(
        id="mountain_vertical",
        name="山地垂直",
        summary="以爬升量而非配速為主軸，並刻意安排下坡承受離心負荷。",
        phases=MappingProxyType(
            {
                "base": PhaseIntent(_dist(86, 11, 3), 1, "tempo", "reps"),
                "build": PhaseIntent(_dist(82, 12, 6), 2, "tempo", "climb"),
                "peak": PhaseIntent(_dist(80, 10, 10), 2, "tempo", "climb"),
                "taper": PhaseIntent(_dist(82, 10, 8), 1, "tempo", "climb"),
            }
        ),
        deload=_HYBRID_DELOAD,
        taper=_STANDARD_TAPER,
        strength=StrengthPolicy(
            sessions_per_week=2,
            emphasis="mixed",
            min_hours_from_endurance=6.0,
            note=(
                "大重量下肢訓練加上離心負荷（下坡、負重下降）。負重上坡從體重 10% 起，"
                "最多到 20%。"
            ),
        ),
        applies=Applicability(
            None, None, 3, frozenset({"trail_running", "hiking", "mountaineering"}),
            frozenset({"recreational", "competitive"}),
        ),
        evidence_ids=("uphill_downhill_2025", "load_carriage_2022", "durability_2025"),
        rationale=(
            "上坡與下坡是兩個不同的問題：上坡受限於有氧與機械成本，下坡受限於離心收縮造成的"
            "肌肉損傷。下坡的適應來自「重複回合效應」——一次離心暴露就能對之後的暴露產生長期"
            "保護，所以下坡準備需要的是接觸次數而不是強度。坡度與負重對生理負荷是相乘而非"
            "相加，所以爬升與背負要分開計畫。"
        ),
        tradeoff=(
            "以爬升為主軸會犧牲平路速度。下坡課的最適劑量目前沒有定論，本系統採取保守的"
            "低強度、高頻率暴露。"
        ),
    ),
    Philosophy(
        id="hybrid_strength",
        name="混合體能（HYROX 型）",
        summary="耐力仍是主體，但重量與功能性動作是必要成分而非附加。",
        phases=MappingProxyType(
            {
                "base": PhaseIntent(_dist(78, 15, 7), 2, "tempo", "vo2"),
                "build": PhaseIntent(_dist(74, 16, 10), 2, "threshold", "vo2"),
                "peak": PhaseIntent(_dist(70, 16, 14), 3, "threshold", "vo2"),
                "taper": PhaseIntent(_dist(75, 13, 12), 2, "threshold", "vo2"),
            }
        ),
        deload=_HYBRID_DELOAD,
        taper=_STANDARD_TAPER,
        strength=StrengthPolicy(
            sessions_per_week=3,
            emphasis="mixed",
            min_hours_from_endurance=6.0,
            note=(
                "大重量加上功能性肌耐力（推拉雪橇、負重行走、壺鈴）。同一天做時把重量放在"
                "耐力課之前。高強度課之後給 48–72 小時恢復。"
            ),
        ),
        applies=Applicability(
            4.0, None, 4, None, frozenset({"recreational", "competitive"})
        ),
        evidence_ids=("villarroel_2025_hybrid", "brandt_2025_hyrox", "concurrent_sequence",
                      "eihara_2022_strength_re"),
        rationale=(
            "HYROX 看起來像肌力賽事，資料說它不是：平均完賽約 86.5 分鐘，其中超過 50 分鐘"
            "在跑步，約 80% 的比賽時間落在很高的心率區間，而完賽時間與 VO2max 呈負相關"
            "（r = −0.72）。所以耐力仍是主軸，重量訓練的角色是讓功能性站點不至於摧毀後續的跑步。"
        ),
        tradeoff=(
            "**這是本系統中最新、證據最少的領域。** HYROX 專屬研究很少，多數資料來自 CrossFit "
            "族群，且很少按性別或訓練程度分層。並行訓練的干擾效應真實存在，跑步的干擾又比"
            "自行車大。"
        ),
    ),
)

BY_ID: Mapping[str, Philosophy] = MappingProxyType({p.id: p for p in _CATALOGUE})
DEFAULT_ID = "pyramidal_to_polarized"


def get(philosophy_id: str) -> Philosophy:
    try:
        return BY_ID[philosophy_id]
    except KeyError:
        raise KeyError(f"unknown philosophy {philosophy_id!r}") from None


def default() -> Philosophy:
    return BY_ID[DEFAULT_ID]


def catalogue() -> tuple[Philosophy, ...]:
    return _CATALOGUE


@dataclass(frozen=True)
class Recommendation:
    philosophy: Philosophy
    score: float
    reasons: tuple[str, ...]
    warnings: tuple[str, ...]


def recommend(
    *,
    weekly_hours: float,
    sessions_per_week: int,
    sport: str,
    calibre: str = "recreational",
) -> tuple[Recommendation, ...]:
    """Rank the catalogue for one athlete's situation, best first.

    This ranks; it does not choose. Every philosophy stays selectable, because
    the strongest evidence available (Rosenblat 2025) found no significant
    ranking between distribution models — and because an athlete may have
    reasons the inputs here do not carry.
    """
    out: list[Recommendation] = []
    for item in _CATALOGUE:
        score = 1.0
        reasons: list[str] = []
        warnings: list[str] = []
        applies = item.applies

        if applies.sports is not None:
            if sport in applies.sports:
                score += 2.0
                reasons.append(f"專為 {sport} 設計")
            else:
                score -= 2.5
                warnings.append("這套哲學是為山地運動設計的")
        if applies.min_weekly_hours is not None and weekly_hours < applies.min_weekly_hours:
            score -= 1.5
            warnings.append(
                f"建議每週至少 {applies.min_weekly_hours:.0f} 小時，你目前是 {weekly_hours:.1f}"
            )
        if applies.max_weekly_hours is not None:
            if weekly_hours <= applies.max_weekly_hours:
                score += 1.0
                reasons.append(f"適用於每週 {applies.max_weekly_hours:.0f} 小時以下")
            else:
                score -= 1.5
                warnings.append("你的訓練時間已經足夠，不需要用壓縮強度換效率")
        if sessions_per_week < applies.min_sessions_per_week:
            score -= 1.5
            warnings.append(
                f"需要每週至少 {applies.min_sessions_per_week} 次課，你目前是 {sessions_per_week}"
            )
        if calibre in applies.calibre:
            score += 1.0
            reasons.append(
                "統合分析的次群組顯示競技級運動員對此反應較好"
                if calibre == "competitive"
                else "統合分析的次群組顯示休閒級運動員對此反應較好"
            )
        # Evidence quality is a tiebreaker, not a veto: a well-evidenced but
        # unsuitable philosophy should still rank below a suitable weaker one.
        score += {"strong": 0.5, "moderate": 0.3, "limited": 0.1, "emerging": 0.0, "none": 0.0}[
            item.evidence_strength
        ]
        if item.evidence_strength in ("limited", "emerging"):
            warnings.append("這套哲學的證據等級偏低，見說明中的取捨")
        out.append(Recommendation(item, score, tuple(reasons), tuple(warnings)))
    return tuple(sorted(out, key=lambda r: (-r.score, r.philosophy.id)))
