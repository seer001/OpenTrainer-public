"""Citable evidence behind every planning parameter.

This is a registry, not prose. Each philosophy in `philosophy.py` names the
entries that justify its numbers, so a prescription on screen can be traced back
to the study it came from — and so a number nobody can source is visible as such.

Three rules kept this honest:

* **Record what the study found, not what it is used for.** `claim` is the
  finding; whether that finding should drive a parameter is the philosophy's
  argument, made in `philosophy.py`.
* **`caveat` is mandatory.** Every entry carries the limitation its own authors
  stated. A registry that only records conclusions launders uncertainty.
* **`strength` grades the design, not the appeal of the result.** A network
  meta-analysis reporting "no difference" outranks a mechanistic story.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

DESIGNS = (
    "network_meta_analysis",
    "meta_analysis",
    "systematic_review",
    "scoping_review",
    "rct",
    "observational",
    "narrative_review",
)
# How much a single entry may move a parameter. "emerging" means the question is
# real and the answer is not settled — usable as a default, never as a claim.
STRENGTHS = ("strong", "moderate", "limited", "emerging")

# Controlled vocabulary. A closed list is what makes coverage measurable: an
# open one would let a thin area hide behind a topic nobody else uses.
TOPICS = (
    "intensity_distribution",
    "periodization",
    "interval_prescription",
    "taper",
    "deload",
    "strength",
    "cross_training",
    "injury",
    "injury_prevention",
    "return_to_sport",
    "load_monitoring",
    "autoregulation",
    "sex_differences",
    "energy_availability",
    "sleep",
    "nutrition",
    "environment",
    "ageing",
    "equipment",
    "recovery_modalities",
    "performance_modelling",
    "endurance_determinants",
    "sport_specific",
    "research_quality",
)
SPORTS = (
    "any",
    "running",
    "trail_running",
    "cycling",
    "swimming",
    "hiking",
    "hybrid",
    "strength",
)


@dataclass(frozen=True)
class Evidence:
    id: str
    citation: str
    url: str
    design: str
    strength: str
    claim: str
    population: str
    caveat: str
    year: int = 0
    topics: tuple[str, ...] = ()
    sports: tuple[str, ...] = ("any",)
    # What this entry actually drives. An empty tuple means "held for reference":
    # read, recorded, and deliberately not wired to anything. Making that state
    # explicit is the point — a knowledge base whose every entry drives a
    # parameter is a knowledge base that only kept the convenient findings.
    informs: tuple[str, ...] = ()
    # Entries this one disagrees with. Recorded rather than resolved.
    contradicts: tuple[str, ...] = ()
    # Traditional Chinese gloss for the reader-facing page. The English `claim`
    # and `caveat` remain authoritative — these are for reading, not for citing,
    # and a page that glossed the finding but left the limitation in another
    # language would be worse than one that translated neither.
    # A short readable name. Wiki-links and an Obsidian graph are unreadable
    # without one, and a card headed by a full citation is unreadable too.
    title_zh: str = ""
    summary_zh: str = ""
    caveat_zh: str = ""
    population_zh: str = ""

    @property
    def drives_a_parameter(self) -> bool:
        return bool(self.informs)


def _e(**kwargs: object) -> Evidence:
    item = Evidence(**kwargs)  # type: ignore[arg-type]
    if item.design not in DESIGNS:
        raise ValueError(f"{item.id}: unknown design {item.design!r}")
    if item.strength not in STRENGTHS:
        raise ValueError(f"{item.id}: unknown strength {item.strength!r}")
    if not item.caveat:
        raise ValueError(f"{item.id}: every entry must state its own limitation")
    if not item.topics:
        raise ValueError(f"{item.id}: every entry must be filed under at least one topic")
    for topic in item.topics:
        if topic not in TOPICS:
            raise ValueError(f"{item.id}: unknown topic {topic!r}")
    for sport in item.sports:
        if sport not in SPORTS:
            raise ValueError(f"{item.id}: unknown sport {sport!r}")
    if not 1990 <= item.year <= 2100:
        raise ValueError(f"{item.id}: implausible year {item.year!r}")
    glossed = {
        bool(item.title_zh),
        bool(item.summary_zh),
        bool(item.caveat_zh),
        bool(item.population_zh),
    }
    if len(glossed) > 1:
        raise ValueError(
            f"{item.id}: a half-translated entry is a visible defect; supply "
            "title_zh, summary_zh, caveat_zh and population_zh together or none"
        )
    return item


_ENTRIES: tuple[Evidence, ...] = (
    # --- Training intensity distribution -------------------------------------
    _e(
        id="rosenblat_2025_tid_nma",
        year=2025,
        topics=("intensity_distribution", "research_quality"),
        sports=("any",),
        informs=("philosophy.recommend", "philosophy catalogue exists at all"),
        title_zh="強度分佈模型之間沒有優劣排序（Rosenblat 2025）",
        population_zh=(
            "受過耐力訓練的運動員；150 位休閒級、198 位競技級；2"
            "96 男、52 女。"
        ),
        summary_zh=(
            "13 篇研究、348 位運動員的個體資料網絡統合分析：兩極化"
            "、金字塔、閾值與高強度分佈之間，對 VO₂max 與計時表現"
            "都沒有顯著差異，也沒有顯著排序。探索性次群組顯示競技級運動員"
            "對兩極化反應較好、休閒級對金字塔較好。"
        ),
        caveat_zh=(
            "次群組訊號是探索性的，不是主要終點。女性只佔樣本 15%。一"
            "個「沒有差異」的結果反對的是替模型排名，不是支持其中任何一個"
            "。"
        ),
        citation=(
            "Rosenblat MA, Watt JA, Arnold JI, Treff G, Sandbakk ØB, Esteve-Lanao J, et al. "
            "Which Training Intensity Distribution Intervention will Produce the Greatest "
            "Improvements in Maximal Oxygen Uptake and Time-Trial Performance in Endurance "
            "Athletes? A Systematic Review and Network Meta-analysis of Individual Participant "
            "Data. Sports Medicine. 2025;55(3):655-673."
        ),
        url="https://doi.org/10.1007/s40279-024-02149-3",
        design="network_meta_analysis",
        strength="strong",
        claim=(
            "13 studies, 348 athletes: no significant overall difference and no significant "
            "ranking between polarized, pyramidal, threshold and high-intensity distributions "
            "for VO2max or time-trial performance. Exploratory subgroups suggested competitive "
            "athletes respond better to polarized and recreational athletes to pyramidal."
        ),
        population=(
            "Endurance-trained athletes; 150 recreational, 198 competitive; "
            "296 male, 52 female."
        ),
        caveat=(
            "The subgroup signal is exploratory, not a primary outcome. Women are 15% of the "
            "sample. A null overall result argues against ranking models, not for any one of them."
        ),
    ),
    _e(
        id="oliveira_2024_polarized_meta",
        year=2024,
        topics=("intensity_distribution",),
        sports=("any",),
        informs=("philosophy.polarized",),
        contradicts=("rosenblat_2025_tid_nma",),
        title_zh="兩極化對 VO₂peak 的小幅優勢會隨時間消失（Silva Oliveira 2024）",
        population_zh=(
            "跑步、自行車、鐵人三項的受訓耐力運動員。"
        ),
        summary_zh=(
            "17 篇研究、437 人：兩極化對 VO₂peak 有小幅優"
            "勢（SMD 0.24，95% CI 0.01–0.48），但"
            "對計時表現沒有差異（SMD −0.01）。該優勢在 12 週"
            "以上的介入會消失。"
        ),
        caveat_zh=(
            "一個會隨介入拉長而消失、且從未延伸到計時表現的 VO₂pea"
            "k 優勢，不足以支撐一整季的處方。納入研究對實際強度分佈的報"
            "告也不完整。"
        ),
        citation=(
            "Silva Oliveira P, Boppre G, Fonseca H. Comparison of Polarized Versus Other Types "
            "of Endurance Training Intensity Distribution on Athletes' Endurance Performance: "
            "A Systematic Review with Meta-analysis. Sports Medicine. 2024;54(8):2071-2095."
        ),
        url="https://doi.org/10.1007/s40279-024-02034-z",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "17 studies, 437 subjects: polarized was superior for VO2peak (SMD 0.24, 95% CI "
            "0.01-0.48) but showed no difference for time-trial performance (SMD -0.01). The "
            "VO2peak advantage diminished in interventions of 12 weeks or longer."
        ),
        population="Trained endurance athletes across running, cycling, triathlon.",
        caveat=(
            "A VO2peak edge that fades with longer interventions and never reaches time-trial "
            "performance is a weak basis for a season-long prescription. Reporting of actual "
            "intensity distribution was incomplete in the included studies."
        ),
    ),
    _e(
        id="frontiers_2025_tid_models",
        year=2025,
        topics=("intensity_distribution", "periodization"),
        sports=("any",),
        informs=("philosophy phase distributions", "philosophy.sweetspot_compressed"),
        title_zh="三種強度分佈模型的數字定義與訓練量門檻（2025）",
        population_zh=(
            "週期性耐力運動；菁英與次菁英。"
        ),
        summary_zh=(
            "以通氣閾值定義三個模型的數字：金字塔約 80/≤10/5–1"
            "0、閾值 30–50/40–60/約 10、兩極化 75–8"
            "0/約 5/15–20。每年約 350 小時的運動員傾向閾值"
            "型分佈，超過 750 小時才轉向兩極化或金字塔；「先金字塔後"
            "兩極化」的順序產生最大的 5 公里進步（1.5%，n=60）"
            "。"
        ),
        caveat_zh=(
            "這是敘述性回顧，所以那些數字是領域慣例而非研究發現。序列化的"
            "結果只是其中引述的單一試驗。"
        ),
        citation=(
            "Recent advances in training intensity distribution theory for cyclic endurance "
            "sports: theoretical foundations, model comparisons, and periodization "
            "characteristics. Frontiers in Physiology. 2025;16:1657892."
        ),
        url="https://doi.org/10.3389/fphys.2025.1657892",
        design="narrative_review",
        strength="limited",
        claim=(
            "Defines the three models numerically against ventilatory thresholds: pyramidal "
            "~80/<=10/5-10, threshold 30-50/40-60/~10, polarized 75-80/~5/15-20. Reports that "
            "athletes training ~350 h/year tend toward threshold-like distributions while those "
            "above ~750 h/year move to polarized or pyramidal, and that a pyramidal-then-"
            "polarized sequence produced the largest 5 km gains (1.5%, n=60)."
        ),
        population="Cyclic endurance sports; elite and sub-elite.",
        caveat=(
            "A narrative review, so the numeric definitions are conventions the field uses "
            "rather than findings. The sequencing result is a single trial reported within it."
        ),
    ),
    _e(
        id="kiely_2018_periodization",
        year=2018,
        topics=("periodization", "research_quality"),
        sports=("any",),
        informs=(
            "readiness.py design",
            "philosophy switchability",
            "adapt continuous scaling",
        ),
        title_zh="週期化理論的證據基礎很薄（Kiely 2018）",
        population_zh=(
            "所有受過訓練的族群。"
        ),
        summary_zh=(
            "週期化的經典模型建立在薄弱且多半非實驗性的證據上。計畫是關於"
            "個體如何反應的假設，反應才是資料；刺激的變化比忠於任何特定模"
            "板更重要。"
        ),
        caveat_zh=(
            "這是批評，不是替代模型。它主張對模板保持謙虛，不是主張放棄結"
            "構。"
        ),
        citation=(
            "Kiely J. Periodization Theory: Confronting an Inconvenient Truth. "
            "Sports Medicine. 2018;48(4):753-764."
        ),
        url="https://doi.org/10.1007/s40279-017-0823-y",
        design="narrative_review",
        strength="moderate",
        claim=(
            "The canonical periodization models rest on weak and largely non-experimental "
            "evidence. A plan is a hypothesis about how an individual will respond; the "
            "response is the data, and variation of stimulus matters more than fidelity to "
            "any particular template."
        ),
        population="All trained populations.",
        caveat=(
            "A critique, not a replacement model. It argues for humility about templates, not "
            "for abandoning structure."
        ),
    ),
    _e(
        id="molmen_2019_block",
        year=2019,
        topics=("periodization",),
        sports=("any",),
        informs=("generator.plan_phases modes",),
        title_zh="區塊週期化的小幅優勢與低方法學品質（Mølmen 2019）",
        population_zh=(
            "受過訓練到訓練程度良好的耐力運動員。"
        ),
        summary_zh=(
            "區塊週期化相對傳統週期化，對 VO₂max（SMD 0.40"
            "）與最大功率（SMD 0.28）有小幅優勢，對各閾值下的作功"
            "量有中至大的效果。"
        ),
        caveat_zh=(
            "作者標明納入研究的方法學品質普遍偏低（PEDro 平均 3."
            "7/10），且規模都小。視為合理選項，不是既定優勢。"
        ),
        citation=(
            "Mølmen KS, Øfsteng SJ, Rønnestad BR. Block periodization of endurance training - "
            "a systematic review and meta-analysis. Open Access Journal of Sports Medicine. "
            "2019;10:145-160."
        ),
        url="https://doi.org/10.2147/OAJSM.S180408",
        design="meta_analysis",
        strength="limited",
        claim=(
            "Block periodization showed small favourable effects over traditional periodization "
            "for VO2max (SMD 0.40) and maximal power output (SMD 0.28), with moderate-to-large "
            "effects on workload at exercise thresholds."
        ),
        population="Trained to well-trained endurance athletes.",
        caveat=(
            "The authors flag generally low methodological quality (mean PEDro 3.7/10) across "
            "small studies. Treat as a plausible option, not an established advantage."
        ),
    ),
    # --- Interval prescription ------------------------------------------------
    _e(
        id="interval_review_2024",
        year=2024,
        topics=("interval_prescription",),
        sports=("cycling", "running"),
        informs=("library vo2 prescription",),
        title_zh="短間歇累積更多 ≥90% VO₂max 的時間（2024）",
        population_zh=(
            "受訓與菁英自行車選手；推及跑步屬於推論。"
        ),
        summary_zh=(
            "短間歇（例如 30 秒開／15 秒關）比等強度的長間歇累積更"
            "多 ≥90% VO₂max 的時間，且在菁英自行車選手身上產"
            "生比 4×5 分鐘等速間歇更大的進步。"
        ),
        caveat_zh=(
            "≥90% VO₂max 的時間是替代指標而非表現。原始試驗規"
            "模小且以自行車為主。"
        ),
        citation=(
            "A narrative review exploring advances in interval training for endurance athletes. "
            "Applied Physiology, Nutrition, and Metabolism. 2024."
        ),
        url="https://doi.org/10.1139/apnm-2023-0603",
        design="narrative_review",
        strength="moderate",
        claim=(
            "Short intervals (for example 30 s on / 15 s off) accumulate more time at or above "
            "90% of VO2max than effort-matched longer intervals, and produced larger performance "
            "gains than 4x5 min evenly-paced work in elite cyclists."
        ),
        population="Trained and elite cyclists; generalization to running is inferred.",
        caveat=(
            "Time above 90% VO2max is a surrogate, not performance. The primary trials are small "
            "and cycling-based."
        ),
    ),
    # --- Taper ----------------------------------------------------------------
    _e(
        id="taper_2023_meta",
        year=2023,
        topics=("taper",),
        sports=("any",),
        informs=("philosophy.TaperPolicy",),
        title_zh="Taper 砍量 41–60%、強度與頻率不變（2023）",
        population_zh=(
            "跑步、自行車、游泳的耐力運動員。"
        ),
        summary_zh=(
            "效果最大的 taper 長度是 8–14 天。有效做法是在 "
            "21 天內把訓練「量」漸進減少 41–60%，而訓練「強度」"
            "與「頻率」維持不變。"
        ),
        caveat_zh=(
            "跨賽事長度合併分析；馬拉松與 5 公里未必共用同一個最佳 t"
            "aper 長度。"
        ),
        citation=(
            "Effects of tapering on performance in endurance athletes: A systematic review and "
            "meta-analysis. PLOS ONE. 2023;18(5):e0282838."
        ),
        url="https://doi.org/10.1371/journal.pone.0282838",
        design="meta_analysis",
        strength="strong",
        claim=(
            "The largest effect came from tapers of 8-14 days. An effective taper progressively "
            "reduces training VOLUME by 41-60% over no more than 21 days while leaving training "
            "INTENSITY and FREQUENCY unchanged."
        ),
        population="Endurance athletes across running, cycling, swimming.",
        caveat=(
            "Pooled across events of very different duration; a marathon and a 5 km do not "
            "necessarily share an optimal taper length."
        ),
    ),
    # --- Deload ---------------------------------------------------------------
    _e(
        id="deload_2024_rct",
        year=2024,
        topics=("deload",),
        sports=("strength",),
        informs=("philosophy.DeloadPolicy", "adapt recovery-week landing"),
        title_zh="照日曆減量會降低肌力增進（2024 RCT）",
        population_zh=(
            "有阻力訓練經驗的成人。"
        ),
        summary_zh=(
            "在九週課表中段安排一週減量，相對持續訓練降低了下肢肌力的進步"
            "，對肌肥大、爆發力與肌耐力則沒有影響。"
        ),
        caveat_zh=(
            "這是阻力訓練而非耐力訓練，且只有九週。它反對的是「不看狀態、"
            "照日曆減量」，不是反對讓疲勞的運動員減量。"
        ),
        citation=(
            "Gaining more from doing less? The effects of a one-week deload period during "
            "supervised resistance training on muscular adaptations. 2024. PMC10809978."
        ),
        url="https://pmc.ncbi.nlm.nih.gov/articles/PMC10809978/",
        design="rct",
        strength="moderate",
        claim=(
            "A one-week deload at the midpoint of a 9-week programme reduced lower-body strength "
            "gains relative to continuous training, with no effect on hypertrophy, power or "
            "local muscular endurance."
        ),
        population="Resistance-trained adults.",
        caveat=(
            "Resistance training, not endurance, and only nine weeks. It is evidence against "
            "deloading on a calendar regardless of state — not against deloading a fatigued "
            "athlete."
        ),
    ),
    # --- Autoregulation -------------------------------------------------------
    _e(
        id="hrv_guided_meta_2021",
        year=2021,
        topics=("autoregulation",),
        sports=("any",),
        informs=("readiness.py", "adapt.Balance deficit decay"),
        contradicts=("roete_2021_overreaching_markers",),
        title_zh="HRV 導向訓練減少負向反應者，表現優勢很小（2021）",
        population_zh=(
            "休閒級到訓練程度良好的耐力運動員。"
        ),
        summary_zh=(
            "HRV 導向訓練比預先排定的課表更能維持迷走神經活性、產生更"
            "少的負向反應者，但在體能與表現上的群體層級優勢很小。"
        ),
        caveat_zh=(
            "支持把 HRV 當成「調整」計畫的理由，不是「建立」計畫的理"
            "由。提升表現的論點薄弱，避免傷害的論點才是強的那個。"
        ),
        citation=(
            "Heart Rate Variability-Guided Training for Enhancing Cardiac-Vagal Modulation, "
            "Aerobic Fitness, and Endurance Performance: A Methodological Systematic Review "
            "with Meta-Analysis. 2021. PMID 34639599."
        ),
        url="https://pubmed.ncbi.nlm.nih.gov/34639599/",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "HRV-guided training maintains and improves vagally-mediated HRV better than "
            "predefined training and produces fewer negative responders, but any group-level "
            "advantage for fitness and performance is small."
        ),
        population="Recreational to well-trained endurance athletes.",
        caveat=(
            "Supports HRV as a reason to MODULATE a plan, not as a reason to build one. The "
            "performance case is weak; the harm-avoidance case is the stronger one."
        ),
    ),
    # --- Strength for endurance ----------------------------------------------
    _e(
        id="eihara_2022_strength_re",
        year=2022,
        topics=("strength",),
        sports=("running",),
        informs=("philosophy.StrengthPolicy",),
        title_zh="大重量訓練改善跑步經濟性優於增強式（Eihara 2022）",
        population_zh=(
            "受過訓練的中長距離跑者。"
        ),
        summary_zh=(
            "大重量訓練改善跑步經濟性（g −0.32）與計時表現（g −"
            "0.24）的幅度大於增強式訓練（g −0.13 與 −0.1"
            "7）。建議使用接近最大的負荷（≥90% 1RM 或 ≤4RM"
            "），介入至少 10 週。"
        ),
        caveat_zh=(
            "兩者的效果量絕對值都小，而且比較的是大重量對增強式，不是任一"
            "者對「兩者併用」——後者在數個試驗中表現更好。"
        ),
        citation=(
            "Eihara Y, Takao K, Sugiyama T, Maeo S, Terada M, Kanehisa H, Isaka T. Heavy "
            "Resistance Training Versus Plyometric Training for Improving Running Economy and "
            "Running Time Trial Performance: A Systematic Review and Meta-analysis. "
            "Sports Medicine - Open. 2022;8:138."
        ),
        url="https://doi.org/10.1186/s40798-022-00511-1",
        design="meta_analysis",
        strength="strong",
        claim=(
            "Heavy resistance training improved running economy (g -0.32) and time-trial "
            "performance (g -0.24) more than plyometric training (g -0.13 and -0.17). Near-"
            "maximal loads (>=90% 1RM or <=4RM) and interventions of at least 10 weeks were "
            "recommended."
        ),
        population="Trained middle- and long-distance runners.",
        caveat=(
            "Effect sizes are small in absolute terms, and the comparison is heavy versus "
            "plyometric — not either versus a combination, which several trials favour."
        ),
    ),
    _e(
        id="concurrent_sequence",
        year=2024,
        topics=("strength", "cross_training"),
        sports=("any",),
        informs=("philosophy.StrengthPolicy",),
        title_zh="並行訓練間隔 6 小時可降低急性干擾",
        population_zh=(
            "進行並行訓練的受訓成人。"
        ),
        summary_zh=(
            "同一堂課裡的先後順序對耐力影響可忽略，對肌力有小影響。兩者間"
            "隔至少 6 小時能降低急性干擾。跑步造成的干擾比自行車大，歸"
            "因於離心負荷與肌肉損傷。"
        ),
        caveat_zh=(
            "急性干擾與長期適應被削弱不是同一件事。"
        ),
        citation=(
            "Effect of Strength and Endurance Training Sequence on Endurance Performance. "
            "2024. PMC11359207."
        ),
        url="https://pmc.ncbi.nlm.nih.gov/articles/PMC11359207/",
        design="systematic_review",
        strength="moderate",
        claim=(
            "Order within a combined session has negligible effect on endurance and a small "
            "effect on strength. Separating the two by at least 6 hours reduces acute "
            "interference. Running produces greater interference than cycling, attributed to "
            "eccentric loading and muscle damage."
        ),
        population="Trained adults performing concurrent training.",
        caveat="Acute interference is not the same as blunted long-term adaptation.",
    ),
    # --- Cross-training -------------------------------------------------------
    _e(
        id="crosstraining_run_bike_meta",
        year=2026,
        topics=("cross_training",),
        sports=("running", "cycling"),
        informs=(
            "ADR-0012 primary-sport scope",
            "injury offload",
            "profile.infer_profile",
        ),
        title_zh="交叉訓練不建立跑步表現，只降低骨科負荷（2026）",
        population_zh=(
            "跑者與有運動習慣的成人。"
        ),
        summary_zh=(
            "自行車型訓練，無論單獨或加在跑步之上，在四週以上的介入中都沒"
            "有顯著改變 VO₂max 或跑步表現。交叉訓練站得住腳的用途"
            "是「在降低骨科負荷的前提下維持有氧訓練」，不是取代專項訓練。"
        ),
        caveat_zh=(
            "短期介入的無效結果，並未排除它在長賽季或傷病期的價值——那正"
            "是該回顧自己主張的用途。"
        ),
        citation=(
            "Cross-training between running and cycling: effects on VO2max and running "
            "performance - a systematic review and meta-analysis. Frontiers in Sports and "
            "Active Living. 2026."
        ),
        url="https://doi.org/10.3389/fspor.2026.1843803",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "Cycling-based training, alone or added to running, did not significantly change "
            "VO2max or running performance over interventions of four weeks or more. The "
            "defensible use of cross-training is maintaining aerobic work while reducing "
            "orthopaedic load, not substituting for specific training."
        ),
        population="Runners and recreationally trained adults.",
        caveat=(
            "Null results over short interventions do not rule out value across a long season "
            "or in an injured athlete, which is the case the review itself argues for."
        ),
    ),
    # --- Sport-specific -------------------------------------------------------
    _e(
        id="swimming_tid_review",
        year=2021,
        topics=("intensity_distribution", "sport_specific"),
        sports=("swimming",),
        informs=("philosophy.pyramidal",),
        title_zh="游泳的強度分佈隨賽事長度改變（2021）",
        population_zh=(
            "菁英游泳選手。"
        ),
        summary_zh=(
            "強度分佈隨賽事長度改變：短距離選手採兩極化與閾值分佈，中距離"
            "採閾值與金字塔，長距離以金字塔為主。"
        ),
        caveat_zh=(
            "這是對菁英選手實際做法的描述，不是有效性試驗。游泳訓練量有相"
            "當比例是技術訓練，任何三區模型都無法表達。"
        ),
        citation=(
            "Training Intensity Distribution, Training Volume, and Periodization Models in "
            "Elite Swimmers: A Systematic Review. 2021. PMID 33952709."
        ),
        url="https://pubmed.ncbi.nlm.nih.gov/33952709/",
        design="systematic_review",
        strength="moderate",
        claim=(
            "Distribution tracks event duration: sprint swimmers follow polarized and threshold "
            "distributions, middle-distance swimmers threshold and pyramidal, and long-distance "
            "swimmers predominantly pyramidal."
        ),
        population="Elite swimmers.",
        caveat=(
            "Descriptive of what elite swimmers do, not a trial of what works. Swimming volume "
            "is partly technique work, which no three-zone model represents."
        ),
    ),
    _e(
        id="uphill_downhill_2025",
        year=2025,
        topics=("sport_specific", "injury"),
        sports=("trail_running",),
        informs=("philosophy.mountain_vertical",),
        title_zh="上坡是有氧問題，下坡是肌肉問題（2025）",
        population_zh=(
            "越野與山地跑者。"
        ),
        summary_zh=(
            "上坡提高代謝與機械成本，主要受有氧能力限制；下坡由離心收縮主"
            "導，主要受肌肉損傷耐受度限制。一次離心暴露就能對之後的暴露產"
            "生長期保護（重複回合效應），所以下坡準備需要的是「接觸次數」"
            "而不是強度。"
        ),
        caveat_zh=(
            "各種坡度的訓練劑量反應關係尚未確立；重複回合效應本身複製性良"
            "好，但最適劑量沒有定論。"
        ),
        citation=(
            "A review of uphill and downhill running: biomechanics, physiology and modulating "
            "factors. Frontiers in Bioengineering and Biotechnology. 2025;13:1690023."
        ),
        url="https://doi.org/10.3389/fbioe.2025.1690023",
        design="narrative_review",
        strength="moderate",
        claim=(
            "Uphill running raises metabolic and mechanical cost and is limited aerobically; "
            "downhill running is dominated by eccentric contraction and muscle damage. A single "
            "bout of eccentric work confers lasting protection against later bouts (the "
            "repeated-bout effect), so downhill preparation needs exposure rather than intensity."
        ),
        population="Trail and mountain runners.",
        caveat=(
            "Gradient-specific dose-response for training prescription is not established; the "
            "repeated-bout effect is well replicated but its optimal dosing is not."
        ),
    ),
    _e(
        id="load_carriage_2022",
        year=2022,
        topics=("sport_specific",),
        sports=("hiking",),
        informs=("philosophy.mountain_vertical",),
        title_zh="坡度與背負重量對生理負荷是相乘的（2022）",
        population_zh=(
            "職業山難救援人員。"
        ),
        summary_zh=(
            "攝氧量、心率與主觀強度都隨坡度與背負重量上升，而且兩者交互作"
            "用：坡度與背包重量是相乘而非單純相加。"
        ),
        caveat_zh=(
            "這是山難救援人員的職業性行走樣本，不是運動員訓練。它建立的是"
            "成本，不是最適訓練劑量。"
        ),
        citation=(
            "Physiological stress in flat and uphill walking with different backpack loads in "
            "professional mountain rescue crews. Applied Ergonomics. 2022. PMID 35489294."
        ),
        url="https://pubmed.ncbi.nlm.nih.gov/35489294/",
        design="observational",
        strength="limited",
        claim=(
            "Oxygen consumption, heart rate and perceived exertion all rise with both slope and "
            "carried load, and the two interact: gradient and pack weight compound rather than "
            "simply add."
        ),
        population="Professional mountain rescue crews.",
        caveat=(
            "Occupational sample walking, not athletes training. Establishes cost, not an "
            "optimal training dose."
        ),
    ),
    # --- Hybrid / HYROX -------------------------------------------------------
    _e(
        id="villarroel_2025_hybrid",
        year=2025,
        topics=("sport_specific", "strength"),
        sports=("hybrid",),
        informs=("philosophy.hybrid_strength",),
        title_zh="混合體能賽事主要是有氧賽事（Villarroel 2025）",
        population_zh=(
            "高強度功能性訓練與混合體能賽事運動員，多數樣本來自 Cros"
            "sFit。"
        ),
        summary_zh=(
            "混合體能賽事中，VO₂max 與完賽時間呈負相關（r = −"
            "0.72），且 HYROX 約 80% 的比賽時間落在很高的"
            "心率區間——它主要是有氧賽事，只是功能性需求高。把重量放在有"
            "氧課之前可能降低干擾；高強度課後需 48–72 小時恢復。"
        ),
        caveat_zh=(
            "作者指出 HYROX 專屬研究很少、實驗流程異質性高，且很少"
            "按性別或訓練程度分層；多數資料來自 CrossFit 族群。"
        ),
        citation=(
            "Villarroel López P, Juárez Santos-García D. High Intensity Functional Training in "
            "Hybrid Competitions: A Scoping Review of Performance Models and Physiological "
            "Adaptations. Journal of Functional Morphology and Kinesiology. 2025;10(4):365."
        ),
        url="https://doi.org/10.3390/jfmk10040365",
        design="scoping_review",
        strength="emerging",
        claim=(
            "In hybrid competition, VO2max correlates negatively with completion time "
            "(r = -0.72) and roughly 80% of HYROX race time is spent in very high heart-rate "
            "zones, making it a predominantly aerobic event with high functional demand. "
            "Placing strength before aerobic work may reduce interference; 48-72 h is described "
            "as full recovery after an intense session."
        ),
        population="HIFT and hybrid-competition athletes, mostly CrossFit samples.",
        caveat=(
            "The authors state that HYROX-specific studies are few, protocols are heterogeneous, "
            "and outcomes are rarely separated by sex or training level."
        ),
    ),
    _e(
        id="brandt_2025_hyrox",
        year=2025,
        topics=("sport_specific",),
        sports=("hybrid",),
        informs=("philosophy.hybrid_strength",),
        title_zh="HYROX 有一半以上的時間在跑步（Brandt 2025）",
        population_zh=(
            "業餘與競技 HYROX 選手。"
        ),
        summary_zh=(
            "HYROX 表現與 VO₂max 及耐力訓練量呈正相關，與體"
            "脂率呈負相關。平均完賽約 86.5 分鐘，其中超過 50 分"
            "鐘在跑步——跑步經濟性主導這項賽事。"
        ),
        caveat_zh=(
            "橫斷面研究且樣本小；是相關性，不是訓練效果。"
        ),
        citation=(
            "Acute physiological responses and performance determinants in Hyrox - a new "
            "running-focused high intensity functional fitness trend. Frontiers in Physiology. "
            "2025;16:1519240."
        ),
        url="https://doi.org/10.3389/fphys.2025.1519240",
        design="observational",
        strength="emerging",
        claim=(
            "HYROX performance was positively associated with VO2max and with endurance training "
            "volume, and inversely with body fat. Mean finish time was about 86.5 minutes, of "
            "which more than 50 minutes was running — running economy dominates the event."
        ),
        population="Amateur and competitive HYROX athletes.",
        caveat="Cross-sectional and small; associations, not training effects.",
    ),
    # --- Endurance determinants ----------------------------------------------
    _e(
        id="durability_2025",
        year=2025,
        topics=("endurance_determinants",),
        sports=("any",),
        informs=("philosophy.mountain_vertical",),
        title_zh="耐久力是耐力表現的第四個決定因素（2025）",
        population_zh=(
            "耐力運動員，特別是超過約 2 小時的賽事。"
        ),
        summary_zh=(
            "「耐久力」——長時間運動中生理指標不退化的能力——被提出為 "
            "VO₂max、閾值利用率與運動經濟性之外的第四個決定因素，並"
            "可用內外功率比的脫鉤在場邊量測。"
        ),
        caveat_zh=(
            "定義仍在標準化中，而且「什麼訓練最能發展耐久力」尚無定論。"
        ),
        citation=(
            "Durability, fatigability, repeatability, and resilience in endurance sports: "
            "definitions, distinctions, and implications. Journal of Applied Physiology. 2025."
        ),
        url="https://doi.org/10.1152/japplphysiol.00343.2025",
        design="narrative_review",
        strength="moderate",
        claim=(
            "Durability — resistance to deterioration of the physiological profile during "
            "prolonged exercise — is proposed as a fourth determinant of endurance performance "
            "alongside VO2max, fractional utilisation and economy, and is measurable in the "
            "field as internal-to-external work-rate decoupling."
        ),
        population="Endurance athletes, especially in events beyond about 2 hours.",
        caveat=(
            "Definitions are still being standardised and the training methods that best "
            "develop durability are not established."
        ),
    ),
    # --- Individualisation ----------------------------------------------------
    _e(
        id="menstrual_2025_review",
        year=2025,
        topics=("sex_differences",),
        sports=("any",),
        informs=("advisory.cycle_periodization_note",),
        title_zh="證據不支持依月經週期階段排課（2025）",
        population_zh=(
            "女性運動員。"
        ),
        summary_zh=(
            "在方法學標準較高的研究中，月經週期階段對表現的影響小且不一致"
            "。證據目前不支持依週期階段安排訓練。"
        ),
        caveat_zh=(
            "群體層級沒有效應，不等於個體沒有。站得住腳的做法是記錄並讓運"
            "動員看見自己的型態，不是自動週期化，也不是忽略。"
        ),
        citation=(
            "Effects of menstrual cycle phases on athletic performance and related "
            "physiological outcomes: a systematic review of studies using high methodological "
            "standards. Journal of Applied Physiology. 2025."
        ),
        url="https://doi.org/10.1152/japplphysiol.00223.2025",
        design="systematic_review",
        strength="limited",
        claim=(
            "Across studies meeting high methodological standards, effects of menstrual cycle "
            "phase on performance are small and inconsistent. Evidence does not currently "
            "support prescribing training periodized to cycle phase."
        ),
        population="Female athletes.",
        caveat=(
            "Absence of a group-level effect is not absence of an individual one. The "
            "defensible response is to record and let the athlete see her own pattern, not to "
            "auto-periodize and not to ignore."
        ),
    ),
    _e(
        id="nybo_2024_heat_altitude",
        year=2024,
        topics=("environment",),
        sports=("any",),
        title_zh="熱適應與高地訓練的時程與效果（Nybo 2024）",
        population_zh=(
            "訓練程度良好到菁英的耐力運動員。"
        ),
        summary_zh=(
            "熱暴露在 5–7 天內擴張血漿容積，熱適應曾報告提升約 3%"
            " 的最大功率；高地提升血紅素質量但需要數週。同時使用兩種刺激"
            "並未優於單獨使用。"
        ),
        caveat_zh=(
            "這是既有訓練基礎之上的輔助手段，而且本系統無法驗證使用者是否"
            "真的執行了。不是排課參數。"
        ),
        citation=(
            "Nybo L, et al. High or hot - Perspectives on altitude camps and heat-acclimation "
            "training as preparation for prolonged stage races. Scandinavian Journal of "
            "Medicine & Science in Sports. 2024;34(1):e14268."
        ),
        url="https://doi.org/10.1111/sms.14268",
        design="narrative_review",
        strength="moderate",
        claim=(
            "Heat exposure expands plasma volume within 5-7 days and heat acclimation has been "
            "reported to raise peak power by about 3%; altitude raises haemoglobin mass but "
            "needs weeks. Combining both stressors has not outperformed either alone."
        ),
        population="Well-trained to elite endurance athletes.",
        caveat=(
            "An adjunct for athletes who already have the training base, and one this "
            "application cannot verify was performed. Not a scheduling parameter."
        ),
    ),
    # --- Injury: load, risk factors, prevention -------------------------------
    _e(
        id="frandsen_2025_session_spike",
        year=2025,
        topics=("injury", "load_monitoring"),
        sports=("running",),
        informs=("constants.SESSION_SPIKE_FACTOR", "schedule.build_week"),
        contradicts=("buist_2008_ten_percent", "impellizzeri_2020_acwr"),
        title_zh="單次課程的跳增比週總量更能預測傷害（Frandsen 2025）",
        population_zh=(
            "休閒跑者，平均年齡 46 歲，22% 為女性，來自 87 個"
            "國家。"
        ),
        summary_zh=(
            "5205 位跑者、588,071 次 GPS 紀錄的課程、1"
            "8 個月，35% 受傷。當「單次課程」超過近 30 天最長一"
            "次的 110%，過度使用傷害率上升（風險比：小幅跳增 1.6"
            "4、中幅 1.52、大幅 2.28）。同一份資料也計算了 A"
            "CWR 與週對週比值，單次跳增都勝過它們。"
        ),
        caveat_zh=(
            "觀察性研究：跳增可能是「本來就要受傷的人」的標記而非成因。世"
            "代樣本是 Garmin 使用者，且只有 22% 是女性。"
        ),
        citation=(
            "Frandsen JSB, et al. How much running is too much? Identifying high-risk running "
            "sessions in a 5200-person cohort study. British Journal of Sports Medicine. "
            "2025;59(17):1203-1210."
        ),
        url="https://doi.org/10.1136/bjsports-2024-108644",
        design="observational",
        strength="moderate",
        claim=(
            "5205 runners, 588,071 GPS-recorded sessions over 18 months, 35% injured. Overuse "
            "injury rate rose when a SINGLE session exceeded 110% of the longest run in the "
            "previous 30 days: hazard rate ratios 1.64 (small spike), 1.52 (moderate) and 2.28 "
            "(large). The single-session spike outperformed both the acute:chronic workload "
            "ratio and the week-to-week ratio, which the same data also computed."
        ),
        population="Recreational runners, mean age 46, 22% female, 87 countries.",
        caveat=(
            "Observational: a spike may be a marker of an athlete who was going to get injured "
            "rather than its cause. The cohort is Garmin users and only 22% female."
        ),
    ),
    _e(
        id="buist_2008_ten_percent",
        year=2008,
        topics=("injury", "load_monitoring"),
        sports=("running",),
        informs=("the 10%-per-week rule is deliberately NOT implemented",),
        title_zh="每週 10% 規則沒有通過隨機試驗（Buist 2008）",
        population_zh=(
            "準備 4 英里賽事的初跑者。"
        ),
        summary_zh=(
            "532 位初跑者。以「每週 10%」規則建構的 13 週漸進"
            "課表，並未比標準 8 週課表降低跑步相關傷害。跑步界最有名的"
            "規則，在唯一一次隨機試驗中失敗了。"
        ),
        caveat_zh=(
            "對象是短期課表中的初跑者；它並未檢驗受過訓練的跑者的每週進階"
            "速率，而且無效結果不等於證明進階速率無關緊要。"
        ),
        citation=(
            "Buist I, Bredeweg SW, van Mechelen W, Lemmink KAPM, Pepping GJ, Diercks RL. "
            "No Effect of a Graded Training Program on the Number of Running-Related Injuries "
            "in Novice Runners: A Randomized Controlled Trial. American Journal of Sports "
            "Medicine. 2008;36(1):33-39."
        ),
        url="https://doi.org/10.1177/0363546507307505",
        design="rct",
        strength="strong",
        claim=(
            "532 novice runners. A 13-week graded programme built on the 10%-per-week rule did "
            "NOT reduce running-related injuries compared with a standard 8-week programme. "
            "The best-known rule in running has failed its only randomised test."
        ),
        population="Novice runners preparing for a 4-mile event.",
        caveat=(
            "Novices over a short programme; it does not test weekly progression rates in "
            "trained runners, and a null result is not proof that progression rate is irrelevant."
        ),
    ),
    _e(
        id="impellizzeri_2020_acwr",
        year=2020,
        topics=("load_monitoring", "research_quality"),
        sports=("any",),
        informs=("ACWR is deliberately NOT implemented; load.py uses ramp and TSB instead",),
        title_zh="ACWR 與自己的分母數學耦合（Impellizzeri 2020）",
        population_zh=(
            "所有受過訓練的族群。"
        ),
        summary_zh=(
            "急性／慢性負荷比在數學上與自己的分母耦合，也沒有經過驗證的因"
            "果閾值。沒有證據基礎支持用它管理負荷或提出降低傷害的建議。"
        ),
        caveat_zh=(
            "這是方法學批評而非新資料；它移除了一個工具，但沒有提供替代品"
            "。"
        ),
        citation=(
            "Impellizzeri FM, Tenan MS, Kempton T, Novak A, Coutts AJ. Acute:Chronic Workload "
            "Ratio: Conceptual Issues and Fundamental Pitfalls. International Journal of Sports "
            "Physiology and Performance. 2020;15(6):907-913."
        ),
        url="https://doi.org/10.1123/ijspp.2019-0864",
        design="narrative_review",
        strength="moderate",
        claim=(
            "The acute:chronic workload ratio is mathematically coupled to its own denominator "
            "and has no validated causal threshold. There is no evidential basis for using it "
            "to manage load or to make injury-reduction recommendations."
        ),
        population="All trained populations.",
        caveat=(
            "A methodological critique rather than new data; it removes a tool without "
            "supplying a replacement."
        ),
    ),
    _e(
        id="correia_2024_rri_umbrella",
        year=2024,
        topics=("injury", "research_quality"),
        sports=("running",),
        informs=("advisory.previous_injury_note", "injury.constrain"),
        title_zh="既往傷病史是最一致的跑步傷害預測因子（Correia 2024）",
        population_zh=(
            "休閒與競技跑者。"
        ),
        summary_zh=(
            "13 篇系統性回顧的傘狀回顧：效果最大的是訓練特徵（量、頻率"
            "、參賽）與健康及生活型態因子，其中既往傷病史是最一致的單一預"
            "測因子。生物力學因子研究最多，結論最不確定。"
        ),
        caveat_zh=(
            "作者註明納入的回顧沒有一篇達到中或高的品質信心，所以整幅圖像"
            "是暫時的。"
        ),
        citation=(
            "Correia CK, Machado JM, Dominski FH, de Castro MP, de Brito Fontana H, Ruschel C. "
            "Risk factors for running-related injuries: An umbrella systematic review. "
            "Journal of Sport and Health Science. 2024;13(6):793-804."
        ),
        url="https://doi.org/10.1016/j.jshs.2024.04.011",
        design="systematic_review",
        strength="moderate",
        claim=(
            "Across 13 systematic reviews, the largest effects came from training "
            "characteristics (volume, frequency, racing) and health and lifestyle factors, "
            "with previous injury the most consistent single predictor. Biomechanical factors "
            "were the most studied and remain inconclusive."
        ),
        population="Recreational and competitive runners.",
        caveat=(
            "The authors state that none of the included reviews reached moderate or high "
            "confidence in quality, so the whole picture is provisional."
        ),
    ),
    _e(
        id="lauersen_2018_strength_prevention",
        year=2018,
        topics=("injury_prevention", "strength"),
        sports=("any",),
        informs=("advisory.previous_injury_note", "philosophy.StrengthPolicy"),
        title_zh="重量訓練把運動傷害降到三分之一以下（Lauersen 2018）",
        population_zh=(
            "跨多種運動的運動員。"
        ),
        summary_zh=(
            "重量訓練把運動傷害降到三分之一以下，過度使用傷害約減半，且量"
            "與強度都有劑量反應關係。它勝過伸展與本體感覺訓練。"
        ),
        caveat_zh=(
            "納入的試驗少有專門針對長跑者，而且劑量反應的結論來自研究之間"
            "的比較，不是隨機分派劑量得出的。"
        ),
        citation=(
            "Lauersen JB, Andersen TE, Andersen LB. Strength training as superior, "
            "dose-dependent and safe prevention of acute and overuse sports injuries: a "
            "systematic review, qualitative analysis and meta-analysis. British Journal of "
            "Sports Medicine. 2018;52(24):1557-1563."
        ),
        url="https://doi.org/10.1136/bjsports-2018-099078",
        design="meta_analysis",
        strength="strong",
        claim=(
            "Strength training reduced sports injuries to less than a third and cut overuse "
            "injuries roughly in half, with a dose-response relationship for both volume and "
            "intensity. It outperformed stretching and proprioceptive training."
        ),
        population="Athletes across multiple sports.",
        caveat=(
            "Few of the included trials were in distance runners specifically, and the "
            "dose-response finding comes from between-study comparison, not from randomising dose."
        ),
    ),
    _e(
        id="mountjoy_2023_reds",
        year=2023,
        topics=("energy_availability", "injury"),
        sports=("any",),
        informs=("advisory.energy_availability_note", "injury bone_stress handling"),
        title_zh="低能量可用性是 REDs 與骨應力損傷的成因（IOC 2023）",
        population_zh=(
            "各種性別與程度的運動員。"
        ),
        summary_zh=(
            "低能量可用性是相對能量不足（REDs）的成因，男女皆會發生，"
            "會抑制骨形成與再塑並提高骨應力損傷風險。早期發現並矯正低能量"
            "可用性可以避免症候群成形。篩檢工具為 IOC REDs CA"
            "T2。"
        ),
        caveat_zh=(
            "這是共識聲明，因此匯集了專家判斷與試驗結果。診斷需要臨床人員"
            "，任何訓練應用程式都不能代勞。"
        ),
        citation=(
            "Mountjoy M, Ackerman KE, Bailey DM, et al. 2023 International Olympic Committee's "
            "(IOC) consensus statement on Relative Energy Deficiency in Sport (REDs). "
            "British Journal of Sports Medicine. 2023;57(17):1073-1097."
        ),
        url="https://doi.org/10.1136/bjsports-2023-106994",
        design="systematic_review",
        strength="strong",
        claim=(
            "Low energy availability is the cause of REDs and affects athletes of both sexes, "
            "impairing bone formation and remodelling and raising bone stress injury risk. "
            "Early identification and correction of low energy availability prevents the "
            "syndrome developing. Screening is via the REDs Clinical Assessment Tool 2 (CAT2)."
        ),
        population="Athletes of all sexes and levels.",
        caveat=(
            "A consensus statement, so it aggregates expert judgement as well as trials. "
            "Diagnosis requires a clinician; no training application can make it."
        ),
    ),
    _e(
        id="patellar_tendinopathy_nma_2024",
        year=2024,
        topics=("injury", "return_to_sport"),
        sports=("running",),
        title_zh="髕骨肌腱病變以大重量慢速訓練最佳（2024）",
        population_zh=(
            "罹患髕骨肌腱病變的成人。"
        ),
        summary_zh=(
            "大重量慢速訓練對長期膝關節功能最好；漸進式肌腱負荷搭配等長或"
            "中等負荷慢速訓練，勝過單純的離心訓練——後者排名最差。"
        ),
        caveat_zh=(
            "只涵蓋髕骨肌腱；阿基里斯腱與其他肌腱病變不可互換。復健屬於臨"
            "床人員的工作，不屬於排課引擎。"
        ),
        citation=(
            "Mixed comparison of intervention with eccentric, isometric, and heavy slow "
            "resistance for the Victorian Institute of Sport Assessment Patella Questionnaire "
            "in adults with patellar tendinopathy: A systematic review and network "
            "meta-analysis. Heliyon. 2024;10(21):e39880."
        ),
        url="https://doi.org/10.1016/j.heliyon.2024.e39880",
        design="network_meta_analysis",
        strength="moderate",
        claim=(
            "Heavy slow resistance was best for long-term knee function; progressive "
            "tendon-loading combined with isometric or moderate slow resistance beat eccentric "
            "training alone, which ranked worst."
        ),
        population="Adults with patellar tendinopathy.",
        caveat=(
            "Patellar tendon only; Achilles and other tendinopathies are not interchangeable. "
            "Rehabilitation belongs with a clinician, not a scheduler."
        ),
    ),
    _e(
        id="roete_2021_overreaching_markers",
        year=2021,
        topics=("load_monitoring", "autoregulation"),
        sports=("any",),
        informs=(
            "advisory.overreaching_marker_note",
            "adapt.week_verdict confidence grading",
        ),
        contradicts=("hrv_guided_meta_2021",),
        title_zh="HRV 不能偵測功能性過度努力（Roete 2021）",
        population_zh=(
            "受過訓練到職業級的耐力運動員；12 篇研究。"
        ),
        summary_zh=(
            "能反映「功能性過度努力」的是功率輸出、次大強度心率、心率恢復"
            "、RPE 與情緒量表（DALDA、POMS）。VO₂max "
            "與 HRV 參數則不能。"
        ),
        caveat_zh=(
            "跨週累積的過度努力與日常恢復狀態是不同的構念。HRV 在這裡"
            "失敗，並不否定它作為日常調節依據的用途——它的意思是「不要把"
            " HRV 讀成過度努力偵測器」。"
        ),
        citation=(
            "Roete AJ, Elferink-Gemser MT, Otter RTA, Stoter IK, Lamberts RP. A Systematic "
            "Review on Markers of Functional Overreaching in Endurance Athletes. International "
            "Journal of Sports Physiology and Performance. 2021;16(8):1065-1073."
        ),
        url="https://doi.org/10.1123/ijspp.2021-0024",
        design="systematic_review",
        strength="moderate",
        claim=(
            "Power output, submaximal heart rate, heart-rate recovery, rating of perceived "
            "exertion and mood scores (DALDA, POMS) reflected functional overreaching. "
            "Maximal oxygen uptake and heart-rate-variability parameters did NOT."
        ),
        population="Trained to professional endurance athletes; 12 studies.",
        caveat=(
            "Overreaching accumulated over weeks is a different construct from day-to-day "
            "readiness. HRV failing here does not contradict its use as a daily modulator — "
            "it means HRV must not be read as an overreaching detector."
        ),
    ),
    # --- Sex differences ------------------------------------------------------
    _e(
        id="hunter_2024_sex_differences",
        year=2024,
        topics=("sex_differences",),
        sports=("any",),
        informs=(
            "advisory.prediction_confidence_note",
            "the decision NOT to scale by sex",
        ),
        title_zh="性別的生理差異與不改變處方的理由（Hunter 2024）",
        population_zh=(
            "橫跨整個生命歷程；休閒級到菁英。"
        ),
        summary_zh=(
            "男性在中長距離跑步快 10–12%、超馬快 10–16%。V"
            "O₂max 絕對值高 20–40%、每公斤體重高 10–20"
            "%，但換算成每公斤「去脂體重」後只剩約 5% 或無差異；血紅"
            "素質量高 12–15%。而在「相同的相對強度」下，等長與慢速"
            "動態收縮時女性比男性更不容易疲勞。女性在同強度下氧化更多脂肪"
            "、更少醣類，但在高度訓練者身上這似乎不是表現差異的主因。"
        ),
        caveat_zh=(
            "作者記錄的是生理差異，並且明確「不」建議依性別給不同的訓練處"
            "方。兩性之間的恢復差異則被列為研究不足。"
        ),
        citation=(
            "Hunter SK, Senefeld JW. Sex differences in human performance. "
            "The Journal of Physiology. 2024;602(17):4129-4156."
        ),
        url="https://doi.org/10.1113/JP284198",
        design="narrative_review",
        strength="moderate",
        claim=(
            "Male advantage is about 10-12% in distance running and 10-16% in ultramarathon. "
            "VO2max is 20-40% higher in absolute terms and 10-20% higher per kg, but the gap "
            "falls to about 5% or negligible when normalised to fat-free mass; haemoglobin "
            "mass is 12-15% higher in males. At the SAME RELATIVE INTENSITY during isometric "
            "and slow dynamic contractions, females fatigue LESS. Females oxidise more fat and "
            "less carbohydrate at matched intensity, which does not appear to drive the "
            "performance difference in highly trained athletes."
        ),
        population="Across the lifespan; recreational to elite.",
        caveat=(
            "The authors document physiology and explicitly do NOT recommend differential "
            "training prescription by sex. Recovery differences between sexes are noted as "
            "poorly studied."
        ),
    ),
    _e(
        id="paul_2023_female_underrepresentation",
        year=2023,
        topics=("sex_differences", "research_quality"),
        sports=("any",),
        informs=("advisory.prediction_confidence_note",),
        title_zh="運動醫學研究的女性樣本嚴重不足（Paul 2023）",
        population_zh=(
            "2017–2021 年的運動醫學研究文獻。"
        ),
        summary_zh=(
            "運動醫學主要期刊的 669 篇研究中，70.7% 只納入男性"
            "，8.8% 只納入女性。這個領域的參考值與預測模型主要建立在"
            "男性樣本上。"
        ),
        caveat_zh=(
            "這是關於文獻的發現，不是關於運動員的發現。它改變的是一個預測"
            "值該被賦予多少信心，不是該給什麼訓練。"
        ),
        citation=(
            "Paul RW, Sonnier JH, Johnson EE, Hall AT, Osman A, Connors GM, Freedman KB, "
            "Bishop ME. Inequalities in the Evaluation of Male Versus Female Athletes in "
            "Sports Medicine Research: A Systematic Review. American Journal of Sports "
            "Medicine. 2023;51(12):3335-3342."
        ),
        url="https://doi.org/10.1177/03635465221131281",
        design="systematic_review",
        strength="strong",
        claim=(
            "Of 669 studies in the top sports medicine journals, 70.7% studied male athletes "
            "only and 8.8% female athletes only. Reference values and prediction models in "
            "this field are built predominantly on male samples."
        ),
        population="Sports medicine research literature, 2017-2021.",
        caveat=(
            "A finding about the literature, not about athletes. It changes how much "
            "confidence a prediction deserves, not what training should be prescribed."
        ),
    ),
    _e(
        id="nolan_2024_hormonal_contraception",
        year=2024,
        topics=("sex_differences", "strength"),
        sports=("any",),
        informs=("advisory.contraception_note",),
        title_zh="口服避孕藥不影響阻力訓練適應（Nolan 2024）",
        population_zh=(
            "進行阻力訓練的女性；其中約一半未受過訓練。"
        ),
        summary_zh=(
            "8 篇研究、325 人：口服避孕藥對肌肥大（0.01）、爆發"
            "力（−0.04）與肌力（0.10）的訓練適應都沒有統計上顯著"
            "的影響。作者明確表示，沒有實證基礎去支持或反對阻力訓練女性使"
            "用口服避孕藥。"
        ),
        caveat_zh=(
            "平均介入僅 11.6 週、樣本小、只涵蓋口服藥、週期狀態多為"
            "自陳，而且爆發力的結果嚴重檢定力不足。"
        ),
        citation=(
            "Nolan D, McNulty KL, Manninen M, Egan B. The Effect of Hormonal Contraceptive Use "
            "on Skeletal Muscle Hypertrophy, Power and Strength Adaptations to Resistance "
            "Exercise Training: A Systematic Review and Multilevel Meta-analysis. "
            "Sports Medicine. 2024;54(1):105-125."
        ),
        url="https://doi.org/10.1007/s40279-023-01911-3",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "8 studies, 325 participants. Oral contraceptive use had no statistically "
            "significant effect on hypertrophy (0.01), power (-0.04) or strength (0.10) "
            "adaptations. The authors state there is no evidence-based rationale to advocate "
            "for or against oral contraceptive use in females who resistance train."
        ),
        population="Females undertaking resistance training; about half untrained.",
        caveat=(
            "Mean intervention only 11.6 weeks, small samples, oral pills only, cycle status "
            "mostly self-reported, and the power outcome is severely underpowered."
        ),
    ),
    # --- Adjacent determinants -----------------------------------------------
    _e(
        id="sleep_deprivation_2024",
        year=2024,
        topics=("sleep",),
        sports=("any",),
        title_zh="急性睡眠剝奪對有氧耐力的早晨效應（2024）",
        population_zh=(
            "跨多種運動的運動員；45 篇研究。"
        ),
        summary_zh=(
            "急性睡眠剝奪損害整體運動表現（ES −0.56）。有氧耐力在"
            "早晨顯著下降（−0.62），下午則不顯著（−0.18）；夜間"
            "後段的部分剝奪是傷害較大的型態。"
        ),
        caveat_zh=(
            "實驗室裡的急性剝奪，與運動員實際累積的慢性輕度睡眠負債不是同"
            "一回事。"
        ),
        citation=(
            "Effects of Acute Sleep Deprivation on Sporting Performance in Athletes: A "
            "Comprehensive Systematic Review and Meta-Analysis. Nature and Science of Sleep. "
            "2024;16:935-948."
        ),
        url="https://doi.org/10.2147/NSS.S467531",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "Acute sleep deprivation impaired overall athletic performance (ES -0.56). Aerobic "
            "endurance fell significantly in the morning (-0.62) but not in the afternoon "
            "(-0.18); partial deprivation at the end of the night was the more damaging pattern."
        ),
        population="Athletes across sports; 45 studies.",
        caveat=(
            "Acute deprivation in a laboratory is not the same as the chronic mild sleep debt "
            "an athlete actually accumulates."
        ),
    ),
    _e(
        id="srpe_validity_meta",
        year=2023,
        topics=("load_monitoring",),
        sports=("any",),
        title_zh="session-RPE 與心率內部負荷高度相關（2023）",
        population_zh=(
            "青少年運動員。"
        ),
        summary_zh=(
            "session-RPE 與心率推導的內部負荷有強相關（整體 "
            "r = 0.74；CR-10 為 0.69、CR-100 為"
            " 0.80），支持在沒有心率資料時單獨使用它衡量內部負荷。"
        ),
        caveat_zh=(
            "研究對象是青少年運動員，而且「與心率替代指標相關」不等於「對"
            "照生理標準驗證過」。"
        ),
        citation=(
            "A meta-analysis of the criterion-related validity of Session-RPE scales in "
            "adolescent athletes. 2023. PMC10422765."
        ),
        url="https://pmc.ncbi.nlm.nih.gov/articles/PMC10422765/",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "Session-RPE correlated strongly with heart-rate-derived internal load "
            "(r = 0.74 overall; CR-10 r = 0.69, CR-100 r = 0.80), supporting its use as a "
            "stand-alone internal load measure when no heart rate is available."
        ),
        population="Adolescent athletes.",
        caveat=(
            "Adolescents, and correlation with a heart-rate surrogate is not validation "
            "against a physiological criterion."
        ),
    ),
    _e(
        id="masters_vo2max_2022",
        year=2022,
        topics=("ageing",),
        sports=("any",),
        informs=("advisory.masters_note",),
        title_zh="資深組的 VO₂max 下降與訓練量高度相關（2022）",
        population_zh=(
            "資深組耐力運動員。"
        ),
        summary_zh=(
            "21 篇研究。短期與長期停訓都降低 VO₂max，長期更明顯"
            "。原本 VO₂max 最高的運動員掉最多，20 歲以下在長期"
            "停訓後掉得比成人多。高度訓練的耐力運動員完全停練四週會掉約 "
            "6–20%，前兩週主要由血漿容積流失驅動。"
        ),
        caveat_zh=(
            "各研究的停訓方式異質性高。「完全停練」很少是真實中斷的樣子—"
            "—生病、出差與傷病都會留下一些活動。"
        ),
        citation=(
            "The Impact of Training on the Loss of Cardiorespiratory Fitness in Aging Masters "
            "Endurance Athletes. International Journal of Environmental Research and Public "
            "Health. 2022;19(17):11050."
        ),
        url="https://doi.org/10.3390/ijerph191711050",
        design="systematic_review",
        strength="limited",
        claim=(
            "Longitudinal VO2max decline in masters endurance athletes ranged from -5% to -46% "
            "per decade and tracked changes in TRAINING VOLUME closely. Detraining costs as "
            "much as -20% within 12 weeks."
        ),
        population="Masters endurance athletes.",
        caveat=(
            "Observational and heterogeneous; the volume association cannot separate "
            "'training less because of ageing' from 'ageing faster because of training less'."
        ),
    ),
    _e(
        id="impey_2018_fuel_for_work",
        year=2018,
        topics=("nutrition",),
        sports=("any",),
        title_zh="低醣訓練的分子反應多半沒有轉化為表現（Impey 2018）",
        population_zh=(
            "受過訓練的耐力運動員。"
        ),
        summary_zh=(
            "在低醣可用性下訓練，會增強細胞訊號（73% 的研究）、基因表"
            "現（75%）與氧化酶活性（78%），但只有約 37% 的研究"
            "讓這些適應轉化為表現。分子反應與表現不是同一個終點。"
        ),
        caveat_zh=(
            "這是框架論文。後續在高度訓練的自行車選手身上並未發現表現優勢"
            "，而且營養不在本應用程式排課的範圍內。"
        ),
        citation=(
            "Impey SG, Hearris MA, Hammond KM, Bartlett JD, Louis J, Close GL, Morton JP. "
            "Fuel for the Work Required: A Theoretical Framework for Carbohydrate "
            "Periodization and the Glycogen Threshold Hypothesis. Sports Medicine. "
            "2018;48(5):1031-1048."
        ),
        url="https://doi.org/10.1007/s40279-018-0867-7",
        design="narrative_review",
        strength="limited",
        claim=(
            "Training with low carbohydrate availability augments cell signalling (73% of "
            "studies), gene expression (75%) and oxidative enzyme activity (78%), but those "
            "adaptations reach performance in only about 37% of studies. Molecular response "
            "and performance are not the same endpoint."
        ),
        population="Trained endurance athletes.",
        caveat=(
            "A framework paper. Later work in highly trained cyclists has found no performance "
            "advantage, and nutrition is outside what this application schedules."
        ),
    ),
    _e(
        id="power_law_vs_critical_power",
        year=2023,
        topics=("performance_modelling",),
        sports=("any",),
        title_zh="臨界功率模型在 15 分鐘以外失真（2023）",
        population_zh=(
            "耐力運動員。"
        ),
        summary_zh=(
            "雙曲線的臨界功率模型，在遠短於或遠長於約 15 分鐘的努力上"
            "失真；冪次律模型在更寬的範圍內更能擬合功率—時間關係。"
        ),
        caveat_zh=(
            "這是建模層面的論證。臨界功率在它有效的時間窗內仍被廣泛使用且"
            "有用。"
        ),
        citation=(
            "Modelling human endurance: power laws vs critical power. European Journal of "
            "Applied Physiology. 2023;123(12):2565-2584."
        ),
        url="https://doi.org/10.1007/s00421-023-05274-5",
        design="narrative_review",
        strength="limited",
        claim=(
            "The hyperbolic critical-power model misrepresents efforts much shorter or much "
            "longer than about 15 minutes; a power-law model fits the power-duration "
            "relationship better across a wider range."
        ),
        population="Endurance athletes.",
        caveat=(
            "A modelling argument. Critical power remains widely used and useful inside its "
            "valid duration window."
        ),
    ),
    # --- Recovery, equipment, fuelling, detraining ----------------------------
    _e(
        id="pinero_2024_cold_water",
        year=2024,
        topics=("recovery_modalities", "strength"),
        sports=("strength", "any"),
        title_zh="冷水浸泡削弱肌力適應但不影響耐力（Piñero 2024）",
        population_zh=(
            "有阻力訓練經驗與未受訓練的成人；8 篇研究。"
        ),
        summary_zh=(
            "阻力訓練後立刻冷水浸泡會削弱肌肥大適應：單獨阻力訓練至少產生"
            "小幅增益，加上訓練後冷水浸泡則只剩小到可忽略。另一份統合分析"
            "也發現肌力增益被削弱。耐力適應則「不」受影響。"
        ),
        caveat_zh=(
            "作者評定納入研究的品質為中下。真正重要的是耐力與肌力的分野："
            "為跑步經濟性而重訓的耐力運動員屬於受影響那一組，不重訓的則不"
            "屬於。"
        ),
        citation=(
            "Piñero A, Burke R, Augustin F, Mohan AE, Sapuppo M, Most N, et al. Throwing cold "
            "water on muscle growth: A systematic review with meta-analysis of the effects of "
            "post-exercise cold water immersion on resistance training-induced hypertrophy. "
            "European Journal of Sport Science. 2024;24(2):177-189."
        ),
        url="https://doi.org/10.1002/ejsc.12074",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "Cold water immersion immediately after resistance training attenuated hypertrophic "
            "adaptation: resistance training alone produced at least small gains, the same "
            "training with post-session CWI produced small-to-negligible ones. A separate "
            "meta-analysis found strength gains attenuated too. Endurance adaptations were NOT "
            "affected."
        ),
        population="Resistance-trained and untrained adults; 8 studies.",
        caveat=(
            "The authors rate the included studies fair to poor. The endurance/strength split "
            "matters more than the headline: an endurance athlete who lifts for running economy "
            "is in the affected group, and one who does not is not."
        ),
    ),
    _e(
        id="aft_running_economy",
        year=2023,
        topics=("equipment",),
        sports=("running",),
        title_zh="碳板鞋平均 +4%，個體差異從 −11% 到 +11%（2023）",
        population_zh=(
            "世界級與業餘男性跑者。"
        ),
        summary_zh=(
            "碳板鞋相對競速平底鞋，對跑步經濟性有中等幅度的整體效益，在快"
            "速跑者身上約 4%。但個體差異極大：世界級跑者的範圍從 −1"
            "1.3% 到 +11.4%。"
        ),
        caveat_zh=(
            "樣本是男性。均值遠不如離散度有用：一個從 −11% 到 +1"
            "1% 的群體 4%，在沒有實測前無法套用到任何個人身上。"
        ),
        citation=(
            "Variability in Running Economy of Kenyan World-Class and European Amateur Male "
            "Runners with Advanced Footwear Running Technology: Experimental and Meta-analysis "
            "Results. Sports Medicine. 2023;53(7):1445-1456."
        ),
        url="https://doi.org/10.1007/s40279-023-01816-1",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "Advanced footwear technology produced a medium overall benefit to running economy "
            "versus racing flats, around 4% in fast runners. Individual response varied "
            "enormously: from an 11.3% drawback to an 11.4% benefit in world-class runners."
        ),
        population="World-class and amateur male runners.",
        caveat=(
            "Male samples. The mean is much less useful than the spread: a group-level 4% that "
            "ranges from -11% to +11% cannot be applied to any individual without testing."
        ),
    ),
    _e(
        id="podlogar_2022_carbohydrate_rate",
        year=2022,
        topics=("nutrition",),
        sports=("cycling", "any"),
        title_zh="120 g/h 醣類提高外源氧化但不節省內源（Podlogar 2022）",
        population_zh=(
            "11 位高度訓練的男性自行車選手。"
        ),
        summary_zh=(
            "11 位高度訓練的自行車選手，在氣體交換閾值 95% 強度下"
            "騎 3 小時。攝取 120 g/h 比 90 g/h 提高了"
            "外源醣類氧化率，但「沒有」減少內源醣類的使用——較高的劑量氧"
            "化了更多吃下去的醣，卻沒有多節省儲存的醣。"
        ),
        caveat_zh=(
            "11 位男性、以氧化率而非表現為終點，而且要能耐受 120 "
            "g/h 需要刻意的腸道訓練。營養不在本應用程式排課的範圍內。"
        ),
        citation=(
            "Podlogar T, Bokal S, Cirnski S, Wallis GA. Increased exogenous but unaltered "
            "endogenous carbohydrate oxidation with combined fructose-maltodextrin ingested at "
            "120 g/h versus 90 g/h at different ratios. European Journal of Applied Physiology. "
            "2022;122(11):2393-2401."
        ),
        url="https://doi.org/10.1007/s00421-022-05019-w",
        design="rct",
        strength="limited",
        claim=(
            "Eleven highly trained cyclists, 3 h at 95% of gas exchange threshold. Ingesting "
            "120 g/h raised exogenous carbohydrate oxidation over 90 g/h but did NOT reduce "
            "endogenous carbohydrate use — the higher dose oxidised more of what was eaten "
            "without sparing more of what was stored."
        ),
        population="11 highly trained male cyclists.",
        caveat=(
            "Eleven men, oxidation rather than performance as the outcome, and tolerating "
            "120 g/h requires deliberate gut training. Nutrition is outside what this "
            "application schedules."
        ),
    ),
    _e(
        id="zheng_2022_detraining",
        year=2022,
        topics=("ageing", "load_monitoring"),
        sports=("any",),
        title_zh="完全停練四週掉 6–20% VO₂max（Zheng 2022）",
        population_zh=(
            "跨多種運動的受訓運動員。"
        ),
        summary_zh=(
            "21 篇研究。短期與長期停訓都會降低 VO₂max，長期更嚴"
            "重。原本 VO₂max 最高的人掉最多；20 歲以下在長期停"
            "訓後掉得比成人多。高度訓練的耐力運動員完全停練四週會掉約 6"
            "–20%，前兩週主要來自血漿容積下降。"
        ),
        caveat_zh=(
            "各研究的停訓方式差異大。「完全停練」很少是真實中斷的樣子——"
            "生病、出差與傷病都還會留下一些活動。"
        ),
        citation=(
            "Zheng J, Pan T, Jiang Y, Shen Y. Effects of Short- and Long-Term Detraining on "
            "Maximal Oxygen Uptake in Athletes: A Systematic Review and Meta-Analysis. "
            "BioMed Research International. 2022;2022:2130993."
        ),
        url="https://doi.org/10.1155/2022/2130993",
        design="meta_analysis",
        strength="moderate",
        claim=(
            "21 studies. Both short- and long-term training cessation reduced VO2max, more so "
            "for long-term. Athletes with the highest trained VO2max lost the most, and "
            "under-20s lost more than adults after long cessation. Highly trained endurance "
            "athletes lose roughly 6-20% of VO2max over four weeks of complete cessation, the "
            "first fortnight driven largely by plasma volume loss."
        ),
        population="Trained athletes across sports.",
        caveat=(
            "Heterogeneous cessation protocols. 'Complete cessation' is rarely what a real "
            "interruption looks like — illness, travel and injury all leave some activity."
        ),
    ),
    _e(
        id="monotony_strain_evidence",
        year=2023,
        topics=("load_monitoring", "research_quality"),
        sports=("any",),
        title_zh="訓練單調度與傷病的關係並不一致（2023）",
        population_zh=(
            "青少年運動員。"
        ),
        summary_zh=(
            "內部負荷指標與傷病或生病之間的關係並不一致，訓練單調度與訓練"
            "壓力都同時有「不顯著」與「正相關」的結果被報告。Foster"
            " 原始的「高單調度與生病相關」並未乾淨地被複製。"
        ),
        caveat_zh=(
            "研究對象是青少年運動員，而且是最佳證據綜合而非合併估計。本應"
            "用程式有計算單調度（constants.MONOTONY_C"
            "AP）；登錄這一筆是為了讓該指標薄弱的基礎顯示在它旁邊，不是"
            "為了移除它。"
        ),
        citation=(
            "Methods of Monitoring Internal and External Loads and Their Relationships with "
            "Physical Qualities, Injury, or Illness in Adolescent Athletes: A Systematic Review "
            "and Best-Evidence Synthesis. Sports Medicine. 2023;53(9):1745-1761."
        ),
        url="https://doi.org/10.1007/s40279-023-01844-x",
        design="systematic_review",
        strength="limited",
        claim=(
            "Relationships between internal load metrics and injury or illness were "
            "inconsistent, with non-significant and positive results both reported for training "
            "monotony and strain. Foster's original association between high monotony and "
            "illness has not replicated cleanly."
        ),
        population="Adolescent athletes.",
        caveat=(
            "Adolescents, and a best-evidence synthesis rather than a pooled estimate. This app "
            "computes monotony (constants.MONOTONY_CAP); the entry is registered so the "
            "metric's weak footing is visible next to it, not to remove it."
        ),
    ),
    _e(
        id="george_2024_return_to_running",
        year=2024,
        topics=("return_to_sport", "injury"),
        sports=("running",),
        informs=(
            "injury.RETURN_STAGES",
            "injury.RETURN_MAX_ZONE",
            "injury.advance symptom gating",
        ),
        title_zh="回歸跑步：距離的進階先於速度（George 2024）",
        population_zh=(
            "自脛骨骨應力損傷恢復中的跑者。"
        ),
        summary_zh=(
            "50 篇研究。回歸跑步應該是個體化的漸進課表，從走跑交替開始"
            "，「距離的進階先於速度」，而進階速率由傷前訓練狀態與傷勢嚴重"
            "度決定，不是由固定日曆決定。"
        ),
        caveat_zh=(
            "這是範疇回顧，描繪的是實務做法而非檢驗它，而且只涵蓋單一組織"
            "的單一部位。「距離先於速度」可以放心推廣；本應用程式使用的那"
            "些階段比例則不是出自這篇。"
        ),
        citation=(
            "George ERM, Sheerin KR, Reid D. Criteria and Guidelines for Returning to Running "
            "Following a Tibial Bone Stress Injury: A Scoping Review. Sports Medicine. "
            "2024;54(9):2247-2265."
        ),
        url="https://doi.org/10.1007/s40279-024-02051-y",
        design="scoping_review",
        strength="moderate",
        claim=(
            "50 studies. Return to running should be an individualised graduated programme "
            "starting from walk-run intervals, progressing DISTANCE ahead of SPEED, with the "
            "rate set by pre-injury training status and injury severity rather than by a fixed "
            "calendar."
        ),
        population="Runners recovering from tibial bone stress injury.",
        caveat=(
            "A scoping review, so it maps practice rather than testing it, and it covers one "
            "tissue at one site. 'Distance before speed' generalises comfortably; the specific "
            "stage fractions this application uses do not come from it."
        ),
    ),
)

BY_ID: Mapping[str, Evidence] = MappingProxyType({item.id: item for item in _ENTRIES})


def get(evidence_id: str) -> Evidence:
    """Look up one entry. Unknown ids raise: a parameter may not cite a source
    that is not in the registry."""
    try:
        return BY_ID[evidence_id]
    except KeyError:
        raise KeyError(f"unknown evidence id {evidence_id!r}") from None


def resolve(ids: tuple[str, ...]) -> tuple[Evidence, ...]:
    return tuple(get(evidence_id) for evidence_id in ids)


def strongest(ids: tuple[str, ...]) -> str:
    """Best design grade among the cited entries; 'none' when nothing is cited."""
    if not ids:
        return "none"
    return min((get(i).strength for i in ids), key=STRENGTHS.index)
