import { useQuery } from "@tanstack/react-query";

import type {
  CyclingResponse,
  RunningFormResponse,
  ThresholdsResponse,
} from "../../api/client";
import {
  getPerformanceCycling,
  getPerformanceRunningForm,
  getPerformanceThresholds,
} from "../../api/client";
import { methodLabel, reasonLabel, sourceLabel } from "../../utils/labels";
import {
  AccessibleSeriesChart,
  type AccessibleChartDatum,
  type AccessibleChartSeries,
} from "../charts/AccessibleSeriesChart";
import { formatNumber, formatPace } from "../charts/chartUtils";
import { Card, EmptyState, ErrorState, Metric, Skeleton, Status } from "../ui";

export type PerformanceDomain = "running-form" | "thresholds" | "cycling";

type Coverage = RunningFormResponse["coverage"];

const RUNNING_FORM_LABELS: Record<
  RunningFormResponse["points"][number]["metric"],
  string
> = {
  cadence: "步頻",
  stride_length: "步幅",
  vertical_oscillation: "垂直振幅",
  vertical_ratio: "垂直比",
  ground_contact_time: "觸地時間",
  ground_contact_balance: "觸地平衡",
  running_power: "跑步功率",
  grade_adjusted_pace: "坡度校正配速",
};

const RUNNING_FORM_BENCHMARKS: Record<
  string,
  (val: number) => { tone: "positive" | "caution" | "neutral"; context: string }
> = {
  cadence: (val) => {
    if (val >= 175) return { tone: "positive", context: "理想步頻" };
    if (val >= 165) return { tone: "neutral", context: "良好" };
    return { tone: "caution", context: "步頻偏低" };
  },
  ground_contact_time: (val) => {
    if (val <= 225) return { tone: "positive", context: "觸地極短" };
    if (val <= 260) return { tone: "neutral", context: "標準範圍" };
    return { tone: "caution", context: "觸地偏長" };
  },
  vertical_ratio: (val) => {
    if (val <= 7.0) return { tone: "positive", context: "優異經濟性" };
    if (val <= 9.0) return { tone: "neutral", context: "標準範圍" };
    return { tone: "caution", context: "垂直耗損偏高" };
  },
  ground_contact_balance: (val) => {
    const diff = Math.abs(val - 50.0);
    if (diff <= 1.0) return { tone: "positive", context: "對稱均衡" };
    if (diff <= 2.5) return { tone: "neutral", context: "輕度偏單側" };
    return { tone: "caution", context: "左右失衡留意" };
  },
};

const CYCLING_COMPONENT_LABELS: Record<string, string> = {
  ftp: "FTP",
  tss: "TSS",
  if: "IF",
  zones: "心率區間",
  volume: "訓練量",
  weekly_load: "每週負荷",
  moving_time: "移動時間",
  distance: "距離",
};

function coveragePercent(coverage: Coverage): string {
  return coverage.ratio == null ? "—" : `${Math.round(coverage.ratio * 100)}%`;
}

function CoverageStatus({
  coverage,
  algorithmVersion,
}: {
  coverage: Coverage;
  algorithmVersion: string;
}) {
  return (
    <Status
      kind={
        coverage.state === "current"
          ? "positive"
          : coverage.state === "partial"
            ? "caution"
            : "unknown"
      }
      label={`資料涵蓋率 ${coveragePercent(coverage)}`}
      detail={reasonLabel(coverage.reason) ?? algorithmVersion}
    />
  );
}

function Provenance({
  sourceOwner,
  formulaOwner,
  method,
  sourceDate,
}: {
  sourceOwner: string;
  formulaOwner: string;
  method: string;
  sourceDate?: string | null;
}) {
  return (
    <p className="muted">
      來源：{sourceLabel(sourceOwner)}
      {sourceDate ? `（${sourceDate}）` : ""} · 方法：{methodLabel(method)} · Python 計算模組：
      <code>{formulaOwner}</code>
    </p>
  );
}

function formatRunningMeasurement(
  point: RunningFormResponse["points"][number] | undefined,
  valueKey: "value" | "rolling_10" = "value",
): string {
  if (!point) return "—";
  if (point.metric === "grade_adjusted_pace") {
    return `${formatPace(point[valueKey])} min/km`;
  }
  return `${formatNumber(point[valueKey])} ${point.unit}`;
}

function RunningFormCard({
  query,
}: {
  query: ReturnType<typeof useRunningFormQuery>;
}) {
  return (
    <Card id="running-form" aria-labelledby="running-form-title">
      <h2 id="running-form-title">跑步姿勢與效率</h2>
      {query.isPending ? (
        <Skeleton height="10rem" />
      ) : query.isError ? (
        <ErrorState
          title="跑步姿勢分析無法載入"
          onRetry={() => {
            void query.refetch();
          }}
        />
      ) : query.data.coverage.state === "missing" ? (
        <Status
          kind="unknown"
          label="跑步姿勢資料不足"
          detail={reasonLabel(query.data.missing_reason) ?? "活動未提供跑步動態資料"}
        />
      ) : (
        <>
          <CoverageStatus
            coverage={query.data.coverage}
            algorithmVersion={query.data.algorithm_version}
          />
          <section className="detail-summary" aria-label="最新跑步姿勢數值">
            {query.data.metric_coverage.map((metricCoverage) => {
              const point = [...query.data.points]
                .reverse()
                .find((candidate) => candidate.metric === metricCoverage.metric);
              const label =
                RUNNING_FORM_LABELS[
                  metricCoverage.metric as keyof typeof RUNNING_FORM_LABELS
                ] ?? metricCoverage.metric;
              const benchmark =
                point?.value != null && typeof point.value === "number"
                  ? RUNNING_FORM_BENCHMARKS[metricCoverage.metric]?.(point.value)
                  : undefined;
              return (
                <Metric
                  key={metricCoverage.metric}
                  label={label}
                  value={formatRunningMeasurement(point)}
                  context={benchmark?.context}
                  tone={benchmark?.tone}
                  detail={
                    point
                      ? `10 筆平均 ${formatRunningMeasurement(point, "rolling_10")} · 資料涵蓋率 ${coveragePercent(metricCoverage)}`
                      : `資料涵蓋率 ${coveragePercent(metricCoverage)}`
                  }
                />
              );
            })}
          </section>
          {query.data.points.length === 0 && (
            <EmptyState title="沒有跑步姿勢歷史" />
          )}
          <p className="muted">
            平滑值由 Python 分析核心以最近 10 筆有效觀測計算；缺值不補 0。
          </p>
          <section className="analytics-chart-grid" aria-label="跑步姿勢歷史趨勢">
            {query.data.metric_coverage.flatMap((metricCoverage) => {
              const metricPoints = query.data.points.filter(
                (point) => point.metric === metricCoverage.metric,
              );
              if (!metricPoints.length) return [];
              const label =
                RUNNING_FORM_LABELS[
                  metricCoverage.metric as keyof typeof RUNNING_FORM_LABELS
                ] ?? metricCoverage.metric;
              const pace = metricCoverage.metric === "grade_adjusted_pace";
              const formatValue = pace
                ? (value: number) => `${formatPace(value)} min/km`
                : undefined;
              return [
                <AccessibleSeriesChart
                  key={metricCoverage.metric}
                  title={`${label}趨勢`}
                  unit={metricCoverage.unit}
                  xLabel="日期"
                  reverse={pace}
                  points={metricPoints.map((point) => ({
                    key: `${point.activity_id}-${point.metric}`,
                    label: point.date,
                    values: {
                      value: point.value,
                      rolling_10: point.rolling_10,
                    },
                  }))}
                  series={[
                    {
                      key: "value",
                      label: "單次活動",
                      color: "var(--primary)",
                      formatValue,
                    },
                    {
                      key: "rolling_10",
                      label: "最近 10 筆平均",
                      color: "var(--positive)",
                      formatValue,
                    },
                  ]}
                />,
              ];
            })}
          </section>
          <Provenance
            sourceOwner={query.data.provenance.source_owner}
            formulaOwner={query.data.provenance.formula_owner}
            method={query.data.provenance.method}
            sourceDate={query.data.provenance.source_date}
          />
        </>
      )}
    </Card>
  );
}

function ThresholdsCard({
  query,
}: {
  query: ReturnType<typeof useThresholdsQuery>;
}) {
  return (
    <Card id="thresholds" aria-labelledby="thresholds-title">
      <h2 id="thresholds-title">乳酸閾值與 DFA HRVT</h2>
      {query.isPending ? (
        <Skeleton height="9rem" />
      ) : query.isError ? (
        <ErrorState
          title="閾值分析無法載入"
          onRetry={() => {
            void query.refetch();
          }}
        />
      ) : query.data.coverage.state === "missing" ? (
        <Status
          kind="unknown"
          label="閾值資料不足"
          detail={reasonLabel(query.data.missing_reason) ?? "沒有 Garmin 或 DFA 閾值估計"}
        />
      ) : (
        <>
          <CoverageStatus
            coverage={query.data.coverage}
            algorithmVersion={query.data.algorithm_version}
          />
          <section className="detail-summary" aria-label="最新閾值">
            <Metric
              label="跑步 LTHR"
              value={
                query.data.latest.running_lthr_bpm == null
                  ? "—"
                  : `${formatNumber(query.data.latest.running_lthr_bpm, 0)} bpm`
              }
            />
            <Metric
              label="LT 配速"
              value={
                query.data.latest.running_lt_pace_s_per_km == null
                  ? "—"
                  : `${formatPace(query.data.latest.running_lt_pace_s_per_km)} min/km`
              }
            />
            <Metric
              label="LT 跑步功率"
              value={
                query.data.latest.running_lt_power_w == null
                  ? "—"
                  : `${formatNumber(query.data.latest.running_lt_power_w, 0)} W`
              }
            />
            <Metric
              label="DFA HRVT1"
              value={
                query.data.latest.dfa_hrvt1_bpm == null
                  ? "—"
                  : `${formatNumber(query.data.latest.dfa_hrvt1_bpm, 0)} bpm`
              }
            />
            <Metric
              label="DFA HRVT2"
              value={
                query.data.latest.dfa_hrvt2_bpm == null
                  ? "—"
                  : `${formatNumber(query.data.latest.dfa_hrvt2_bpm, 0)} bpm`
                }
            />
            <Metric
              label="單車 LTHR"
              value={
                query.data.latest.cycling_lthr_bpm == null
                  ? "—"
                  : `${formatNumber(query.data.latest.cycling_lthr_bpm, 0)} bpm`
              }
            />
          </section>
          {query.data.points.length ? (
            <p className="muted">
              {query.data.points.length} 筆估計；Garmin 跑步閾值、DFA 與單車 FTP
              保持不同資料來源歸屬，不交叉混用。
            </p>
          ) : (
            <EmptyState title="沒有閾值歷史" />
          )}
          {query.data.provenance.map((item) => (
            <Provenance
              key={item.method}
              sourceOwner={item.source_owner}
              formulaOwner={item.formula_owner}
              method={item.method}
              sourceDate={item.source_date}
            />
          ))}
          <ThresholdHistory points={query.data.points} />
        </>
      )}
    </Card>
  );
}

function CyclingCard({
  query,
}: {
  query: ReturnType<typeof useCyclingQuery>;
}) {
  const latestWeek = query.data?.weekly_load.at(-1);
  const latestVolume = query.data?.volume.at(-1);
  const zones = query.data
    ? [...new Set(query.data.zones.map((point) => point.zone_index))]
    : [];
  return (
    <Card id="cycling" aria-labelledby="cycling-title">
      <h2 id="cycling-title">單車表現</h2>
      {query.isPending ? (
        <Skeleton height="10rem" />
      ) : query.isError ? (
        <ErrorState
          title="單車分析無法載入"
          onRetry={() => {
            void query.refetch();
          }}
        />
      ) : query.data.coverage.state === "missing" ? (
        <Status
          kind="unknown"
          label="單車資料不足"
          detail={reasonLabel(query.data.missing_reason) ?? "期間內沒有單車活動"}
        />
      ) : (
        <>
          <CoverageStatus
            coverage={query.data.coverage}
            algorithmVersion={query.data.algorithm_version}
          />
          <section className="detail-summary" aria-label="單車表現摘要">
            <Metric
              label="FTP"
              value={
                query.data.latest_ftp_w == null
                  ? "—"
                  : `${formatNumber(query.data.latest_ftp_w, 0)} W`
              }
              detail={methodLabel(query.data.ftp_provenance.method)}
            />
            <Metric
              label="單車 VO₂max"
              value={
                query.data.cycling_vo2max == null
                  ? "—"
                  : formatNumber(query.data.cycling_vo2max)
              }
            />
            <Metric label="騎乘次數" value={query.data.rides_total} />
            <Metric
              label="每週 TSS"
              value={latestWeek ? formatNumber(latestWeek.tss) : "—"}
              detail={
                latestWeek
                  ? `資料涵蓋率 ${Math.round(latestWeek.tss_coverage * 100)}%`
                  : undefined
              }
            />
            <Metric
              label="平均 IF"
              value={
                latestWeek?.if_mean == null
                  ? "—"
                  : formatNumber(latestWeek.if_mean, 2)
              }
            />
            <Metric
              label="移動時間"
              value={`${formatNumber(query.data.moving_time_h)} 小時`}
            />
            <Metric
              label="距離"
              value={`${formatNumber(query.data.distance_km)} km`}
            />
            <Metric
              label="4 週平均時間"
              value={
                latestVolume
                  ? `${formatNumber(latestVolume.moving_average_time_h)} 小時`
                  : "—"
              }
            />
          </section>
          <p className="muted">
            心率區間：{zones.length ? zones.map((zone) => `Z${zone}`).join("、") : "未提供"}
            。FTP 優先採心率偏折；不足時才使用 42 日單次騎乘估計的移動最大值。
          </p>
          {query.data.ftp_points.length === 0
            && query.data.weekly_load.length === 0
            && query.data.zones.length === 0
            && query.data.volume.length === 0 && (
              <EmptyState title="沒有單車歷史資料" />
            )}
          {query.data.component_coverage.map((component) => (
            <Status
              key={component.metric}
              kind={
                component.state === "current"
                  ? "positive"
                  : component.state === "partial"
                    ? "caution"
                    : "unknown"
              }
              label={`${CYCLING_COMPONENT_LABELS[component.metric] ?? component.metric} ${coveragePercent(component)}`}
              detail={reasonLabel(component.reason) ?? component.unit}
            />
          ))}
          {query.data.provenance.map((item) => (
            <Provenance
              key={`${item.formula_owner}-${item.method}`}
              sourceOwner={item.source_owner}
              formulaOwner={item.formula_owner}
              method={item.method}
              sourceDate={item.source_date}
            />
          ))}
          <CyclingHistory data={query.data} />
        </>
      )}
    </Card>
  );
}

function hasValue(points: AccessibleChartDatum[], keys: string[]): boolean {
  return points.some((point) =>
    keys.some((key) => {
      const value = point.values[key];
      return value != null && Number.isFinite(value);
    }),
  );
}

const HR_SERIES: AccessibleChartSeries[] = [
  { key: "running_lthr", label: "跑步 LTHR", color: "var(--danger)" },
  { key: "cycling_lthr", label: "單車 LTHR", color: "var(--caution)" },
  { key: "hrvt1", label: "DFA HRVT1", color: "var(--primary)" },
  { key: "hrvt2", label: "DFA HRVT2", color: "var(--positive)" },
];

function isCyclingSport(sport: string | null | undefined): boolean {
  return sport != null && ["cycling", "road_biking", "indoor_cycling", "mountain_biking"].includes(sport);
}

function ThresholdHistory({
  points,
}: {
  points: ThresholdsResponse["points"];
}) {
  const chartPoints: AccessibleChartDatum[] = points.map((point, index) => {
    const cycling = isCyclingSport(point.sport);
    return {
      key: `${point.date}-${point.method}-${point.activity_id ?? index}`,
      label: point.date,
      values: {
        running_lthr: !cycling ? point.lthr_bpm : null,
        cycling_lthr: cycling ? point.lthr_bpm : null,
        hrvt1: point.hrvt1_bpm,
        hrvt2: point.hrvt2_bpm,
        lt_pace: !cycling ? point.lt_pace_s_per_km : null,
        hrvt1_pace: point.hrvt1_pace_s_per_km,
        hrvt2_pace: point.hrvt2_pace_s_per_km,
        running_power: !cycling ? point.lt_power_w : null,
      },
    };
  });
  const paceSeries: AccessibleChartSeries[] = [
    {
      key: "lt_pace",
      label: "LT 配速",
      color: "var(--primary)",
      formatValue: (value) => `${formatPace(value)} min/km`,
    },
    {
      key: "hrvt1_pace",
      label: "HRVT1 配速",
      color: "var(--caution)",
      formatValue: (value) => `${formatPace(value)} min/km`,
    },
    {
      key: "hrvt2_pace",
      label: "HRVT2 配速",
      color: "var(--positive)",
      formatValue: (value) => `${formatPace(value)} min/km`,
    },
  ];
  return (
    <section className="analytics-chart-grid" aria-label="閾值歷史趨勢">
      {hasValue(chartPoints, HR_SERIES.map((series) => series.key)) && (
        <AccessibleSeriesChart
          title="心率閾值趨勢"
          unit="bpm"
          xLabel="日期"
          points={chartPoints}
          series={HR_SERIES}
          nonNegative
        />
      )}
      {hasValue(chartPoints, paceSeries.map((series) => series.key)) && (
        <AccessibleSeriesChart
          title="配速閾值趨勢"
          unit="s/km"
          xLabel="日期"
          points={chartPoints}
          series={paceSeries}
          reverse
          nonNegative
        />
      )}
      {hasValue(chartPoints, ["running_power"]) && (
        <AccessibleSeriesChart
          title="跑步功率閾值趨勢"
          unit="W"
          xLabel="日期"
          points={chartPoints}
          series={[
            {
              key: "running_power",
              label: "LT 跑步功率",
              color: "var(--positive)",
            },
          ]}
          nonNegative
        />
      )}
    </section>
  );
}

function CyclingHistory({
  data,
}: {
  data: CyclingResponse;
}) {
  const loadPoints: AccessibleChartDatum[] = data.weekly_load.map((point) => ({
    key: point.week_end,
    label: point.week_end,
    values: { tss: point.tss, if_mean: point.if_mean },
  }));
  const volumePoints: AccessibleChartDatum[] = data.volume.map((point) => ({
    key: point.week_end,
    label: point.week_end,
    values: {
      time: point.moving_time_h,
      time_average: point.moving_average_time_h,
      distance: point.distance_km,
      distance_average: point.moving_average_distance_km,
    },
  }));
  const zoneIndexes = [...new Set(data.zones.map((point) => point.zone_index))].sort(
    (left, right) => left - right,
  );
  const zoneRows = new Map<string, AccessibleChartDatum>();
  for (const point of data.zones) {
    const row = zoneRows.get(point.week_end) ?? {
      key: point.week_end,
      label: point.week_end,
      values: {},
    };
    row.values[`zone_${point.zone_index}`] = point.hours;
    zoneRows.set(point.week_end, row);
  }
  const zoneColors = [
    "var(--primary)",
    "var(--positive)",
    "var(--caution)",
    "var(--danger)",
    "var(--text-muted)",
  ];

  return (
    <section className="analytics-chart-grid" aria-label="單車歷史趨勢">
      {data.ftp_points.length > 0 && (
        <AccessibleSeriesChart
          title="FTP 估計趨勢"
          unit="W"
          xLabel="日期"
          points={data.ftp_points.map((point, index) => ({
            key: `${point.date}-${point.activity_id ?? index}`,
            label: point.date,
            values: { ftp: point.ftp_w },
          }))}
          series={[{ key: "ftp", label: "每次估計", color: "var(--positive)" }]}
          nonNegative
        />
      )}
      {loadPoints.length > 0 && (
        <AccessibleSeriesChart
          title="每週 TSS"
          unit="TSS"
          xLabel="週末"
          points={loadPoints}
          series={[{ key: "tss", label: "TSS", color: "var(--caution)" }]}
          nonNegative
        />
      )}
      {hasValue(loadPoints, ["if_mean"]) && (
        <AccessibleSeriesChart
          title="每週平均 IF"
          unit="IF"
          xLabel="週末"
          points={loadPoints}
          series={[{ key: "if_mean", label: "平均 IF", color: "var(--primary)" }]}
          nonNegative
        />
      )}
      {zoneRows.size > 0 && (
        <AccessibleSeriesChart
          title="每週心率區間"
          unit="h"
          xLabel="週末"
          points={[...zoneRows.values()]}
          series={zoneIndexes.map((zone, index) => ({
            key: `zone_${zone}`,
            label: `Z${zone}`,
            color: zoneColors[index % zoneColors.length],
          }))}
          nonNegative
        />
      )}
      {volumePoints.length > 0 && (
        <AccessibleSeriesChart
          title="每週騎乘時間"
          unit="h"
          xLabel="週末"
          points={volumePoints}
          series={[
            { key: "time", label: "騎乘時間", color: "var(--primary)" },
            {
              key: "time_average",
              label: "4 週平均",
              color: "var(--positive)",
            },
          ]}
          nonNegative
        />
      )}
      {volumePoints.length > 0 && (
        <AccessibleSeriesChart
          title="每週騎乘距離"
          unit="km"
          xLabel="週末"
          points={volumePoints}
          series={[
            { key: "distance", label: "距離", color: "var(--primary)" },
            {
              key: "distance_average",
              label: "4 週平均",
              color: "var(--positive)",
            },
          ]}
          nonNegative
        />
      )}
    </section>
  );
}

function useRunningFormQuery(
  days: number,
  asOf: string,
  enabled: boolean,
) {
  return useQuery({
    queryKey: ["performance", "running-form", days, asOf],
    queryFn: ({ signal }) => getPerformanceRunningForm(days, signal, asOf),
    enabled,
    retry: false,
  });
}

function useThresholdsQuery(days: number, asOf: string, enabled: boolean) {
  return useQuery({
    queryKey: ["performance", "thresholds", days, asOf],
    queryFn: ({ signal }) => getPerformanceThresholds(days, signal, asOf),
    enabled,
    retry: false,
  });
}

function useCyclingQuery(days: number, asOf: string, enabled: boolean) {
  return useQuery({
    queryKey: ["performance", "cycling", days, asOf],
    queryFn: ({ signal }) => getPerformanceCycling(days, signal, asOf),
    enabled,
    retry: false,
  });
}

export function PerformanceDomains({
  days,
  asOf,
  enabled,
  focus,
}: {
  days: number;
  asOf: string;
  enabled: boolean;
  focus?: PerformanceDomain;
}) {
  const runningForm = useRunningFormQuery(
    days,
    asOf,
    enabled && (!focus || focus === "running-form"),
  );
  const thresholds = useThresholdsQuery(
    days,
    asOf,
    enabled && (!focus || focus === "thresholds"),
  );
  const cycling = useCyclingQuery(
    days,
    asOf,
    enabled && (!focus || focus === "cycling"),
  );

  if (focus === "running-form") return <RunningFormCard query={runningForm} />;
  if (focus === "thresholds") return <ThresholdsCard query={thresholds} />;
  if (focus === "cycling") return <CyclingCard query={cycling} />;
  return (
    <>
      <RunningFormCard query={runningForm} />
      <ThresholdsCard query={thresholds} />
      <CyclingCard query={cycling} />
    </>
  );
}
