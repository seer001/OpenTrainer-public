/**
 * Turning load figures into something a reader can act on.
 *
 * `CTL 49` and `TSB −2.5` are not readable on their own. Three things make
 * them readable, and this module supplies all three from data the API already
 * returns: the arithmetic with the numbers substituted in, where the value
 * sits against the athlete's own history, and which band it falls in.
 *
 * The bands themselves are named by the analysis core and only labelled here.
 * Restating the thresholds in the interface would give this application two
 * places to change them, and the glossary entry behind each metric's "?"
 * already carries the numeric ranges.
 */

const TSB_BAND_LABELS: Record<string, string> = {
  high_fatigue: "高疲勞",
  productive: "有效訓練區",
  neutral: "中性",
  fresh: "新鮮",
};

const AC_BAND_LABELS: Record<string, string> = {
  low_load: "訓練量偏低",
  balanced: "均衡",
  elevated_load: "偏高，留意",
  high_load: "明顯偏高",
  unknown: "資料不足",
};

export function tsbBandLabel(band: string | null | undefined): string | undefined {
  return band ? TSB_BAND_LABELS[band] : undefined;
}

export function acRatioBandLabel(band: string | null | undefined): string | undefined {
  return band ? AC_BAND_LABELS[band] : undefined;
}

export function tsbTone(band: string | null | undefined): "positive" | "caution" | "danger" | "neutral" {
  if (band === "high_fatigue") return "danger";
  if (band === "productive") return "positive";
  if (band === "fresh") return "positive";
  return "neutral";
}

export function acRatioTone(
  band: string | null | undefined,
): "positive" | "caution" | "danger" | "neutral" {
  if (band === "high_load") return "danger";
  if (band === "elevated_load") return "caution";
  if (band === "balanced") return "positive";
  return "neutral";
}

function round1(value: number): string {
  return value.toFixed(1);
}

/** How far a value has come, as a share of the athlete's own all-time peak.
 *
 * "49" means nothing; "49, against your peak of 123" means a great deal. The
 * percentage comes from the API, which computes it over the full history
 * rather than the visible window.
 */
export function peakContext(
  peak: number | null | undefined,
  pct: number | null | undefined,
): string | undefined {
  if (peak == null && pct == null) return undefined;
  const parts: string[] = [];
  if (peak != null) parts.push(`歷史最高 ${round1(peak)}`);
  if (pct != null) parts.push(`${Math.round(pct)}%`);
  return parts.join(" · ");
}

/** The subtraction behind TSB, with this athlete's numbers in it.
 *
 * Printing `49 - 50 = -1` rather than the definition is the clearest thing
 * the panel can do: a reader who cannot recall what TSB stands for can still
 * read a subtraction.
 */
export function tsbWorking(
  ctl: number | null | undefined,
  atl: number | null | undefined,
  band: string | null | undefined,
): string | undefined {
  const parts: string[] = [];
  if (ctl != null && atl != null) parts.push(`${round1(ctl)} − ${round1(atl)}`);
  const label = tsbBandLabel(band);
  if (label) parts.push(label);
  return parts.length ? parts.join(" · ") : undefined;
}

/** The division behind A:C, with the numbers in it. */
export function acRatioWorking(
  atl: number | null | undefined,
  ctl: number | null | undefined,
  band: string | null | undefined,
): string | undefined {
  const parts: string[] = [];
  if (atl != null && ctl != null && ctl !== 0) parts.push(`${round1(atl)} ÷ ${round1(ctl)}`);
  const label = acRatioBandLabel(band);
  if (label) parts.push(label);
  return parts.length ? parts.join(" · ") : undefined;
}

type Verdict = { label: string; tone: "positive" | "caution" };

/** How evenly ground contact is split, from the left foot's share in percent.
 *
 * An exact 50/50 split is a difference of zero, which is the best reading there
 * is rather than an absent one.
 */
export function contactBalanceVerdict(leftPct: number): Verdict {
  const diff = Math.abs(leftPct - 50);
  if (diff <= 1) return { label: "極佳對稱", tone: "positive" };
  if (diff <= 2) return { label: "正常範圍", tone: "positive" };
  return { label: "單側偏向", tone: "caution" };
}

export function cadenceVerdict(spm: number): Verdict {
  if (spm >= 180) return { label: "高效率節奏", tone: "positive" };
  if (spm >= 165) return { label: "穩定有氧", tone: "positive" };
  return { label: "步頻偏低", tone: "caution" };
}

/** The cadence strip: equal-width bands over unequal ranges of steps per minute. */
export const CADENCE_BANDS = [
  { label: "<150 spm", from: 140, to: 150, color: "#ef4444" },
  { label: "150–162 spm", from: 150, to: 163, color: "#f97316" },
  { label: "163–173 spm", from: 163, to: 174, color: "#10b981" },
  { label: "174–184 spm", from: 174, to: 185, color: "#00c0f3" },
  { label: "≥185 spm", from: 185, to: 200, color: "#8b5cf6" },
] as const;

/** Where a cadence falls on the strip, in percent of its width.
 *
 * Interpolated inside its own band. A single linear scale would drift out of
 * step with the colours, because the bands do not all span the same range.
 */
export function cadenceMeterPercent(cadence: number): number {
  const spm = Math.round(cadence);
  const index = CADENCE_BANDS.findIndex((band) => spm < band.to);
  if (index === -1) return 100;
  const { from, to } = CADENCE_BANDS[index];
  const within = Math.max(0, (spm - from) / (to - from));
  return ((index + within) / CADENCE_BANDS.length) * 100;
}

/** Tomorrow's easy-session ceiling, said as an instruction rather than a number.
 *
 * The analysis core already computes the TRIMP that would bring TSB back to
 * zero. Presented as a bare "輕鬆 TRIMP 39" it reads as one more statistic;
 * presented as a ceiling it is something to train by.
 */
export function easyTrimpAdvice(value: number | null | undefined): string | undefined {
  if (value == null || !Number.isFinite(value)) return undefined;
  if (value <= 0) return "今天再加訓練量會讓疲勞繼續累積";
  return `明天做到 ${Math.round(value)} TRIMP 以內，TSB 就會回到 0`;
}
