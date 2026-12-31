import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import type {
  PerformanceCurveResponse,
  PerformanceFitnessResponse,
  PerformanceLoadResponse,
  PrognosisResponse,
} from "../../api/client";
import {
  getPerformanceCurve,
  getPerformanceFitness,
  getPerformanceLoad,
  getPerformanceShape,
  getPrognosis,
} from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { formatDuration } from "../../utils/format";
import { methodLabel, qualityLabel, raceTargetLabel, reasonLabel } from "../../utils/labels";
import {
  acRatioTone,
  acRatioWorking,
  easyTrimpAdvice,
  peakContext,
  tsbWorking,
} from "../../utils/interpret";
import { AnalysisMaintenanceState } from "../analysis/AnalysisMaintenanceState";
import {
  AccessibleSeriesChart,
  type AccessibleChartDatum,
} from "../charts/AccessibleSeriesChart";
import { ChartAxes, ChartDataTable, ChartDetail } from "../charts/ChartPrimitives";
import {
  CHART_PLOT,
  CHART_VIEWBOX,
  formatDateTick,
  formatDistance,
  formatElapsed,
  formatNumber,
  formatPace,
  handleChartNavigationKeyDown,
  indexedTicks,
  makeTicks,
  paddedDomain,
  scaleLinear,
} from "../charts/chartUtils";
import { Card, EmptyState, ErrorState, Metric, Skeleton, Status } from "../ui";
import {
  PerformanceDomains,
  type PerformanceDomain,
} from "./PerformanceDomains";

function value(data: Record<string, unknown>, key: string): string {
  const candidate = data[key];
  return typeof candidate === "number" && Number.isFinite(candidate) ? candidate.toFixed(1) : "—";
}

function numericValue(valueToCheck: unknown): number | null {
  if (valueToCheck == null) return null;
  const parsed = Number(valueToCheck);
  return Number.isFinite(parsed) ? parsed : null;
}

function ShapeChart({ points, valueLabel }: { points: Array<Record<string, unknown>>; valueLabel: string }) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const chartPoints = points.flatMap((point, index) => {
    const ctl = numericValue(point.ctl);
    if (ctl == null) return [];
    return [{ date: String(point.date ?? index), ctl, atl: numericValue(point.atl), tsb: numericValue(point.tsb), point }];
  });
  if (!chartPoints.length) return <EmptyState title="沒有訓練狀態資料點" />;
  const series = [
    { key: "ctl" as const, label: valueLabel, color: "var(--primary)" },
    { key: "atl" as const, label: "ATL", color: "var(--danger)" },
    { key: "tsb" as const, label: "TSB", color: "var(--positive)" },
  ];
  const values = chartPoints.flatMap((point) => series.flatMap(({ key }) => point[key] == null ? [] : [point[key] as number]));
  const yDomain = paddedDomain(values, 1);
  const xDomain: [number, number] = [0, Math.max(chartPoints.length - 1, 1)];
  const xTicks = indexedTicks(chartPoints.map((point) => formatDateTick(point.date))).map((tick) => ({ ...tick, position: scaleLinear(tick.position, xDomain, [CHART_PLOT.left, CHART_PLOT.right]) }));
  const yTicks = makeTicks(yDomain, 5).map((tick) => ({ position: scaleLinear(tick, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]), label: formatNumber(tick) }));
  const selected = selectedIndex == null ? null : chartPoints[selectedIndex];
  const selectedExtraRows = selected ? series.flatMap(({ key, label }) => selected[key] == null ? [] : [{ label, value: formatNumber(selected[key] as number) }]) : [];

  return (
    <div className="chart-frame">
      <header className="chart-panel-header"><h3>CTL／ATL／TSB</h3><span>Y 軸：訓練負荷</span></header>
      <div className="chart-legend" aria-label="圖例">{series.map((item) => <span key={item.key} style={{ color: item.color }}>{item.label}</span>)}</div>
      <svg
        viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
        role="group"
        aria-label="CTL ATL TSB 圖表；可用方向鍵查看資料點"
        tabIndex={0}
        onKeyDown={(event) => handleChartNavigationKeyDown(
          event,
          selectedIndex,
          chartPoints.length,
          setSelectedIndex,
        )}
      >
        <title>CTL、ATL 與 TSB 隨日期變化；聚焦後可用方向鍵查看三項數值</title>
        <ChartAxes xTicks={xTicks} yTicks={yTicks} xLabel="日期" yLabel="訓練負荷" />
        {yDomain[0] <= 0 && yDomain[1] >= 0 && (
          <line
            x1={CHART_PLOT.left}
            x2={CHART_PLOT.right}
            y1={scaleLinear(0, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}
            y2={scaleLinear(0, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}
            stroke="var(--border)"
            strokeDasharray="4 4"
            className="chart-zero-line"
          />
        )}
        {series.map(({ key, color }) => {
          let started = false;
          const path = chartPoints.flatMap((point, index) => {
            if (point[key] == null) return [];
            const command = started ? "L" : "M";
            started = true;
            return [`${command}${scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right])},${scaleLinear(point[key] as number, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}`];
          }).join(" ");
          return path ? <path key={key} className="chart-line" d={path} stroke={color} /> : null;
        })}
        {chartPoints.map((point, index) => {
          const x = scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right]);
          const y = scaleLinear(point.ctl, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]);
          return <circle key={`${point.date}-${index}`} className="chart-point" cx={x} cy={y} r={selectedIndex === index ? 5 : 3.5} fill="var(--primary)" aria-hidden="true" data-label={`CTL ${point.date} ${formatNumber(point.ctl)}`} onClick={() => setSelectedIndex(index)} />;
        })}
      </svg>
      <small className="chart-help">X 軸為日期、Y 軸同時顯示 CTL、ATL 與 TSB；聚焦圖表後可用方向鍵查看資料點，TSB 可為負值。</small>
      <div className="chart-zone-pills" aria-label="TSB 狀態指標區間參考">
        <span className="chart-zone-pill tone-positive">TSB &gt; 0：體能新鮮（備賽/適應）</span>
        <span className="chart-zone-pill tone-neutral">TSB 0 ~ -10：中性維持</span>
        <span className="chart-zone-pill tone-caution">TSB -10 ~ -30：最佳適應刺激區</span>
        <span className="chart-zone-pill tone-danger">TSB &lt; -30：過度疲勞警告</span>
      </div>
      {selected && <ChartDetail title="CTL 詳細資料" rows={[{ label: "日期", value: selected.date }, ...selectedExtraRows]} />}
      <ChartDataTable
        title="CTL／ATL／TSB 訓練狀態數值"
        columns={["日期", valueLabel, "ATL", "TSB"]}
        rows={chartPoints.map((point, index) => ({
          key: `${point.date}-${index}`,
          cells: [
            point.date,
            formatNumber(point.ctl),
            point.atl == null ? "資料不足" : formatNumber(point.atl),
            point.tsb == null ? "資料不足" : formatNumber(point.tsb),
          ],
        }))}
      />
    </div>
  );
}

const CURVE_META: Record<string, { label: string; axisUnit: string }> = {
  pace: { label: "配速", axisUnit: "min/km" },
  power: { label: "功率", axisUnit: "W" },
  hr: { label: "心率", axisUnit: "bpm" },
};

function curveValue(metric: string, valueToFormat: number, unit: string): string {
  if (metric === "pace") return `${formatPace(valueToFormat)} min/km（${formatNumber(valueToFormat, 0)} ${unit}）`;
  return `${formatNumber(valueToFormat)} ${unit}`;
}

/** Zone names as Daniels writes them, spelled out for a reader who does not. */
const DANIELS_ZONES: Record<string, { name: string; use: string }> = {
  E: { name: "輕鬆跑 E", use: "大部分的里程都該在這裡。能邊跑邊講完整句子。" },
  M: { name: "馬拉松配速 M", use: "全馬目標配速，用來熟悉比賽節奏。" },
  T: { name: "閾值 T", use: "可以維持約一小時的強度。節奏跑與長間歇的配速。" },
  I: { name: "間歇 I", use: "刺激最大攝氧量，單趟通常 3–5 分鐘。" },
  R: { name: "重複 R", use: "訓練速度與跑步經濟性，單趟很短、休息很足。" },
};

/** Prescribed paces per zone, and what they were derived from.
 *
 * These are what to run tomorrow, so they cannot be a statistic of the
 * selected window: an athlete who has not raced in 90 days still needs paces.
 * When there is no race in the window the basis is effective VO2max, which is
 * a weaker footing — so the panel says so rather than presenting both the same
 * way.
 */
function TrainingPaces({
  paces,
  vdot,
  basis,
}: {
  paces: { zone: string; seconds_per_km: number }[];
  vdot: number | null | undefined;
  basis: string | null | undefined;
}) {
  if (paces.length === 0) {
    return (
      <EmptyState title="還算不出訓練配速">
        需要至少一次有配速與心率的跑步，或一筆標準距離的最佳成績。
      </EmptyState>
    );
  }
  return (
    <section className="training-paces">
      <div className="section-heading">
        <h3>訓練配速</h3>
        <span className="ui-detail">
          {basis === "race_bests"
            ? `依比賽最佳成績推得的 VDOT ${vdot == null ? "" : formatNumber(vdot)}`
            : `依有效 VO₂max 推得的 VDOT ${vdot == null ? "" : formatNumber(vdot)}（期間內沒有標準距離成績）`}
        </span>
      </div>
      <ul className="report-list pace-list">
        {paces.map((pace) => {
          const zone = DANIELS_ZONES[pace.zone];
          return (
            <li key={pace.zone}>
              <span>
                <strong>{zone?.name ?? pace.zone}</strong>
                {zone && <small className="ui-detail">{zone.use}</small>}
              </span>
              <strong>{formatPace(pace.seconds_per_km)} /km</strong>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function PrognosisMatrix({ data }: { data: PrognosisResponse }) {
  if (!data.items.length) {
    return <Status kind="unknown" label="預測資料不足" detail={reasonLabel(typeof data.quality.reason === "string" ? data.quality.reason : null) ?? "沒有足夠的跑步最佳成績可作為估算基礎。"} />;
  }
  const models = [...new Set(data.items.map((item) => item.model))].sort();
  const targets = [...new Map(data.items.map((item) => [item.target_key, item.label])).entries()];
  return (
    <div className="ui-table-wrap">
      <table className="ui-table">
        <caption>
          「實績」是你在這個距離真正跑出來的最好成績；其餘欄位是依不同模型的推估。
        </caption>
        <thead><tr><th scope="col">距離</th><th scope="col">實績</th>{models.map((model) => <th scope="col" key={model}>{methodLabel(model)}</th>)}</tr></thead>
        <tbody>
          {targets.map(([targetKey, label]) => {
            const best = data.items.find((candidate) => candidate.target_key === targetKey && candidate.best_s != null);
            return (
            <tr key={targetKey}>
              <th scope="row">{raceTargetLabel(targetKey, label)}</th>
              <td>
                {/* A prediction beside the real result is the difference
                    between "trust me" and something the athlete can judge. */}
                {best?.best_s == null ? (
                  <span className="ui-detail">尚無紀錄</span>
                ) : (
                  <>
                    <strong>{formatDuration(best.best_s)}</strong>
                    {best.best_on && <small className="ui-detail">{best.best_on}</small>}
                  </>
                )}
              </td>
              {models.map((model) => {
                const item = data.items.find((candidate) => candidate.target_key === targetKey && candidate.model === model);
                if (!item) return <td key={model}>—</td>;
                const basis = item.basis as Record<string, unknown>;
                return (
                  <td key={model}>
                    <strong>{formatDuration(item.predicted_s)}</strong>
                    <small className="ui-detail">估算基礎 {String(basis.distance_key ?? "—")} · {qualityLabel(typeof item.quality.level === "string" ? item.quality.level : null)}</small>
                  </td>
                );
              })}
            </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function LoadHistory({ data }: { data: PerformanceLoadResponse }) {
  if (
    data.points.length === 0
    && data.sport_ctl.length === 0
    && data.relative_trimp.length === 0
  ) {
    return <EmptyState title="沒有負荷歷史資料" />;
  }
  const points: AccessibleChartDatum[] = data.points.map((point) => ({
    key: point.date,
    label: point.date,
    values: {
      ctl: point.ctl,
      atl: point.atl,
      tsb: point.tsb,
      trimp: point.trimp,
      ac_ratio: point.ac_ratio,
      monotony: point.monotony,
      strain: point.strain,
    },
  }));
  const sportGroups = [...new Set(data.sport_ctl.map((point) => point.group))].sort();
  const sportRows = new Map<string, AccessibleChartDatum>();
  for (const point of data.sport_ctl) {
    const row = sportRows.get(point.date) ?? {
      key: point.date,
      label: point.date,
      values: {},
    };
    row.values[point.group] = point.ctl;
    sportRows.set(point.date, row);
  }
  const relativePoints: AccessibleChartDatum[] = data.relative_trimp.map((point) => ({
    key: String(point.activity_id),
    label: `#${point.activity_id}`,
    values: { relative_trimp: point.relative_trimp },
  }));
  const colors = [
    "var(--primary)",
    "var(--positive)",
    "var(--caution)",
    "var(--danger)",
    "var(--text-muted)",
  ];

  return (
    <section className="analytics-chart-grid" aria-label="負荷歷史趨勢">
      <AccessibleSeriesChart
        title="CTL／ATL／TSB"
            explain="體能（CTL）走勢緩慢上升代表訓練累積有效；疲勞（ATL）短期衝高是正常刺激。兩線的差就是狀態（TSB），比賽前通常會刻意讓它轉正。要注意的是 CTL 與 TSB 同時上升——那多半是停練，不是變強。"
        unit="負荷"
        xLabel="日期"
        points={points}
        series={[
          { key: "ctl", label: "CTL", color: "var(--primary)" },
          { key: "atl", label: "ATL", color: "var(--danger)" },
          { key: "tsb", label: "TSB", color: "var(--positive)" },
        ]}
      />
      <AccessibleSeriesChart
        title="每日 TRIMP"
            explain="每一天的訓練衝量。看的是起伏而不是高度：硬的日子要夠硬、輕的日子要夠輕。連續一整排中等高度的柱子，正是下面「單調性」會偏高的原因。"
        unit="TRIMP"
        xLabel="日期"
        points={points}
        series={[{ key: "trimp", label: "TRIMP", color: "var(--caution)" }]}
        nonNegative
      />
      {data.points.some((point) => point.ac_ratio != null) && (
        <AccessibleSeriesChart
          title="急慢性負荷比"
            explain="本週訓練量相對於已經適應的訓練量。這是「這週加太快了嗎」的粗略提醒，不是受傷風險預測——它與受傷率的關聯在運動科學界仍有爭議。"
          unit="A:C"
          xLabel="日期"
          points={points}
          series={[{ key: "ac_ratio", label: "A:C", color: "var(--primary)" }]}
          nonNegative
        />
      )}
      {data.points.some((point) => point.monotony != null) && (
        <AccessibleSeriesChart
          title="單調性"
            explain="一週之內每日負荷是否過於平均。數值高代表缺乏輕重起伏；同樣的週總量，安排得越單調，身體承受的壓力越大。"
          unit="0–1"
          xLabel="日期"
          points={points}
          series={[{ key: "monotony", label: "單調性", color: "var(--caution)" }]}
          nonNegative
        />
      )}
      {data.points.some((point) => point.strain != null) && (
        <AccessibleSeriesChart
          title="訓練壓力"
            explain="週總負荷乘上單調度。它同時懲罰「量太大」和「安排太平均」兩件事，所以量沒變但曲線往上，代表課表變單調了。"
          unit="strain"
          xLabel="日期"
          points={points}
          series={[{ key: "strain", label: "訓練壓力", color: "var(--danger)" }]}
          nonNegative
        />
      )}
      {sportRows.size > 0 && (
        <AccessibleSeriesChart
          title="分運動 CTL"
            explain="體能拆到各項運動。跑步 CTL 下降但總 CTL 持平，代表訓練重心換到了別的運動——這在總量曲線上是看不出來的。"
          unit="CTL"
          xLabel="日期"
          points={[...sportRows.values()]}
          series={sportGroups.map((group, index) => ({
            key: group,
            label: group,
            color: colors[index % colors.length],
          }))}
          nonNegative
        />
      )}
      {relativePoints.length > 0 && (
        <AccessibleSeriesChart
          title="相對 TRIMP"
            explain="每小時的訓練衝量，也就是這一趟練得多密集。同樣兩小時，長慢跑和間歇課在這張圖上會分得很開。"
          unit="TRIMP/h"
          xLabel="活動"
          points={relativePoints}
          series={[
            {
              key: "relative_trimp",
              label: "相對 TRIMP",
              color: "var(--positive)",
            },
          ]}
          nonNegative
        />
      )}
    </section>
  );
}

function FitnessHistory({ data }: { data: PerformanceFitnessResponse }) {
  const vo2Rows = new Map<string, AccessibleChartDatum>();
  for (const point of data.effective_vo2_points) {
    const row = vo2Rows.get(point.date) ?? {
      key: point.date,
      label: point.date,
      values: {},
    };
    row.values.effective = point.vo2max;
    vo2Rows.set(point.date, row);
  }
  for (const point of data.native_vo2_points) {
    const row = vo2Rows.get(point.date) ?? {
      key: point.date,
      label: point.date,
      values: {},
    };
    row.values.running = point.running;
    row.values.cycling = point.cycling;
    vo2Rows.set(point.date, row);
  }
  const pbDistances = [...new Set(data.pb_progression.map((point) => point.distance_key))].sort();
  const pbRows = new Map<string, AccessibleChartDatum>();
  for (const point of data.pb_progression) {
    const row = pbRows.get(point.date) ?? {
      key: point.date,
      label: point.date,
      values: {},
    };
    row.values[point.distance_key] = point.duration_s / 60;
    pbRows.set(point.date, row);
  }
  const colors = [
    "var(--primary)",
    "var(--positive)",
    "var(--caution)",
    "var(--danger)",
    "var(--text-muted)",
  ];

  return (
    <>
      <section className="detail-summary" aria-label="馬拉松狀態組成">
        <Metric
          label="每週里程"
          value={`${formatNumber(data.marathon_shape.weekly_mileage_km)} km`}
        />
        <Metric
          label="長跑完成度"
          value={`${formatNumber(data.marathon_shape.long_run_completion * 100)}%`}
        />
        <Metric
          label="目標距離"
          value={`${formatNumber(data.marathon_shape.target_distance_km)} km`}
        />
        <Metric
          label="里程權重"
          value={`${formatNumber(data.marathon_shape.mileage_weight * 100)}%`}
        />
      </section>
      <section className="analytics-chart-grid" aria-label="體能歷史趨勢">
        {vo2Rows.size === 0 && pbRows.size === 0 && (
          <EmptyState title="沒有體能歷史資料" />
        )}
        {vo2Rows.size > 0 && (
          <AccessibleSeriesChart
            title="VO₂max 比較"
            explain="手錶的原生估計與本程式從配速／心率反推的「有效 VO₂max」並排。看的是趨勢線而不是單點：兩條線的絕對值不會一致，但方向應該一致；若長期背離，通常是心率資料或校正係數有問題。"
            unit="VO₂max"
            xLabel="日期"
            points={[...vo2Rows.values()]}
            series={[
              { key: "effective", label: "有效 VO₂max", color: "var(--primary)" },
              { key: "running", label: "Garmin 跑步", color: "var(--caution)" },
              { key: "cycling", label: "Garmin 單車", color: "var(--positive)" },
            ]}
            nonNegative
          />
        )}
        {pbRows.size > 0 && (
          <AccessibleSeriesChart
            title="個人最佳進展"
            unit="分鐘"
            xLabel="日期"
            points={[...pbRows.values()]}
            series={pbDistances.map((distance, index) => ({
              key: distance,
              label: distance,
              color: colors[index % colors.length],
              formatValue: (minutes) => `${formatNumber(minutes)} 分鐘`,
            }))}
            reverse
            nonNegative
          />
        )}
      </section>
    </>
  );
}

function CurveChart({ points, metric, unit }: { points: PerformanceCurveResponse["points"]; metric: string; unit: string }) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const meta = CURVE_META[metric] ?? { label: metric, axisUnit: unit };
  const chartPoints = points.filter((point) => Number.isFinite(point.best_value));
  if (!chartPoints.length) return <EmptyState title="這段期間沒有最佳表現曲線" />;
  const values = chartPoints.map((point) => point.best_value);
  const padded = paddedDomain(values, metric === "pace" ? 5 : 1);
  const yDomain: [number, number] = [
    Math.max(0, padded[0]),
    Math.max(padded[1], metric === "pace" ? 5 : 1),
  ];
  const xDomain: [number, number] = [0, Math.max(chartPoints.length - 1, 1)];
  const xTicks = indexedTicks(chartPoints.map((point) => formatElapsed(point.duration_s))).map((tick) => ({ ...tick, position: scaleLinear(tick.position, xDomain, [CHART_PLOT.left, CHART_PLOT.right]) }));
  const yTicks = makeTicks(yDomain, 5).map((tick) => ({ position: scaleLinear(tick, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]), label: metric === "pace" ? formatPace(tick) : formatNumber(tick) }));
  const path = chartPoints.map((point, index) => `${index ? "L" : "M"}${scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right])},${scaleLinear(point.best_value, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}`).join(" ");
  const selected = selectedIndex == null ? null : chartPoints[selectedIndex];

  return (
    <div className="chart-frame">
      <header className="chart-panel-header"><h3>{meta.label}（{unit}）</h3><span>Y 軸：{meta.axisUnit}</span></header>
      <svg
        viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
        role="group"
        aria-label={`${meta.label}曲線圖表；可用方向鍵查看資料點`}
        tabIndex={0}
        onKeyDown={(event) => handleChartNavigationKeyDown(
          event,
          selectedIndex,
          chartPoints.length,
          setSelectedIndex,
        )}
      >
        <title>{meta.label}隨持續時間變化；聚焦後可用方向鍵查看詳細值</title>
        <ChartAxes xTicks={xTicks} yTicks={yTicks} xLabel="持續時間" yLabel={`${meta.label} (${meta.axisUnit})`} />
        <path className="chart-line" d={path} stroke="var(--primary)" />
        {chartPoints.map((point, index) => {
          const x = scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right]);
          const y = scaleLinear(point.best_value, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]);
          return <circle key={`${point.duration_s}-${point.activity_id}-${index}`} className="chart-point" cx={x} cy={y} r={selectedIndex === index ? 5 : 3.5} fill="var(--primary)" aria-hidden="true" data-label={`${meta.label} ${formatElapsed(point.duration_s)} ${curveValue(metric, point.best_value, unit)}`} onClick={() => setSelectedIndex(index)} />;
        })}
      </svg>
      <small className="chart-help">X 軸為最佳表現持續時間、Y 軸為 {meta.axisUnit}；聚焦圖表後可用方向鍵查看活動與精確數值。</small>
      {selected && <ChartDetail title={`${meta.label} 詳細資料`} rows={[{ label: "持續時間", value: formatElapsed(selected.duration_s) }, { label: "日期", value: selected.date }, { label: "活動編號", value: selected.activity_id }, { label: "最佳值", value: curveValue(metric, selected.best_value, unit) }, { label: "資料涵蓋率", value: `${Math.round(selected.coverage * 100)}%` }, ...(selected.distance_m == null ? [] : [{ label: "距離", value: formatDistance(selected.distance_m) }])]} />}
      <ChartDataTable
        title={`${meta.label}最佳表現曲線數值`}
        columns={["持續時間", "日期", "活動編號", "最佳值", "資料涵蓋率", "距離"]}
        rows={chartPoints.map((point, index) => ({
          key: `${point.duration_s}-${point.activity_id}-${index}`,
          cells: [
            formatElapsed(point.duration_s),
            point.date,
            point.activity_id,
            curveValue(metric, point.best_value, unit),
            `${Math.round(point.coverage * 100)}%`,
            point.distance_m == null ? "資料不足" : formatDistance(point.distance_m),
          ],
        }))}
      />
    </div>
  );
}

export type PerformanceFocus = PerformanceDomain | "load" | "fitness";

const DOMAIN_TITLES: Record<PerformanceFocus, string> = {
  load: "訓練負荷與狀態",
  fitness: "體能與成績預測",
  "running-form": "跑步姿勢與效率",
  thresholds: "乳酸閾值與 DFA HRVT",
  cycling: "單車表現",
};

export function PerformancePage({
  focusDomain,
}: {
  focusDomain?: PerformanceFocus;
} = {}) {
  const asOf = useLocalDateKey();
  const [days, setDays] = useState(90);
  const overview = focusDomain == null;
  const showLoad = overview || focusDomain === "load";
  const showFitness = overview || focusDomain === "fitness";
  const specializedDomain =
    focusDomain === "running-form" ||
    focusDomain === "thresholds" ||
    focusDomain === "cycling"
      ? focusDomain
      : undefined;
  const shape = useQuery({ queryKey: ["performance", "shape", days, asOf], queryFn: ({ signal }) => getPerformanceShape(days, signal, asOf), retry: false });
  const prognosis = useQuery({ queryKey: ["performance", "prognosis", asOf], queryFn: ({ signal }) => getPrognosis(signal, asOf), enabled: overview || focusDomain === "fitness", retry: false });
  const [metric, setMetric] = useState<"pace" | "power" | "hr">("pace");
  const [shapeScale, setShapeScale] = useState<"raw" | "normalized">("raw");
  const curves = useQuery({ queryKey: ["performance", "curves", metric, days, asOf], queryFn: ({ signal }) => getPerformanceCurve(metric, days, signal, asOf), enabled: overview, retry: false });
  const load = useQuery({ queryKey: ["performance", "load", days, asOf], queryFn: ({ signal }) => getPerformanceLoad(days, signal, asOf), enabled: shape.isSuccess && showLoad, retry: false });
  const fitness = useQuery({ queryKey: ["performance", "fitness", days, asOf], queryFn: ({ signal }) => getPerformanceFitness(days, signal, asOf), enabled: shape.isSuccess && showFitness, retry: false });
  if (shape.isPending || (overview && (prognosis.isPending || curves.isPending))) return <div className="page-content"><Skeleton width="280px" height="3rem" /><Skeleton height="220px" /></div>;
  if (shape.isError || (overview && (prognosis.isError || curves.isError))) {
    const error = shape.error ?? prognosis.error ?? curves.error;
    return <div className="page-content"><AnalysisMaintenanceState error={error} onRetry={() => { void shape.refetch(); void prognosis.refetch(); void curves.refetch(); }} /></div>;
  }
  const latest = shape.data.latest;
  const shapePoints = shape.data.points as Array<Record<string, unknown>>;
  const shapeValueKey = shapeScale === "normalized" ? "normalized_ctl" : "ctl";
  const shapeValueLabel = shapeScale === "normalized" ? "標準化 CTL" : "CTL";
  return (
    <div className="page-content performance-page">
      <header className="page-heading">
        <div><p className="eyebrow">表現分析</p><h1>{focusDomain ? DOMAIN_TITLES[focusDomain] : "表現趨勢"}</h1><p>{shape.data.from} — {shape.data.to} · 截至 {shape.data.as_of} · {shape.data.algorithm_version}</p></div>
        <label>分析期間<select aria-label="分析期間" value={days} onChange={(event) => setDays(Number(event.target.value))}><option value={30}>30 天</option><option value={90}>90 天</option><option value={180}>180 天</option><option value={365}>365 天</option><option value={730}>730 天</option></select></label>
      </header>
      <nav className="performance-domain-nav" aria-label="表現分析路由">
        <Link to="/performance">總覽</Link>
        <Link to="/performance/load">訓練負荷</Link>
        <Link to="/performance/fitness">體能</Link>
        <Link to="/performance/running-form">跑步姿勢</Link>
        <Link to="/performance/thresholds">乳酸閾值</Link>
        <Link to="/performance/cycling">單車</Link>
      </nav>
      <section className="detail-summary"><Metric label="CTL" value={value(latest, shapeValueKey)} context={peakContext(latest.ctl_max, latest.ctl_pct_all_time_max)} /><Metric label="ATL" value={value(latest, "atl")} context={peakContext(latest.atl_max, latest.atl_pct_all_time_max)} /><Metric label="A:C" value={value(latest, "ac_ratio")} context={acRatioWorking(latest.atl, latest.ctl, latest.ac_ratio_band)} tone={acRatioTone(latest.ac_ratio_band)} /><Metric label="有效 VO₂max" value={value(latest, "effective_vo2max_shape")} /><Metric label="馬拉松狀態" value={value(latest, "marathon_shape")} /></section>
      {overview && (
      <Card>
        <div className="section-heading"><h2>訓練狀態</h2><select aria-label="訓練狀態尺度" value={shapeScale} onChange={(event) => setShapeScale(event.target.value as typeof shapeScale)}><option value="raw">原始值</option><option value="normalized">標準化</option></select></div>
        <ShapeChart points={shapePoints.map((point) => ({ ...point, ctl: point[shapeValueKey] ?? point.ctl }))} valueLabel={shapeValueLabel} />
        <p className="muted">原始值使用原始 CTL；標準化只在 API 提供標準化 CTL 時切換，否則保留原始值。</p>
      </Card>
      )}
      {showLoad && <Card>
        <h2>負荷與體能</h2>
        {load.isPending ? <Skeleton height="7rem" /> : load.isError ? <ErrorState title="負荷分析無法載入" onRetry={() => { void load.refetch(); }} /> : load.data.coverage.state === "missing" ? <Status kind="unknown" label="負荷資料不足" detail={reasonLabel(load.data.missing_reason) ?? "沒有可計算的心率活動"} /> : (
          <>
            <Status kind={load.data.coverage.state === "current" ? "positive" : "caution"} label={`資料涵蓋率 ${Math.round((load.data.coverage.ratio ?? 0) * 100)}%`} detail={reasonLabel(load.data.coverage.reason) ?? load.data.algorithm_version} />
            {load.data.latest && <section className="detail-summary"><Metric label="CTL" value={formatNumber(load.data.latest.ctl)} /><Metric label="ATL" value={formatNumber(load.data.latest.atl)} /><Metric label="TSB" value={formatNumber(load.data.latest.tsb)} context={tsbWorking(load.data.latest.ctl, load.data.latest.atl, null)} /><Metric label="A:C" value={load.data.latest.ac_ratio == null ? "—" : formatNumber(load.data.latest.ac_ratio)} context={acRatioWorking(load.data.latest.atl, load.data.latest.ctl, load.data.latest.workload_band)} tone={acRatioTone(load.data.latest.workload_band)} /><Metric label="輕鬆 TRIMP" value={load.data.latest.easy_trimp == null ? "—" : formatNumber(load.data.latest.easy_trimp)} context={easyTrimpAdvice(load.data.latest.easy_trimp)} /></section>}
            <LoadHistory data={load.data} />
            <p className="muted">含 {load.data.sport_ctl.length} 個分運動 CTL 資料點與 {load.data.relative_trimp.length} 筆相對 TRIMP；公式由 Python 分析核心計算。</p>
          </>
        )}
      </Card>}
      {showFitness && <Card>
        <h2>體能</h2>
        {fitness.isPending ? <Skeleton height="8rem" /> : fitness.isError ? <ErrorState title="體能分析無法載入" onRetry={() => { void fitness.refetch(); }} /> : fitness.data.coverage.state === "missing" ? <Status kind="unknown" label="體能資料不足" detail={reasonLabel(fitness.data.missing_reason) ?? "沒有符合條件的跑步"} /> : (
          <>
            <Status kind={fitness.data.coverage.state === "current" ? "positive" : "caution"} label={`資料涵蓋率 ${Math.round((fitness.data.coverage.ratio ?? 0) * 100)}%`} detail={reasonLabel(fitness.data.coverage.reason) ?? fitness.data.algorithm_version} />
            <section className="detail-summary"><Metric label="有效 VO₂max" value={fitness.data.effective_vo2.shape == null ? "—" : formatNumber(fitness.data.effective_vo2.shape)} /><Metric label="VDOT" value={fitness.data.vdot == null ? "—" : formatNumber(fitness.data.vdot)} /><Metric label="馬拉松狀態" value={`${formatNumber(fitness.data.marathon_shape.shape_pct)}%`} /><Metric label="符合條件的跑步" value={fitness.data.effective_vo2.sample_count} /></section>
            <TrainingPaces basis={fitness.data.vdot_basis} paces={fitness.data.daniels_paces} vdot={fitness.data.vdot} />
            <FitnessHistory data={fitness.data} />
          </>
        )}
      </Card>}
      {focusDomain === "fitness" && (
        <Card>
          <h2>成績預測</h2>
          {prognosis.isPending ? (
            <Skeleton height="8rem" />
          ) : prognosis.isError ? (
            <ErrorState title="成績預測無法載入" onRetry={() => { void prognosis.refetch(); }} />
          ) : (
            <PrognosisMatrix data={prognosis.data} />
          )}
        </Card>
      )}
      {overview && <>
      <Card><div className="section-heading"><h2>{days} 天最佳表現曲線</h2><select aria-label="曲線指標" value={metric} onChange={(event) => setMetric(event.target.value as typeof metric)}><option value="pace">配速</option><option value="power">功率</option><option value="hr">心率</option></select></div><CurveChart points={curves.data!.points} metric={metric} unit={curves.data!.unit} /></Card>
      <Card><h2>成績預測</h2><PrognosisMatrix data={prognosis.data!} /></Card>
      </>}
      {(overview || specializedDomain) && <PerformanceDomains
        days={days}
        asOf={asOf}
        enabled={shape.isSuccess}
        focus={specializedDomain}
      />}
    </div>
  );
}
