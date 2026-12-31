/**
 * The vocabulary this interface uses, explained.
 *
 * Every entry that names a number says how *this* application computes it, not
 * how the idea is defined in general — the two often differ, and a reader
 * comparing a figure here against another platform deserves to know which one
 * they are looking at. Where a metric is genuinely contested or noisy, the
 * caveat says so rather than implying more precision than the data supports.
 */

export const GLOSSARY_CATEGORIES = [
  { id: "load", label: "訓練負荷" },
  { id: "fitness", label: "體能與表現" },
  { id: "threshold", label: "閾值與強度" },
  { id: "form", label: "跑步動態" },
  { id: "recovery", label: "恢復" },
  { id: "cycling", label: "自行車" },
  { id: "planning", label: "計畫與週期化" },
] as const;

export type GlossaryCategoryId = (typeof GLOSSARY_CATEGORIES)[number]["id"];

export type GlossaryEntry = {
  /** Anchor id, so other pages can deep-link to a definition. */
  id: string;
  term: string;
  /** English name or abbreviation, for matching what other platforms call it. */
  aka?: string;
  category: GlossaryCategoryId;
  /** One sentence: what the number is. */
  summary: string;
  /** How to read it — what a high or low value actually means. */
  reading: string;
  /** How this application computes it. Omitted when it is a raw device field. */
  computed?: string;
  /** Where the number misleads, or what it cannot tell you. */
  caveat?: string;
};

export const GLOSSARY: readonly GlossaryEntry[] = [
  // --- 訓練負荷 --------------------------------------------------------------
  {
    id: "trimp",
    term: "訓練衝量",
    aka: "TRIMP · Training Impulse",
    category: "load",
    summary: "把一次訓練的「時間 × 強度」壓成一個數字，讓長而輕鬆的課表和短而激烈的課表可以互相比較。",
    reading:
      "數字本身沒有好壞，它是一個量。有意義的是它隨時間的變化——單週總和、以及下面的急性／慢性負荷。",
    computed:
      "Banister TRIMP：以心率儲備比例加權每一段時間，係數依性別不同（男 0.64／1.92，女 0.86／1.67）。這裡是逐筆心率串流計算，不是用整場平均心率概算，所以間歇課表不會被平均掉。沒有心率的活動不會產生 TRIMP，也不會以 0 計入。",
    caveat:
      "TRIMP 只看心率。肌力訓練、下坡跑造成的肌肉損傷、以及高強度短間歇的無氧代價，它都嚴重低估。",
  },
  {
    id: "ctl",
    term: "慢性訓練負荷",
    aka: "CTL · Chronic Training Load · 體能",
    category: "load",
    summary: "過去約六週訓練量的指數加權平均，常被當作「體能」的代理指標。",
    reading: "緩慢上升代表訓練累積有效。長時間持平或下降代表訓練量不足以再帶來適應。",
    computed: "以 42 天為時間常數對每日 TRIMP 做指數加權移動平均。",
    caveat:
      "它是負荷的平均，不是能力的量測。同樣的 CTL 可以來自完全不同品質的訓練，也不會告訴你比賽會跑多快。",
  },
  {
    id: "atl",
    term: "急性訓練負荷",
    aka: "ATL · Acute Training Load · 疲勞",
    category: "load",
    summary: "過去約一週訓練量的指數加權平均，反映當下的疲勞。",
    reading: "短期衝高是正常的訓練刺激；持續高檔而恢復指標同時下滑，才是要留意的組合。",
    computed: "以 7 天為時間常數對每日 TRIMP 做指數加權移動平均。",
  },
  {
    id: "tsb",
    term: "訓練壓力平衡",
    aka: "TSB · Training Stress Balance · 狀態",
    category: "load",
    summary: "慢性負荷減去急性負荷。正值代表相對新鮮，負值代表相對疲勞。",
    reading:
      "本頁的分帶：低於 −30 為高疲勞、−30 至 −10 為有效訓練區、−10 至 +10 為中性、高於 +10 為新鮮。比賽前通常會刻意讓它轉正。",
    computed: "TSB = CTL − ATL。",
    caveat:
      "「新鮮」不等於「快」。長時間停練也會讓 TSB 很漂亮，但那是因為 CTL 掉了，不是因為狀態好。要和 CTL 一起看。",
  },
  {
    id: "acwr",
    term: "急慢性負荷比",
    aka: "ACWR · A:C ratio",
    category: "load",
    summary: "急性負荷除以慢性負荷，用來看訓練量增加的速度是否超出身體已經適應的範圍。",
    reading:
      "本頁的分帶：低於 0.8 為訓練不足、0.8–1.3 為適當、1.3–1.5 需留意、高於 1.5 為高風險。",
    caveat:
      "ACWR 與受傷風險的關聯在運動科學界仍有爭議，統計方法上受過相當多批評。把它當成「這週加太快了嗎」的粗略提醒，不要當成風險預測。",
  },
  {
    id: "monotony",
    term: "訓練單調度",
    aka: "Monotony",
    category: "load",
    summary: "一週之內每日負荷是否過於平均。每天都一樣的訓練，總量相同但壓力更大。",
    reading: "數值高代表缺乏輕重起伏。硬的日子要夠硬、輕的日子要夠輕，是降低單調度的方法。",
    computed:
      "以 7 天窗口計算 `平均 / (母體標準差 + 平均)`。這是 Runalyze 2025 的變體，不是 Foster 原始的 `平均 / 標準差`——原式在標準差趨近 0 時會爆炸。",
  },
  {
    id: "strain",
    term: "訓練張力",
    aka: "Strain",
    category: "load",
    summary: "週總負荷乘上單調度，把「量」和「缺乏起伏」合成一個數字。",
    computed: "`週負荷 × 單調度 / 0.5`。",
    reading: "同樣的週總量，安排得越單調，張力越高。",
  },

  // --- 體能與表現 ------------------------------------------------------------
  {
    id: "vo2max",
    term: "最大攝氧量",
    aka: "VO₂max",
    category: "fitness",
    summary: "每公斤體重每分鐘能利用的最大氧氣量，是有氧能力的上限指標。",
    reading:
      "對耐力表現而言，它是天花板而不是成績。兩個 VO₂max 相同的人，馬拉松可以差上半小時，差在跑步經濟性與乳酸閾值。",
    caveat: "真正的 VO₂max 需要實驗室遞增測試。任何從手錶或跑步資料推出來的都是估計值。",
  },
  {
    id: "effective-vo2max",
    term: "有效 VO₂max",
    aka: "Effective VO₂max",
    category: "fitness",
    summary: "從每一次跑步的平均配速與平均心率反推的 VO₂max 估計。",
    reading: "看數月的趨勢線，不要看單點。上升代表同樣心率下跑得更快，那就是有氧能力在改善。",
    computed:
      "先用 Daniels 的耗氧模型算出該配速的攝氧量，再除以心率儲備所隱含的 %VO₂max，最後乘上個人校正係數。缺配速或心率的活動會被排除，不以 0 代入。",
    caveat:
      "它對心率漂移、天氣、地形和睡眠都很敏感。單次數值意義不大，要看趨勢；也因此標示為「有效」而非 VO₂max 本身。",
  },
  {
    id: "vdot",
    term: "VDOT",
    aka: "Daniels VDOT",
    category: "fitness",
    summary: "Jack Daniels 提出的跑力指標，把比賽成績換算成一個可用來推訓練配速的數字。",
    reading: "VDOT 越高代表當前跑力越好。它的主要用途是推導各強度區間的配速。",
    computed:
      "使用 Daniels/Gilbert 的 VO₂–速度模型與「可維持 %VO₂max 隨時間衰減」曲線。訓練區間的強度比例為 E 0.70、M 0.84、T 0.88、I 0.97、R 1.05。",
  },
  {
    id: "riegel",
    term: "Riegel 成績換算",
    aka: "Riegel formula",
    category: "fitness",
    summary: "用一個距離的成績推估另一個距離的成績。",
    reading: "距離跨度越大，誤差越大。相鄰距離（10K 推半馬）比跨兩級（5K 推全馬）可靠得多。",
    computed: "T₂ = T₁ × (D₂/D₁)^1.06。",
    caveat:
      "指數 1.06 假設你對兩個距離的專項準備程度相當。用 5K 成績外推馬拉松通常會過度樂觀，因為馬拉松額外吃「基礎耐力」而不只是跑力。",
  },
  {
    id: "basic-endurance",
    term: "基礎耐力",
    aka: "Basic endurance",
    category: "fitness",
    summary: "衡量長距離所需的耐力基礎，與短距離跑力分開看。",
    computed: "以距離的 1.23 次方加權累積（10K 約 17、半馬約 42.5、全馬約 100）。",
    reading: "跑力足夠但基礎耐力不足，典型症狀就是馬拉松後段崩盤。",
  },
  {
    id: "marathon-shape",
    term: "馬拉松狀態",
    aka: "Marathon shape",
    category: "fitness",
    summary: "綜合近期里程與長跑準備度的馬拉松準備指標。",
    reading: "分數低而跑力不錯，通常代表里程或長跑不足——缺的是耐力基礎，不是速度。",
    computed:
      "取 26 週窗口，里程佔 2/3 權重，長跑準備度取近 10 週；長跑以目標距離的 75% 為完整達成、50% 以上才計入。",
    caveat: "這是公開資料的代理指標。沒有校準過的個人比賽模型時，它只能當趨勢參考，不是預測成績。",
  },

  // --- 閾值與強度 ------------------------------------------------------------
  {
    id: "lactate-threshold",
    term: "乳酸閾值",
    aka: "LT · Lactate Threshold",
    category: "threshold",
    summary: "血乳酸開始快速累積的強度，大約是可以維持約一小時的最高配速。",
    reading:
      "它比 VO₂max 更能決定耐力成績。閾值訓練的目的就是把這個「可長時間維持」的強度往上推。",
    caveat:
      "文獻上「乳酸閾值」至少指涉兩個不同的點（常記為 LT1 有氧閾值與 LT2 無氧閾值）。看數字時要確認講的是哪一個。",
  },
  {
    id: "lthr",
    term: "乳酸閾值心率",
    aka: "LTHR",
    category: "threshold",
    summary: "在乳酸閾值強度下的心率。",
    reading: "常被用來定義心率訓練區間的上緣。它比最大心率更貼近訓練實務。",
    computed: "優先採用裝置回報的估計值，來源有多個時依既定的優先順序取用，並記錄採用了哪一個。",
  },
  {
    id: "dfa-a1",
    term: "DFA-α1",
    aka: "Detrended Fluctuation Analysis α1",
    category: "threshold",
    summary: "從逐拍心跳間期的碎形特性推估有氧閾值的方法，可在不抽血的情況下估計 LT1。",
    reading: "α1 由 1.0 往 0.5 下降，通常被解讀為跨過有氧閾值。",
    caveat:
      "需要逐拍 R-R 間期，多數裝置的活動檔案不會輸出；而且對雜訊極度敏感，光學心率通常不夠，需要心率帶。這是研究中的方法，不是已定論的標準。",
  },
  {
    id: "hr-reserve",
    term: "心率儲備",
    aka: "HRR · Heart Rate Reserve",
    category: "threshold",
    summary: "最大心率減靜息心率，用來把絕對心率換算成個人化的相對強度。",
    computed: "強度比例 = (當下心率 − 靜息心率) / (最大心率 − 靜息心率)。",
    reading: "比單純用「最大心率百分比」更公平，因為它把個人靜息心率的差異納入。",
  },

  // --- 跑步動態 --------------------------------------------------------------
  {
    id: "cadence",
    term: "步頻",
    aka: "Cadence (spm)",
    category: "form",
    summary: "每分鐘的總步數。",
    reading:
      "步頻會隨配速自然上升。刻意提高步頻通常會縮短步幅、降低垂直振幅，但「180 才正確」並沒有證據支持——個體差異很大。",
  },
  {
    id: "stride-length",
    term: "步幅",
    aka: "Stride length",
    category: "form",
    summary: "每一步前進的距離。",
    computed: "由速度與步頻推導：速度 = 步幅 × 步頻。",
    reading: "同配速下步幅與步頻互為代價。要變快，兩者至少要有一個上升。",
  },
  {
    id: "vertical-oscillation",
    term: "垂直振幅",
    aka: "Vertical oscillation (cm)",
    category: "form",
    summary: "每一步軀幹上下移動的幅度。",
    reading: "上下跳動的能量不會讓你前進，所以一般認為越小越有效率。",
    caveat: "單看絕對值意義有限，因為它會隨身高與步幅變化。垂直比更適合跨個體比較。",
  },
  {
    id: "vertical-ratio",
    term: "垂直比",
    aka: "Vertical ratio (%)",
    category: "form",
    summary: "垂直振幅除以步幅，是跑步經濟性的常用代理指標。",
    reading: "數值越低代表同樣的上下起伏換到更多前進距離。這是跑步動態裡較值得追蹤的一項。",
  },
  {
    id: "gct",
    term: "觸地時間",
    aka: "GCT · Ground Contact Time (ms)",
    category: "form",
    summary: "每一步腳掌停留在地面的時間。",
    reading: "跑得越快通常越短。同配速下觸地時間縮短，常被視為跑姿效率的改善。",
  },
  {
    id: "gct-balance",
    term: "觸地平衡",
    aka: "GCT balance (%)",
    category: "form",
    summary: "左右腳觸地時間的比例，50/50 為完全對稱。",
    reading: "越接近 50/50 越對稱。疲勞、傷後代償或路面傾斜都可能讓它偏向一側。",
    caveat:
      "小幅不對稱在健康跑者身上很常見，本身不是問題。持續且明顯的偏移、又伴隨疼痛時才值得追。",
  },
  {
    id: "running-power",
    term: "跑步功率",
    aka: "Running power (W)",
    category: "form",
    summary: "廠商用跑步動態估算出的力學輸出。",
    reading: "只在同一支手錶、同一套演算法內比較才有意義——當成自己的相對強度指標，不要和別人對數字。",
    caveat:
      "與自行車功率不同，跑步功率沒有公認的定義，各家演算法互不相容，數值不可跨品牌比較。特別注意：手錶回報的「功能性閾值功率」是**跑步**功率，不是自行車 FTP。",
  },

  // --- 恢復 ------------------------------------------------------------------
  {
    id: "recovery-score",
    term: "恢復分數",
    aka: "Recovery score",
    category: "recovery",
    summary: "把當日多項生理指標合成一個 0–100 的分數與紅黃綠燈。",
    computed:
      "加權平均：HRV 0.30、靜息心率 0.25、睡眠 0.25、急性負荷 0.20。缺少的項目會被排除後重新分配權重，不以 0 代入；有效項目少於兩項時分數維持未知。66 以上為綠燈、40 以上為黃燈，其餘為紅燈。",
    reading:
      "綠燈代表各項指標都在自己的常態範圍內，紅燈代表多項同時偏離。分數旁邊的元件明細比總分更有用——它會告訴你是睡眠還是 HRV 把分數拉下來的。",
    caveat: "它描述的是「今天身體的狀態」，不是「今天該不該練」。訓練決策還要看課表脈絡與主觀感受。",
  },
  {
    id: "hrv",
    term: "心率變異度",
    aka: "HRV · Heart Rate Variability",
    category: "recovery",
    summary: "心跳間期的變動程度，反映自律神經的狀態。",
    reading: "看的是相對自己基線的趨勢，不是絕對值。單日下降很常見，連續多日偏離基線才有意義。",
    caveat:
      "量測時機、姿勢、酒精、疾病、甚至前一晚吃太飽都會影響。跨人比較 HRV 幾乎沒有意義。",
  },
  {
    id: "resting-hr",
    term: "靜息心率",
    aka: "RHR · Resting Heart Rate",
    category: "recovery",
    summary: "休息狀態下的心率，通常取睡眠期間的最低值。",
    reading: "長期下降通常代表有氧適應。突然高於基線數次心跳，常是疲勞、缺水或生病的早期訊號。",
  },
  {
    id: "sleep-debt",
    term: "睡眠債",
    aka: "Sleep debt",
    category: "recovery",
    summary: "近期睡眠時數相對於需求的累積缺口。",
    reading: "本頁以 14 天窗口累積。負值代表睡得比需求少，而且它會累積，不是睡一晚就清零。",
  },

  // --- 自行車 ----------------------------------------------------------------
  {
    id: "ftp",
    term: "功能性閾值功率",
    aka: "FTP · Functional Threshold Power",
    category: "cycling",
    summary: "約可維持一小時的最高平均功率，是自行車強度區間的基準。",
    reading:
      "所有自行車強度區間都以它為分母，所以 FTP estimate 偏高會讓每一堂課看起來都比實際輕鬆。它需要定期重測。",
    caveat:
      "手錶生理指標裡的 `functionalThresholdPower` 是**跑步**功率，不是自行車 FTP。這兩個數值不可互換，本頁的自行車 FTP 另外取用。",
  },
  {
    id: "tss",
    term: "訓練壓力分數",
    aka: "TSS · Training Stress Score",
    category: "cycling",
    summary: "以 FTP 為基準的自行車訓練量指標。以 FTP 強度騎一小時定義為 100。",
    reading: "與 TRIMP 用途類似，但基於功率而非心率，因此對間歇與衝刺的反應更即時。",
  },
  {
    id: "normalized-power",
    term: "標準化功率",
    aka: "NP · Normalized Power",
    category: "cycling",
    summary: "把功率變動造成的額外生理代價納入後的等效穩定功率。",
    reading: "起伏大的路段，標準化功率會明顯高於平均功率，那個差距就是變動本身的代價。",
  },
  {
    id: "intensity-factor",
    term: "強度係數",
    aka: "IF · Intensity Factor",
    category: "cycling",
    summary: "標準化功率除以 FTP。",
    reading: "0.75 左右是耐力騎，接近 1.0 代表接近閾值強度。",
  },

  // --- 計畫與週期化 ----------------------------------------------------------
  {
    id: "periodization",
    term: "週期化",
    aka: "Periodization",
    category: "planning",
    summary: "把訓練依時間分成有結構的階段，讓適應在目標日期達到高點。",
    reading: "常見結構是基礎期建立有氧與里程、專項期加入比賽配速強度、賽前減量讓疲勞退去。",
  },
  {
    id: "supercompensation",
    term: "超補償",
    aka: "Supercompensation",
    category: "planning",
    summary: "訓練造成疲勞、恢復後能力回升到高於原本水準的過程。",
    reading:
      "訓練效果發生在恢復期而不是課表當下。這就是為什麼「一直練」反而會停滯——沒有給超補償發生的時間。",
  },
  {
    id: "taper",
    term: "減量",
    aka: "Taper",
    category: "planning",
    summary: "賽前有計畫地降低訓練量、保留強度，讓疲勞退去而體能盡量保留。",
    reading:
      "通常減量的是「量」不是「強度」——完全停掉強度會讓身體失去比賽節奏。表現在數字上就是 ATL 快速下降、TSB 轉正而 CTL 只微幅下滑。",
  },
  {
    id: "polarized-training",
    term: "極化訓練",
    aka: "Polarized training",
    category: "planning",
    summary: "大部分訓練放在很輕鬆的強度、少部分放在很高的強度，刻意避開中間地帶。",
    reading:
      "常見比例約八成低強度、兩成高強度。相對的金字塔式分配則在中強度保留較多比重。兩者在文獻上都有支持，取決於項目與訓練階段。",
    caveat:
      "極化的關鍵不在高強度那 20%，而在低強度那 80% 真的夠低。多數人的問題是輕鬆跑跑太快。",
  },
];

export type GlossaryArticle = {
  id: string;
  title: string;
  /** Each paragraph is rendered separately; keep them short. */
  paragraphs: readonly string[];
  /** Glossary entry ids this article assumes you have read. */
  seeAlso?: readonly string[];
};

/** Longer explainers, for the ideas that a one-paragraph definition cannot carry. */
export const GLOSSARY_ARTICLES: readonly GlossaryArticle[] = [
  {
    id: "why-quantify-load",
    title: "為什麼要把訓練量化",
    paragraphs: [
      "訓練帶來進步的機制是：施加壓力 → 身體疲勞 → 恢復 → 能力回到比原本略高的水準。壓力太小不會有適應，太大則來不及恢復，累積下去就是過度訓練或受傷。",
      "問題是「壓力」很難靠感覺判斷。兩小時的輕鬆跑和四十分鐘的閾值課表，哪一個比較累？量化負荷就是為了讓這兩者可以放在同一個尺度上比較，並且看到它們如何隨週次累積。",
      "急性負荷代表你現在有多累，慢性負荷代表你長期累積了多少。兩者的關係——不論是相減得到的訓練壓力平衡，還是相除得到的急慢性比——才是有用的訊息。單看任何一個數字都容易誤判。",
      "要記得這些數字都是模型，不是量測。它們幫你看見趨勢與異常，但不會取代「今天腿感覺怎麼樣」。",
    ],
    seeAlso: ["trimp", "ctl", "atl", "tsb", "acwr"],
  },
  {
    id: "intensity-distribution",
    title: "強度該怎麼分配",
    paragraphs: [
      "耐力訓練最一致的發現之一是：訓練時間的大部分應該落在很輕鬆的強度。菁英耐力運動員普遍是八成左右低強度、兩成左右中高強度。",
      "低強度訓練發展的是粒線體密度、微血管化、脂肪代謝能力——這些適應需要的是「時間」，而且只有在強度夠低、可以累積足夠時數的情況下才練得到。強度一拉高，你能承受的總時數就掉下來。",
      "業餘跑者最常見的問題不是高強度做太少，而是輕鬆跑跑太快。落在中間地帶的課表累到無法支撐高量，又不夠刺激帶來高強度的適應，兩頭落空。這在文獻裡有時被稱為「黑洞」。",
      "所以極化訓練的重點其實在那 80%：輕鬆跑要真的能輕鬆到可以完整說話。如果做不到，通常代表配速太快了。",
    ],
    seeAlso: ["polarized-training", "lactate-threshold", "hr-reserve"],
  },
  {
    id: "thresholds-explained",
    title: "閾值到底是什麼",
    paragraphs: [
      "運動強度上升時，能量代謝的方式會經過兩個轉折。第一個轉折點附近，血乳酸開始高於靜息水準但仍能被清除並維持穩定；第二個轉折點之後，產生速率超過清除速率，乳酸持續累積，運動很快就無法維持。",
      "這兩個點常被記為 LT1（有氧閾值）與 LT2（無氧閾值／乳酸閾值）。日常講「閾值配速」多半指的是第二個，大約對應可以維持一小時的強度。",
      "為什麼閾值比最大攝氧量更能決定成績？因為比賽不是在最大攝氧量下跑完的。馬拉松大約在 VO₂max 的七到八成強度進行，決定成績的是「你能在多高的比例下維持多久」，那正是閾值描述的事。",
      "閾值可以訓練，而且比 VO₂max 更容易改變。這是閾值課表在耐力訓練裡份量吃重的原因。",
    ],
    seeAlso: ["lactate-threshold", "lthr", "dfa-a1", "vo2max"],
  },
  {
    id: "recovery-is-training",
    title: "恢復是訓練的一部分",
    paragraphs: [
      "適應發生在恢復期，不是在課表當下。這句話聽起來像老生常談，但它的實際意涵是：如果恢復不足，再多的訓練也不會轉成能力，只會轉成疲勞。",
      "睡眠是其中影響最大而且最可控的一項。生長激素分泌、肌肉修復、神經系統恢復都高度依賴睡眠，而睡眠不足的代價會累積——這就是睡眠債要看窗口累積而不是看單日的原因。",
      "心率變異度與靜息心率提供了自律神經狀態的間接窗口。它們最有用的讀法是相對自己的基線：單日的波動幾乎沒有訊息量，連續數日偏離基線才值得反應。",
      "也要誠實面對這些指標的極限。它們會被酒精、時差、生病、量測姿勢干擾，而且沒有任何一個數字能告訴你今天該不該練。它們是輸入，不是結論。",
    ],
    seeAlso: ["recovery-score", "hrv", "resting-hr", "sleep-debt"],
  },
  {
    id: "periodization-and-taper",
    title: "週期化與減量",
    paragraphs: [
      "如果每週都做一樣的訓練，身體會適應到那個刺激然後停下來。週期化就是刻意讓刺激隨時間改變，並且把疲勞安排在該累積的時候累積、該退去的時候退去。",
      "常見的結構是：基礎期用大量低強度建立有氧底子與結構耐受度；專項期把強度往比賽配速靠攏、量略降；賽前進入減量。中間穿插恢復週，讓累積的疲勞有機會轉成適應。",
      "減量的原則是「砍量、留強度」。訓練量下降讓疲勞退去，但保留少量高強度可以維持神經肌肉的比賽節奏。完全休息反而常讓人在比賽日感覺遲鈍。",
      "在數字上，一次成功的減量看起來會是：急性負荷明顯下降、訓練壓力平衡轉為正值，而慢性負荷只小幅下滑。如果慢性負荷掉得和急性一樣快，那通常代表減量開始得太早或砍得太深。",
    ],
    seeAlso: ["periodization", "taper", "supercompensation", "ctl", "atl", "tsb"],
  },
];

/** Every glossary entry id, mapped to its term.
 *
 * `TermLink` checks against this so a metric can never link to an anchor that
 * does not exist — a dead "?" is worse than no "?" at all.
 */
export const GLOSSARY_TERMS: ReadonlyMap<string, string> = new Map(
  GLOSSARY.map((entry) => [entry.id, entry.term]),
);
