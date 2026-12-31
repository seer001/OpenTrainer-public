import { useState } from "react";

import type { RecoveryHistoryResponse } from "../../api/client";
import { reasonRemedy } from "../../utils/labels";
import { ChartAxes, ChartDetail } from "../charts/ChartPrimitives";
import {
  CHART_PLOT,
  CHART_VIEWBOX,
  formatDateTick,
  formatNumber,
  indexedTicks,
  makeTicks,
  paddedDomain,
  scaleLinear,
} from "../charts/chartUtils";

type RecoveryPoint = RecoveryHistoryResponse["points"][number];
type RecoveryMetric = Exclude<keyof RecoveryPoint, "date" | "light" | "algorithm_version">;

type Series = {
  key: RecoveryMetric;
  label: string;
  color: string;
};

type RecoveryTrendChartProps = {
  title: string;
  unit: string;
  points: RecoveryPoint[];
  series: Series[];
  /** What the trend shows and how to read it — a sentence, not axis labels. */
  explain?: string;
  nonNegative?: boolean;
};

/** The reason-code component a recovery series belongs to. */
function missingComponent(key: RecoveryMetric): string {
  if (key.startsWith("weight")) return "weight";
  if (key.startsWith("body_fat")) return "body_fat";
  if (key.startsWith("sleep_debt")) return "sleep_debt";
  if (key.startsWith("sleep")) return "sleep";
  if (key.startsWith("hrv")) return "hrv";
  return "rhr";
}

function metricValue(point: RecoveryPoint, key: RecoveryMetric): number | null {
  const value = point[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function seriesPath(
  points: RecoveryPoint[],
  key: RecoveryMetric,
  xDomain: [number, number],
  yDomain: [number, number],
): string {
  let connected = false;
  return points.flatMap((point, index) => {
    const value = metricValue(point, key);
    if (value == null) {
      connected = false;
      return [];
    }
    const command = connected ? "L" : "M";
    connected = true;
    return [
      `${command}${scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right])},${scaleLinear(value, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}`,
    ];
  }).join(" ");
}

export function RecoveryTrendChart({
  title,
  unit,
  points,
  series,
  nonNegative = true,
  explain,
}: RecoveryTrendChartProps) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const availableIndices = points.flatMap((point, index) => (
    series.some(({ key }) => metricValue(point, key) != null) ? [index] : []
  ));
  if (!availableIndices.length) {
    // Naming the series matters more than naming the chart: someone looking at
    // an empty HRV trend needs to know it is HRV that was never recorded, not
    // that the chart is broken.
    //
    // Whether there are *other* recovery days in the window decides what to
    // say. With none, the remedy is the shared one for the metric's source.
    // With days present but this one field null throughout, telling someone to
    // check they wore the watch would be wrong — it plainly was worn, and this
    // particular field simply is not in what the device or the sync provides.
    // A real case: sleep_score arrives every night while sleep_duration_s
    // never does.
    const names = series.map(({ label }) => label).join("、");
    if (!points.length) {
      return (
        <p className="chart-empty">
          期間內沒有任何恢復資料。{reasonRemedy("no_activities_in_window")}
        </p>
      );
    }
    const component = missingComponent(series[0].key);
    const selfReported = component === "weight" || component === "body_fat";
    return (
      <p className="chart-empty">
        {`期間內有恢復資料，但沒有「${names}」這一項。`}
        {selfReported
          ? reasonRemedy(`${component}:missing`)
          : "其他恢復指標有記錄到，所以不是沒戴錶——是裝置或同步沒有提供這個欄位。"}
      </p>
    );
  }

  const values = points.flatMap((point) => series.flatMap(({ key }) => {
    const value = metricValue(point, key);
    return value == null ? [] : [value];
  }));
  const padded = paddedDomain(values, unit === "h" ? 0.25 : 1);
  const yDomain: [number, number] = nonNegative
    ? [Math.max(0, padded[0]), Math.max(padded[1], 1)]
    : padded;
  const xDomain: [number, number] = [0, Math.max(points.length - 1, 1)];
  const xTicks = indexedTicks(points.map((point) => formatDateTick(point.date))).map((tick) => ({
    ...tick,
    position: scaleLinear(tick.position, xDomain, [CHART_PLOT.left, CHART_PLOT.right]),
  }));
  const yTicks = makeTicks(yDomain, 5).map((tick) => ({
    position: scaleLinear(tick, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]),
    label: formatNumber(tick),
  }));
  const selected = selectedIndex == null ? null : points[selectedIndex];

  function moveSelection(direction: -1 | 1) {
    if (selectedIndex == null) {
      setSelectedIndex(direction > 0 ? availableIndices[0] : availableIndices.at(-1) ?? null);
      return;
    }
    const position = availableIndices.indexOf(selectedIndex);
    const next = Math.min(
      availableIndices.length - 1,
      Math.max(0, position + direction),
    );
    setSelectedIndex(availableIndices[next]);
  }

  return (
    <div className="chart-frame recovery-trend-chart">
      <header className="chart-panel-header">
        <h3>{title}</h3>
        <span>Y 軸：{unit}</span>
      </header>
      {series.length > 1 && (
        <div className="chart-legend" aria-label={`${title}圖例`}>
          {series.map(({ key, label, color }) => <span key={key} style={{ color }}>{label}</span>)}
        </div>
      )}
      <svg
        viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
        role="group"
        aria-label={`${title}趨勢圖；缺值日期以斷線表示`}
        tabIndex={0}
        onKeyDown={(event) => {
          if (event.key === "ArrowRight") {
            event.preventDefault();
            moveSelection(1);
          } else if (event.key === "ArrowLeft") {
            event.preventDefault();
            moveSelection(-1);
          } else if (event.key === "Home") {
            event.preventDefault();
            setSelectedIndex(availableIndices[0]);
          } else if (event.key === "End") {
            event.preventDefault();
            setSelectedIndex(availableIndices.at(-1) ?? null);
          }
        }}
      >
        <title>{title}隨日期變化；缺少的日期不以零補值</title>
        <ChartAxes xTicks={xTicks} yTicks={yTicks} xLabel="日期" yLabel={`${title} (${unit})`} />
        {series.map(({ key, color }) => (
          <path
            key={key}
            className="chart-line"
            data-series={key}
            d={seriesPath(points, key, xDomain, yDomain)}
            stroke={color}
          />
        ))}
        {availableIndices.map((index) => {
          const point = points[index];
          const value = metricValue(point, series[0].key)
            ?? series.flatMap(({ key }) => {
              const candidate = metricValue(point, key);
              return candidate == null ? [] : [candidate];
            })[0];
          if (value == null) return null;
          return (
            <circle
              key={`${point.date}-${index}`}
              className="chart-point"
              cx={scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right])}
              cy={scaleLinear(value, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}
              r={selectedIndex === index ? 5 : 3}
              fill="var(--primary)"
              aria-hidden="true"
            />
          );
        })}
      </svg>
      {explain && <p className="chart-explain">{explain}</p>}
      {/* The gap note is worth keeping visible — it explains a break in the
          line. The keyboard hint is an affordance, so it goes to assistive
          technology rather than repeating under every chart on the page. */}
      <small className="chart-help">缺少的日期會中斷曲線，不會補成 0。</small>
      <small className="chart-help visually-hidden">
        聚焦圖表後可用左右方向鍵查看資料點。
      </small>
      {selected && (
        <ChartDetail
          title={`${title}詳細資料`}
          rows={[
            { label: "日期", value: selected.date },
            ...series.map(({ key, label }) => ({
              label,
              value: metricValue(selected, key) == null
                ? "資料不足"
                : `${formatNumber(metricValue(selected, key) as number)} ${unit}`,
            })),
          ]}
        />
      )}
      <details className="chart-data-table">
        <summary>查看數值表</summary>
        {/* Same reason as ChartPrimitives: a second tab stop beside a chart
            that is already the region's keyboard entry point, and it is
            inside a collapsed <details>. */}
        <div className="ui-table-scroll">
          <table className="ui-table">
            <caption>{title}趨勢數值</caption>
            <thead>
              <tr><th scope="col">日期</th>{series.map(({ key, label }) => <th scope="col" key={key}>{label}</th>)}</tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.date}>
                  <th scope="row">{point.date}</th>
                  {series.map(({ key }) => {
                    const value = metricValue(point, key);
                    return <td key={key}>{value == null ? "資料不足" : `${formatNumber(value)} ${unit}`}</td>;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
