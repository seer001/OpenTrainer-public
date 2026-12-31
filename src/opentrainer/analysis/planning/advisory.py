"""Advisories: what the athlete's context should make them aware of.

This module deliberately produces *messages*, not parameter changes. That
restraint is the finding, not a shortcut.

**Sex.** The measured differences are large and well documented — roughly 10-12%
in distance running, 12-15% in haemoglobin mass, a VO2max gap that shrinks to
about 5% once normalised to fat-free mass, and, in the direction most people
guess wrong, *less* fatigue in females at the same relative intensity during
isometric and slow dynamic work (Hunter & Senefeld 2024). What does not follow is
a different prescription: those authors document physiology and explicitly stop
short of recommending differential training. Menstrual-cycle-phase periodization
is not supported by studies meeting high methodological standards, and oral
contraceptive use showed no significant effect on resistance-training adaptation
in meta-analysis. So this engine does **not** scale a single training number by
sex, and says so where a user might expect otherwise.

Where sex *does* change something real is confidence and screening. 70.7% of
studies in the top sports medicine journals used male athletes only against 8.8%
female-only (Paul et al. 2023), so every reference value and prediction here
rests on a male-skewed base. And low energy availability — the driver of REDs and
of bone stress injury — warrants screening in athletes of both sexes, with female
athletes at particular risk of the bone outcomes.

An advisory that cannot change what the athlete does is noise. Each one below
either names a concrete action or names a specific uncertainty in a number the
interface already shows.
"""

from __future__ import annotations

from dataclasses import dataclass

from opentrainer.analysis.planning import evidence

SEVERITIES = ("info", "caution", "urgent")


@dataclass(frozen=True)
class AthleteContext:
    """Only what actually changes an advisory. Everything is optional."""

    sex: str | None = None  # "female" | "male" | "intersex" | None
    age: int | None = None
    hormonal_contraception: bool | None = None
    previous_injury_12mo: bool = False
    low_energy_availability_flags: int = 0  # count of REDs screening indicators


@dataclass(frozen=True)
class Advisory:
    id: str
    severity: str
    message: str  # Traditional Chinese; shown to the athlete
    action: str
    evidence_ids: tuple[str, ...]

    @property
    def evidence(self) -> tuple[evidence.Evidence, ...]:
        return evidence.resolve(self.evidence_ids)


def _a(**kwargs: object) -> Advisory:
    item = Advisory(**kwargs)  # type: ignore[arg-type]
    if item.severity not in SEVERITIES:
        raise ValueError(f"{item.id}: unknown severity {item.severity!r}")
    evidence.resolve(item.evidence_ids)  # raises on an unregistered citation
    return item


def prediction_confidence_note(context: AthleteContext) -> Advisory | None:
    """Say plainly whose data a prediction is built on."""
    if context.sex != "female":
        return None
    return _a(
        id="female_reference_base",
        severity="info",
        message=(
            "本系統的參考值與預測模型建立在以男性為主的文獻上：運動醫學主要期刊中"
            "70.7% 的研究只納入男性，只有 8.8% 只納入女性。這不改變你該怎麼練，"
            "但你看到的預測值不確定性比表面上大。"
        ),
        action="把預測當成範圍而不是數字；以自己的實測結果校準。",
        evidence_ids=("paul_2023_female_underrepresentation", "hunter_2024_sex_differences"),
    )


def cycle_periodization_note(context: AthleteContext) -> Advisory | None:
    """Explain a feature this engine deliberately does not have."""
    if context.sex != "female":
        return None
    return _a(
        id="no_cycle_periodization",
        severity="info",
        message=(
            "本系統不依月經週期階段調整課表。在方法學標準較高的研究中，週期階段對表現的"
            "影響小且不一致，證據不支持據此排課。**群體層級沒有效應不等於你個人沒有**"
            "——建議自行記錄，看自己的型態。"
        ),
        action="在訓練日誌記錄週期與症狀；若出現穩定型態，手動調整當週安排。",
        evidence_ids=("menstrual_2025_review",),
    )


def contraception_note(context: AthleteContext) -> Advisory | None:
    if not context.hormonal_contraception:
        return None
    return _a(
        id="hormonal_contraception_no_adjustment",
        severity="info",
        message=(
            "統合分析（8 篇、325 人）顯示口服避孕藥對肌肥大、爆發力與肌力的訓練適應"
            "都沒有顯著影響，因此本系統不因此調整任何數值。個體差異仍可能存在。"
        ),
        action="不需調整課表；若自覺有影響，記錄下來再判斷。",
        evidence_ids=("nolan_2024_hormonal_contraception",),
    )


def energy_availability_note(context: AthleteContext) -> Advisory | None:
    """The one place where escalation is the right response."""
    if context.low_energy_availability_flags <= 0:
        return None
    urgent = context.low_energy_availability_flags >= 2
    return _a(
        id="low_energy_availability",
        severity="urgent" if urgent else "caution",
        message=(
            "偵測到相對能量不足（REDs）的風險指標。低能量可用性會抑制骨形成與再塑，"
            "直接提高骨應力損傷風險，男女皆會發生，女性的骨骼後果風險更高。"
            "**這超出訓練排程能處理的範圍。**"
        ),
        action=(
            "本系統不做診斷。請由臨床人員以 IOC REDs CAT2 評估；在釐清之前不要提高訓練量。"
        ),
        evidence_ids=("mountjoy_2023_reds",),
    )


def previous_injury_note(context: AthleteContext) -> Advisory | None:
    if not context.previous_injury_12mo:
        return None
    return _a(
        id="previous_injury",
        severity="caution",
        message=(
            "過去 12 個月的傷病史是跑步傷害最一致的單一預測因子（勝算比 1.36–10.19）。"
            "訓練特徵是效果第二大的一群；生物力學因子研究最多，結論最不確定。"
        ),
        action=(
            "把單次課程的跳增看得比週總量重要；重量訓練是唯一有統合分析支持的預防手段"
            "（傷害降至三分之一以下，過度使用傷害約減半，且有劑量反應）。"
        ),
        evidence_ids=("correia_2024_rri_umbrella", "lauersen_2018_strength_prevention"),
    )


def masters_note(context: AthleteContext) -> Advisory | None:
    if context.age is None or context.age < 40:
        return None
    return _a(
        id="masters_volume_matters",
        severity="info",
        message=(
            "在資深組耐力運動員身上，每十年 VO₂max 的下降幅度從 −5% 到 −46% 不等，"
            "而且與**訓練量的變化**高度相關；停訓 12 週就可能掉 20%。"
        ),
        action="維持訓練頻率的優先序高於追求單次課程強度；中斷後盡快回到規律。",
        evidence_ids=("masters_vo2max_2022",),
    )


def overreaching_marker_note() -> Advisory:
    """A correction to a common misreading of this app's own readiness panel."""
    return _a(
        id="hrv_is_not_an_overreaching_detector",
        severity="info",
        message=(
            "HRV 適合用來調整「今天這一堂課」，不適合用來偵測累積的過度努力。"
            "一份系統性回顧發現能反映功能性過度努力的是功率輸出、次大強度心率、"
            "心率恢復、RPE 與情緒量表，而 **VO₂max 與 HRV 參數不能**。"
        ),
        action="判斷是否累積過勞時，看同強度下的心率漂移、配速對應心率、以及 RPE 趨勢。",
        evidence_ids=("roete_2021_overreaching_markers", "hrv_guided_meta_2021"),
    )


_BUILDERS = (
    energy_availability_note,
    previous_injury_note,
    prediction_confidence_note,
    cycle_periodization_note,
    contraception_note,
    masters_note,
)


def advisories(context: AthleteContext) -> tuple[Advisory, ...]:
    """All advisories that apply, most severe first."""
    out = [item for build in _BUILDERS if (item := build(context)) is not None]
    out.append(overreaching_marker_note())
    return tuple(sorted(out, key=lambda a: SEVERITIES.index(a.severity), reverse=True))


def scales_training_by_sex() -> bool:
    """Whether any training number in this engine is scaled by sex.

    Kept as a function so the answer is testable rather than a claim in a
    docstring. If this ever becomes True, the evidence for it has to arrive first.
    """
    return False
