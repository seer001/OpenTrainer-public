import { useState } from "react";

import type { WeeklyVolumeResponse } from "../../api/client";
import { sportGroupLabel } from "../../utils/labels";
import { ChartAxes, ChartDataTable, ChartDetail } from "./ChartPrimitives";
import {
  CHART_PLOT,
  CHART_VIEWBOX,
  formatNumber,
  handleChartNavigationKeyDown,
  makeTicks,
  scaleLinear,
} from "./chartUtils";

/** One colour per sport group, in the order the API stacks them. */
const GROUP_COLOR: Record<string, string> = {
  run: "var(--zone-3)",
  cycle: "var(--zone-1)",
  hike: "var(--zone-2)",
  other: "var(--unknown)",
};

type Point = WeeklyVolumeResponse["points"][number];

export type WeeklyVolumeChartProps = {
  data: WeeklyVolumeResponse;
  /** Which metric to plot; must be one of `data.metrics`. */
  metric: string;
  /** A single sport group, or null for every group stacked. */
  group: string | null;
};

function metricValue(point: Point, metric: string, group: string | null): number {
  if (group == null) return point.totals?.[metric] ?? 0;
  return point.by_group?.[group]?.[metric] ?? 0;
}

function activityCount(point: Point, group: string | null): number {
  return group == null ? point.count : (point.count_by_group?.[group] ?? 0);
}

/** "8/24" — enough to find the week without spending the axis on a full date. */
function shortDate(iso: string): string {
  const [, month, day] = iso.split("-");
  return `${Number(month)}/${Number(day)}`;
}

function rangeLabel(point: Point): string {
  return `${shortDate(point.start)} – ${shortDate(point.end)}`;
}

/** Change against the previous week, which is what a bar height cannot show.
 *
 *  Never for the week in progress. A week a few hours old against a complete one
 *  reads "−100%", which is arithmetically true and says nothing about training:
 *  the comparison is not like for like until the week is over.
 */
function changeLabel(
  current: number,
  previous: number | undefined,
  partial: boolean,
): string | null {
  if (partial) return null;
  if (previous == null || previous <= 0) return null;
  const delta = (current / previous - 1) * 100;
  if (!Number.isFinite(delta)) return null;
  const rounded = Math.round(delta);
  if (rounded === 0) return "與前一週持平";
  return `較前一週 ${rounded > 0 ? "+" : "−"}${Math.abs(rounded)}%`;
}

export function WeeklyVolumeChart({ data, metric, group }: WeeklyVolumeChartProps) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const points = data.points ?? [];
  const unit = data.metrics?.find((item) => item.name === metric)?.unit ?? "";
  const stacked = group == null ? (data.groups ?? []) : [group];
  if (!points.length) return <p className="chart-empty">沒有可繪製的週資料。</p>;

  const values = points.map((point) => metricValue(point, metric, group));
  const yDomain: [number, number] = [0, Math.max(...values, 0.01) * 1.15];
  const yRange: [number, number] = [CHART_PLOT.bottom, CHART_PLOT.top];
  const step = (CHART_PLOT.right - CHART_PLOT.left) / points.length;
  const barWidth = Math.max(step * 0.62, 4);
  const yTicks = makeTicks(yDomain, 5).map((tick) => ({
    position: scaleLinear(tick, yDomain, yRange),
    label: formatNumber(tick, tick >= 100 ? 0 : 1),
  }));
  // Every week gets a tick: twelve short dates fit, and a bar you cannot name
  // is a bar you cannot use.
  const xTicks = points.map((point, index) => ({
    position: CHART_PLOT.left + (index + 0.5) * step,
    label: shortDate(point.start),
  }));

  // Mouse and keyboard drive the same highlight; hover wins while it is live.
  const activeIndex = hoverIndex ?? selectedIndex;
  const active = activeIndex == null ? null : points[activeIndex];
  const trend = data.trends?.[metric];
  const trendPath = (() => {
    const slope = trend?.slope;
    if (slope == null || !Number.isFinite(slope)) return null;
    const complete = points.filter((point) => !point.partial);
    if (complete.length < 3) return null;
    const mean =
      complete.reduce((total, point) => total + metricValue(point, metric, group), 0) /
      complete.length;
    const middle = (complete.length - 1) / 2;
    const at = (index: number) => mean + (index - middle) * slope;
    const x = (index: number) => CHART_PLOT.left + (index + 0.5) * step;
    return `M${x(0)},${scaleLinear(Math.max(at(0), 0), yDomain, yRange)} L${x(complete.length - 1)},${scaleLinear(Math.max(at(complete.length - 1), 0), yDomain, yRange)}`;
  })();

  return (
    <div className="chart-frame weekly-volume-chart">
      <div className="chart-legend" aria-label="運動項目圖例">
        {stacked.map((item) => (
          <span key={item}>
            <i style={{ backgroundColor: GROUP_COLOR[item] ?? "var(--primary)" }} aria-hidden="true" />
            {sportGroupLabel(item)}
          </span>
        ))}
        {trendPath && (
          <span>
            <i className="chart-legend-trend" aria-hidden="true" />
            趨勢線
          </span>
        )}
      </div>
      <div className="weekly-volume-plot">
        <svg
          viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
          role="group"
          aria-label="每週總量長條圖；可用方向鍵查看每一週"
          tabIndex={0}
          onKeyDown={(event) =>
            handleChartNavigationKeyDown(event, selectedIndex, points.length, setSelectedIndex)}
          onPointerLeave={() => setHoverIndex(null)}
        >
          <title>每週總量；聚焦後可用方向鍵查看每一週的細節</title>
          <ChartAxes xTicks={xTicks} yTicks={yTicks} xLabel="週起始日" yLabel={`每週總量 (${unit})`} />
          {points.map((point, index) => {
            const left = CHART_PLOT.left + index * step + (step - barWidth) / 2;
            let cursor = CHART_PLOT.bottom;
            return (
              <g key={point.bucket} className={activeIndex === index ? "is-active" : undefined}>
                {stacked.map((item) => {
                  const value = point.by_group?.[item]?.[metric] ?? 0;
                  if (value <= 0) return null;
                  const height = CHART_PLOT.bottom - scaleLinear(value, yDomain, yRange);
                  cursor -= height;
                  return (
                    <rect
                      key={item}
                      // Not `.chart-bar`: that class sets `fill: var(--primary)`,
                      // and a CSS declaration beats an SVG presentation
                      // attribute. Every segment rendered the same blue, which
                      // is a stacked chart with nothing stacked.
                      className="weekly-volume-segment"
                      x={left}
                      y={cursor}
                      width={barWidth}
                      height={Math.max(height, 0.5)}
                      fill={GROUP_COLOR[item] ?? "var(--primary)"}
                      aria-hidden="true"
                    />
                  );
                })}
                {/* Full-height hit area. Hovering the bar itself is impossible
                    on a light week — those bars are a couple of pixels tall. */}
                <rect
                  className="weekly-volume-hit"
                  x={CHART_PLOT.left + index * step}
                  y={CHART_PLOT.top}
                  width={step}
                  height={CHART_PLOT.bottom - CHART_PLOT.top}
                  aria-hidden="true"
                  // Mouse only. A tap fires pointerenter but never
                  // pointerleave, so on a phone the overlay stuck over the
                  // chart it was describing. Touch selects instead, and the
                  // detail panel below the chart says the same thing without
                  // covering anything.
                  onPointerEnter={(event) => {
                    if (event.pointerType === "mouse") setHoverIndex(index);
                  }}
                  onClick={() => setSelectedIndex(index)}
                />
              </g>
            );
          })}
          {trendPath && <path className="chart-line weekly-volume-trend" d={trendPath} />}
        </svg>
        {active && (
          <div
            className="weekly-volume-tooltip"
            role="presentation"
            style={{
              left: `${((CHART_PLOT.left + ((activeIndex ?? 0) + 0.5) * step) / CHART_VIEWBOX.width) * 100}%`,
            }}
          >
            <strong>
              {rangeLabel(active)}
              {active.partial && <span className="weekly-volume-partial">進行中</span>}
            </strong>
            <span className="weekly-volume-total">
              {formatNumber(metricValue(active, metric, group))} {unit} · {activityCount(active, group)} 筆
            </span>
            {(() => {
              const previous = activeIndex != null && activeIndex > 0
                ? metricValue(points[activeIndex - 1], metric, group)
                : undefined;
              const label = changeLabel(
                metricValue(active, metric, group),
                previous,
                active.partial,
              );
              return label ? <span className="weekly-volume-change">{label}</span> : null;
            })()}
            <ul>
              {stacked.map((item) => {
                const value = active.by_group?.[item]?.[metric] ?? 0;
                if (value <= 0) return null;
                return (
                  <li key={item}>
                    <i style={{ backgroundColor: GROUP_COLOR[item] ?? "var(--primary)" }} aria-hidden="true" />
                    {sportGroupLabel(item)}
                    <span>{formatNumber(value)} {unit}</span>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </div>
      <small className="chart-help visually-hidden">
        聚焦圖表後可用方向鍵查看每一週的總量與各運動組成；完整資料亦可展開為表格。
      </small>
      {selectedIndex != null && points[selectedIndex] && (
        <ChartDetail
          title="該週詳細資料"
          rows={[
            { label: "週區間", value: rangeLabel(points[selectedIndex]) },
            {
              label: "總量",
              value: `${formatNumber(metricValue(points[selectedIndex], metric, group))} ${unit}`,
            },
            { label: "活動筆數", value: activityCount(points[selectedIndex], group) },
            ...stacked.map((item) => ({
              label: sportGroupLabel(item),
              value: `${formatNumber(points[selectedIndex].by_group?.[item]?.[metric] ?? 0)} ${unit}`,
            })),
          ]}
        />
      )}
      <ChartDataTable
        title={`每週總量數值（${unit}）`}
        columns={["週區間", `總量 (${unit})`, "活動筆數", ...stacked.map(sportGroupLabel)]}
        rows={points.map((point) => ({
          key: point.bucket,
          cells: [
            `${rangeLabel(point)}${point.partial ? "（進行中）" : ""}`,
            formatNumber(metricValue(point, metric, group)),
            activityCount(point, group),
            ...stacked.map((item) => formatNumber(point.by_group?.[item]?.[metric] ?? 0)),
          ],
        }))}
      />
    </div>
  );
}
