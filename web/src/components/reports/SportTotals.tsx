import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getStatistics } from "../../api/client";
import { localDateDaysAgo, localDateKey } from "../../utils/date";
import { formatNumber } from "../charts/chartUtils";
import { sportGroupLabel } from "../../utils/labels";
import { Card, EmptyState, ErrorState, Skeleton } from "../ui";

type WindowId = "7d" | "30d" | "365d" | "ytd" | "all";

const WINDOWS: ReadonlyArray<{ id: WindowId; label: string }> = [
  { id: "7d", label: "近 7 天" },
  { id: "30d", label: "近 30 天" },
  { id: "365d", label: "近 365 天" },
  { id: "ytd", label: "今年至今" },
  { id: "all", label: "全部" },
];

/** The window's bounds, anchored on today rather than on the page's range.
 *
 * The point of this panel is answering "how much this year?" without
 * disturbing whatever period the rest of the page is showing.
 */
function boundsFor(id: WindowId, today: string): { from: string; to: string } {
  const year = today.slice(0, 4);
  switch (id) {
    case "7d":
      return { from: localDateDaysAgo(6), to: today };
    case "30d":
      return { from: localDateDaysAgo(29), to: today };
    case "365d":
      return { from: localDateDaysAgo(364), to: today };
    case "ytd":
      return { from: `${year}-01-01`, to: today };
    case "all":
      // Earlier than any plausible training history, and the endpoint reports
      // only the days it has.
      return { from: "1990-01-01", to: today };
  }
}

/**
 * Volume per sport over a window of its own.
 *
 * "How far have I run this year" and "ever" were both unreachable: the reports
 * range picker offers rolling windows and year-to-date, so an all-time total
 * had nowhere to come from, and answering any of these meant changing the
 * range for every other panel on the page.
 */
export function SportTotals() {
  const today = localDateKey();
  const [windowId, setWindowId] = useState<WindowId>("30d");
  const bounds = boundsFor(windowId, today);
  const stats = useQuery({
    queryKey: ["reports", "sport-totals", bounds.from, bounds.to],
    queryFn: ({ signal }) => getStatistics(bounds.from, bounds.to, "year", "distance", signal),
    retry: false,
  });

  return (
    <Card>
      <div className="section-heading">
        <h2>各運動總計</h2>
        <label className="sport-total-window">
          <span className="visually-hidden">統計期間</span>
          <select onChange={(event) => setWindowId(event.target.value as WindowId)} value={windowId}>
            {WINDOWS.map((option) => (
              <option key={option.id} value={option.id}>{option.label}</option>
            ))}
          </select>
        </label>
      </div>

      {stats.isPending && <Skeleton height="6rem" />}
      {stats.isError && (
        <ErrorState title="總計無法載入" onRetry={() => void stats.refetch()} />
      )}
      {stats.data && (stats.data.group_distribution.length === 0 ? (
        <EmptyState title="這段期間沒有活動" />
      ) : (
        <ul className="report-list sport-total-list">
          {stats.data.group_distribution.map((row) => (
            <li key={row.key}>
              <span>
                <strong>{sportGroupLabel(row.key)}</strong>
                <small className="ui-detail">{row.count} 次 · {formatNumber(row.moving_time_h)} 小時</small>
              </span>
              <strong>{formatNumber(row.distance_km)} km</strong>
            </li>
          ))}
        </ul>
      ))}
    </Card>
  );
}
