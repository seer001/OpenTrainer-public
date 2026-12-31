import { useState } from "react";

import { ChartAxes, ChartDataTable, ChartDetail } from "./ChartPrimitives";
import {
  CHART_PLOT,
  CHART_VIEWBOX,
  formatNumber,
  handleChartNavigationKeyDown,
  indexedTicks,
  makeTicks,
  paddedDomain,
  scaleLinear,
} from "./chartUtils";

export type AccessibleChartDatum = {
  key: string;
  label: string;
  values: Record<string, number | null | undefined>;
};

export type AccessibleChartSeries = {
  key: string;
  label: string;
  color: string;
  formatValue?: (value: number) => string;
};

function defaultValue(value: number, unit: string): string {
  return `${formatNumber(value)}${unit ? ` ${unit}` : ""}`;
}

export function AccessibleSeriesChart({
  title,
  unit,
  xLabel,
  points,
  series,
  reverse = false,
  nonNegative = false,
  explain,
}: {
  title: string;
  unit: string;
  xLabel: string;
  points: AccessibleChartDatum[];
  series: AccessibleChartSeries[];
  reverse?: boolean;
  nonNegative?: boolean;
  /** What the chart shows and how to read it — a sentence, not axis labels. */
  explain?: string;
}) {
  const plottable = points.filter((point) =>
    series.some((item) => {
      const value = point.values[item.key];
      return value != null && Number.isFinite(value);
    }),
  );
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  if (!plottable.length) return <p className="chart-empty">沒有可繪製的歷史資料。</p>;

  const values = plottable.flatMap((point) =>
    series.flatMap((item) => {
      const value = point.values[item.key];
      return value != null && Number.isFinite(value) ? [value] : [];
    }),
  );
  const padded = paddedDomain(values, 0.01, nonNegative);
  const yDomain: [number, number] = nonNegative
    ? [Math.max(0, padded[0]), Math.max(0.01, padded[1])]
    : padded;
  const xDomain: [number, number] = [0, Math.max(plottable.length - 1, 1)];
  const yRange: [number, number] = reverse
    ? [CHART_PLOT.top, CHART_PLOT.bottom]
    : [CHART_PLOT.bottom, CHART_PLOT.top];
  const xTicks = indexedTicks(plottable.map((point) => point.label)).map((tick) => ({
    ...tick,
    position: scaleLinear(tick.position, xDomain, [CHART_PLOT.left, CHART_PLOT.right]),
  }));
  const yTicks = makeTicks(yDomain, 5).map((tick) => ({
    position: scaleLinear(tick, yDomain, yRange),
    label: formatNumber(tick),
  }));
  const selected = selectedIndex == null ? null : plottable[selectedIndex];
  const formatSeriesValue = (item: AccessibleChartSeries, value: number) =>
    item.formatValue?.(value) ?? defaultValue(value, unit);

  return (
    <div className="chart-frame analytics-series-chart">
      <header className="chart-panel-header">
        <h3>{title}</h3>
        <span>Y 軸：{unit}</span>
      </header>
      <div className="chart-legend" aria-label={`${title}圖例`}>
        {series.map((item) => (
          <span key={item.key}>
            <i style={{ backgroundColor: item.color }} aria-hidden="true" />
            {item.label}
          </span>
        ))}
      </div>
      <svg
        viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
        role="group"
        aria-label={`${title}圖表；可用方向鍵查看資料點`}
        tabIndex={0}
        onKeyDown={(event) =>
          handleChartNavigationKeyDown(
            event,
            selectedIndex,
            plottable.length,
            setSelectedIndex,
          )}
      >
        <title>{title}；聚焦後可用方向鍵查看詳細值</title>
        <ChartAxes xTicks={xTicks} yTicks={yTicks} xLabel={xLabel} yLabel={`${title} (${unit})`} />
        {series.map((item) => {
          let drawing = false;
          const path = plottable
            .map((point, index) => {
              const value = point.values[item.key];
              if (value == null || !Number.isFinite(value)) {
                drawing = false;
                return "";
              }
              const command = drawing ? "L" : "M";
              drawing = true;
              return `${command}${scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right])},${scaleLinear(value, yDomain, yRange)}`;
            })
            .filter(Boolean)
            .join(" ");
          return (
            <path
              key={item.key}
              className="chart-line"
              data-series={item.key}
              d={path}
              stroke={item.color}
            />
          );
        })}
        {plottable.flatMap((point, index) =>
          series.flatMap((item) => {
            const value = point.values[item.key];
            if (value == null || !Number.isFinite(value)) return [];
            return [
              <circle
                key={`${point.key}-${item.key}`}
                className="chart-point"
                cx={scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right])}
                cy={scaleLinear(value, yDomain, yRange)}
                r={selectedIndex === index ? 5 : 3.5}
                fill={item.color}
                aria-hidden="true"
                onClick={() => setSelectedIndex(index)}
              />,
            ];
          }),
        )}
      </svg>
      {explain && <p className="chart-explain">{explain}</p>}
      {/* Keyboard help is an affordance, not reading material. It was printed
          under every chart — more than twenty times on the performance page —
          which crowded out the space where an actual explanation belongs.
          Screen readers still get it; sighted keyboard users get it on focus. */}
      <small className="chart-help visually-hidden">
        聚焦圖表後可用方向鍵查看每個{xLabel}的詳細數值；完整資料亦可展開為表格。
      </small>
      {selected && (
        <ChartDetail
          title={`${title}詳細資料`}
          rows={[
            { label: xLabel, value: selected.label },
            ...series.map((item) => {
              const value = selected.values[item.key];
              return {
                label: item.label,
                value:
                  value == null || !Number.isFinite(value)
                    ? "資料不足"
                    : formatSeriesValue(item, value),
              };
            }),
          ]}
        />
      )}
      <ChartDataTable
        title={`${title}數值`}
        columns={[xLabel, ...series.map((item) => item.label)]}
        rows={plottable.map((point) => ({
          key: point.key,
          cells: [
            point.label,
            ...series.map((item) => {
              const value = point.values[item.key];
              return value == null || !Number.isFinite(value)
                ? "資料不足"
                : formatSeriesValue(item, value);
            }),
          ],
        }))}
      />
    </div>
  );
}
