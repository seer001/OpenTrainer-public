import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getWeeklyVolume } from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { sportGroupLabel } from "../../utils/labels";
import { WeeklyVolumeChart } from "../charts/WeeklyVolumeChart";
import { Button, ErrorState, InsufficientData, Skeleton } from "../ui";

const WEEKS = 12;

const METRIC_LABEL: Record<string, string> = {
  load: "負荷",
  distance: "距離",
  duration: "時間",
};

export function WeeklyVolumePanel() {
  const asOf = useLocalDateKey();
  const [metric, setMetric] = useState("load");
  const [group, setGroup] = useState<string | null>(null);
  const volume = useQuery({
    queryKey: ["reports", "weekly-volume", WEEKS, asOf],
    queryFn: ({ signal }) => getWeeklyVolume(WEEKS, asOf, signal),
    retry: false,
  });

  if (volume.isPending) return <Skeleton height="16rem" />;
  if (volume.isError) {
    return (
      <ErrorState
        title="週總量無法載入"
        detail="請稍後重試。"
        onRetry={() => void volume.refetch()}
      />
    );
  }

  const data = volume.data;
  // Every metric and every sport comes back in one response, so both switches
  // are instant — the reader comparing load against distance is asking the same
  // question in different units, not requesting a new page.
  const metrics = data.metrics ?? [];
  const groups = data.groups ?? [];
  const activeGroup = group != null && groups.includes(group) ? group : null;

  return (
    <div className="weekly-volume-panel">
      <div className="weekly-volume-controls">
        <div className="summary-period" role="group" aria-label="總量指標">
          {metrics.map((item) => (
            <Button
              key={item.name}
              variant={item.name === metric ? "primary" : "ghost"}
              aria-pressed={item.name === metric}
              onClick={() => setMetric(item.name)}
            >
              {METRIC_LABEL[item.name] ?? item.name}
            </Button>
          ))}
        </div>
        <label className="weekly-volume-group">
          運動
          <select
            value={activeGroup ?? ""}
            onChange={(event) => setGroup(event.target.value || null)}
            disabled={groups.length === 0}
          >
            <option value="">全部運動</option>
            {groups.map((item) => (
              <option key={item} value={item}>
                {sportGroupLabel(item)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {data.missing_reason || data.quality?.level === "insufficient" ? (
        <InsufficientData
          title="近 12 週沒有可統計的訓練"
          reasons={data.missing_reason ? [data.missing_reason] : []}
          fallback="同步訓練紀錄後這裡會顯示每週總量與趨勢。"
        />
      ) : (
        <WeeklyVolumeChart data={data} metric={metric} group={activeGroup} />
      )}
    </div>
  );
}
