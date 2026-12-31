export function localDateKey(value: Date = new Date()): string {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function localDateDaysAgo(days: number, now: Date = new Date()): string {
  const value = new Date(now.getTime());
  value.setDate(value.getDate() - days);
  return localDateKey(value);
}

/** Dashboard summary window. Which day a week starts on is the athlete's
 *  choice (display preference `week_start`), and it has to match the Python
 *  analysis core's bucketing — see `analysis/weeks.py`. */
export type SummaryPeriod = "day" | "week" | "month" | "rolling30";

export const SUMMARY_PERIODS: ReadonlyArray<{ id: SummaryPeriod; label: string }> = [
  { id: "day", label: "每日" },
  { id: "week", label: "每週" },
  { id: "month", label: "每月" },
  { id: "rolling30", label: "近 30 天" },
];

function parseDateKey(key: string): Date {
  const [year, month, day] = key.split("-").map(Number);
  return new Date(year, month - 1, day);
}

/** Resolve a period into an inclusive `from`/`to` pair ending at `anchor`.
 *  Periods are anchored to a "to date", not projected forward, so a partial
 *  week or month reports what has happened rather than padding empty days. */
export function summaryRange(
  period: SummaryPeriod,
  anchor: string,
  weekStart: "monday" | "sunday" = "monday",
): { from: string; to: string } {
  const to = parseDateKey(anchor);
  const from = new Date(to.getTime());
  switch (period) {
    case "day":
      break;
    case "week":
      // getDay() is 0 for Sunday.
      from.setDate(from.getDate() - (weekStart === "sunday" ? from.getDay() : (from.getDay() + 6) % 7));
      break;
    case "month":
      from.setDate(1);
      break;
    case "rolling30":
      from.setDate(from.getDate() - 29);
      break;
  }
  return { from: localDateKey(from), to: localDateKey(to) };
}
