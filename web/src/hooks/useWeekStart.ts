import { useQuery } from "@tanstack/react-query";

import { getDisplayPreference } from "../api/client";

export type WeekStart = "monday" | "sunday";

/** The athlete's first day of the week, for anything that groups by week.
 *
 *  Falls back to Monday while loading and on failure rather than blocking: a
 *  chart that cannot read a display preference should still draw, on the
 *  convention the product has always used. Training-plan scheduling keeps its
 *  own Monday weeks regardless of this setting.
 */
export function useWeekStart(): WeekStart {
  const query = useQuery({
    queryKey: ["preferences", "display"],
    queryFn: ({ signal }) => getDisplayPreference(signal),
    retry: false,
    staleTime: 5 * 60 * 1000,
  });
  return query.data?.value.week_start === "sunday" ? "sunday" : "monday";
}
