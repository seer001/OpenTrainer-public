import { localDateKey } from "./date";

export type DateRange = { from: string; to: string };

export type RangePreset = { id: string; label: string; months?: number; yearToDate?: boolean };

export const DEFAULT_RANGE_PRESETS: readonly RangePreset[] = [
  { id: "3m", label: "近 3 個月", months: 3 },
  { id: "6m", label: "近 6 個月", months: 6 },
  { id: "12m", label: "近 1 年", months: 12 },
  { id: "ytd", label: "今年至今", yearToDate: true },
];

/** Resolve a preset against an anchor "to" date. Month arithmetic clamps
 *  overflow (e.g. 3 months before 31 May is 28/29 Feb, not 2/3 March). */
export function resolvePreset(preset: RangePreset, anchor: string): DateRange {
  const to = new Date(`${anchor}T12:00:00`);
  if (preset.yearToDate) {
    return { from: localDateKey(new Date(to.getFullYear(), 0, 1)), to: anchor };
  }
  const months = preset.months ?? 12;
  const day = to.getDate();
  const from = new Date(to.getFullYear(), to.getMonth() - months, 1);
  const lastDayOfMonth = new Date(from.getFullYear(), from.getMonth() + 1, 0).getDate();
  from.setDate(Math.min(day, lastDayOfMonth));
  return { from: localDateKey(from), to: anchor };
}
