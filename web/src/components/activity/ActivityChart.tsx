import { useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";

import type {
  ActivityIntensityResponse,
  RouteResponse,
  StreamsResponse,
} from "../../api/client";
import { formatDuration } from "../../utils/format";
import { Button } from "../ui";
import {
  computeSegmentStats,
  type BrushRange,
  type SegmentStats,
} from "./segmentStats";
import {
  ChartAxes,
  ChartCursor,
  ChartDataTable,
  ChartDetail,
} from "../charts/ChartPrimitives";
import {
  CHART_PLOT,
  CHART_VIEWBOX,
  clientXToElapsed,
  formatElapsed,
  formatNumber,
  formatPace,
  formatTimestamp,
  handleChartNavigationKeyDown,
  makeTicks,
  nearestElapsedIndex,
  paddedDomain,
  scaleLinear,
} from "../charts/chartUtils";

type StreamPoint = StreamsResponse["series"][string][number];
type IntensityMetric = ActivityIntensityResponse["metrics"][number];

const STREAM_META: Record<
  string,
  { label: string; unit: string; axisUnit: string; color: string }
> = {
  hr: { label: "心率", unit: "bpm", axisUnit: "bpm", color: "var(--zone-5)" },
  pace_s_per_km: {
    label: "配速",
    unit: "s/km",
    axisUnit: "min/km",
    color: "var(--zone-1)",
  },
  power_w: { label: "功率", unit: "W", axisUnit: "W", color: "var(--zone-3)" },
  cadence_spm: {
    label: "步頻／踏頻",
    unit: "spm",
    axisUnit: "spm",
    color: "var(--zone-2)",
  },
  altitude_m: {
    label: "高度",
    unit: "m",
    axisUnit: "m",
    color: "var(--unknown)",
  },
  temperature_c: {
    label: "溫度",
    unit: "°C",
    axisUnit: "°C",
    color: "var(--caution)",
  },
};

const MOVEMENT_LABELS: Record<string, string> = {
  running: "跑步",
  walking: "走路",
  stopped: "停止",
  unknown: "未知",
};

function streamMeta(key: string) {
  return (
    STREAM_META[key] ?? {
      label: key,
      unit: "值",
      axisUnit: "值",
      color: "var(--primary)",
    }
  );
}

function streamValue(key: string, value: number, unitOverride?: string): string {
  const meta = streamMeta(key);
  return key === "pace_s_per_km"
    ? `${formatPace(value)} min/km（${formatNumber(value, 0)} s/km）`
    : `${formatNumber(value)} ${unitOverride ?? meta.unit}`;
}

function metricForSeries(
  name: string,
  intensity: ActivityIntensityResponse | undefined,
): IntensityMetric | undefined {
  if (!intensity) return undefined;
  if (name === "power_w") {
    const candidates = intensity.metrics.filter(
      (metric) => metric.key === "running_power" || metric.key === "cycling_power",
    );
    return candidates.find((metric) => metric.state !== "unsupported") ?? candidates[0];
  }
  const key =
    name === "hr"
      ? "hr"
      : name === "pace_s_per_km"
        ? "pace"
        : name === "cadence_spm"
          ? "cadence"
          : undefined;
  return intensity.metrics.find((metric) => metric.key === key);
}

function zoneForPoint(name: string, point: StreamPoint): string | null {
  if (name === "hr") return point.hr_zone ?? null;
  if (name === "pace_s_per_km") return point.pace_zone ?? null;
  if (name === "power_w") return point.power_zone ?? null;
  if (name === "cadence_spm") return point.cadence_band ?? null;
  return null;
}

function zoneLabel(metric: IntensityMetric | undefined, key: string | null): string {
  if (!key) return "未分類";
  return metric?.zones.find((zone) => zone.key === key)?.label ?? key.toUpperCase();
}

function zoneColor(key: string | null | undefined): string {
  if (!key) return "var(--unknown)";
  const match = /^z([1-6])$/.exec(key);
  if (match) return `var(--zone-${match[1]})`;
  if (key === "walk") return "var(--zone-1)";
  if (key === "low_run") return "var(--zone-2)";
  if (key === "middle_run") return "var(--zone-3)";
  if (key === "high_run") return "var(--zone-5)";
  return "var(--unknown)";
}

function movementLabel(value: string | null | undefined): string {
  return value ? (MOVEMENT_LABELS[value] ?? value) : "未知";
}

function tooltipPosition(x: number): "left" | "middle" | "right" {
  const ratio = (x - CHART_PLOT.left) / (CHART_PLOT.right - CHART_PLOT.left);
  if (ratio < 0.2) return "left";
  if (ratio > 0.8) return "right";
  return "middle";
}

export type { BrushRange, SegmentStats };

function StreamPanel({
  name,
  points,
  metric,
  elapsedMax,
  cursorElapsedS,
  announcedElapsedS,
  brushRange,
  onBrushRangeChange,
  onHover,
  onSelect,
  onClearHover,
  onClearSelection,
}: {
  name: string;
  points: StreamPoint[];
  metric?: IntensityMetric;
  elapsedMax: number;
  cursorElapsedS: number | null;
  announcedElapsedS: number | null;
  brushRange?: BrushRange | null;
  onBrushRangeChange?: (range: BrushRange | null) => void;
  onHover: (elapsedS: number) => void;
  onSelect: (elapsedS: number) => void;
  onClearHover: () => void;
  onClearSelection: () => void;
}) {
  const meta = streamMeta(name);
  const dragStartRef = useRef<number | null>(null);
  const metricUnit = name === "cadence_spm" && metric?.unit === "rpm" ? "rpm" : meta.unit;
  const values = points.map((point) => point.value);
  const yDomain = paddedDomain(values, name === "pace_s_per_km" ? 5 : 1);
  const yRange: [number, number] =
    name === "pace_s_per_km"
      ? [CHART_PLOT.top, CHART_PLOT.bottom]
      : [CHART_PLOT.bottom, CHART_PLOT.top];
  const yTicks = makeTicks(yDomain, 5).map((value) => ({
    position: scaleLinear(value, yDomain, yRange),
    label: name === "pace_s_per_km" ? formatPace(value) : formatNumber(value),
  }));
  const xTicks = makeTicks([0, elapsedMax], 5).map((value) => ({
    position: scaleLinear(value, [0, elapsedMax], [CHART_PLOT.left, CHART_PLOT.right]),
    label: formatElapsed(value),
  }));
  const path = points
    .map((point, index) => {
      const x = scaleLinear(
        point.elapsed_s,
        [0, elapsedMax],
        [CHART_PLOT.left, CHART_PLOT.right],
      );
      const y = scaleLinear(point.value, yDomain, yRange);
      return `${index === 0 || point.segment_break_before ? "M" : "L"}${x},${y}`;
    })
    .join(" ");
  const selectedIndex =
    cursorElapsedS == null ? null : nearestElapsedIndex(points, cursorElapsedS);
  const selected = selectedIndex == null ? null : points[selectedIndex];
  const announcedIndex =
    announcedElapsedS == null ? null : nearestElapsedIndex(points, announcedElapsedS);
  const announced = announcedIndex == null ? null : points[announcedIndex];
  const cursorX =
    cursorElapsedS == null
      ? null
      : scaleLinear(
          Math.max(0, Math.min(elapsedMax, cursorElapsedS)),
          [0, elapsedMax],
          [CHART_PLOT.left, CHART_PLOT.right],
        );
  const selectedY = selected ? scaleLinear(selected.value, yDomain, yRange) : null;
  const selectedZone = selected ? zoneForPoint(name, selected) : null;

  const elapsedFromPointer = (event: ReactPointerEvent<SVGSVGElement>) =>
    clientXToElapsed(event.clientX, event.currentTarget.getBoundingClientRect(), elapsedMax);

  return (
    <section className="chart-panel" aria-label={`${meta.label}圖表`}>
      <header className="chart-panel-header">
        <h3>{meta.label}</h3>
        <span>
          Y 軸：{metricUnit}
          {metric?.state === "available" && metric.basis
            ? ` · ${metric.basis.method} ${metric.basis.source_date}`
            : metric?.state === "stale_basis"
              ? " · 基準已過期"
              : ""}
        </span>
      </header>
      <div className="chart-frame chart-interactive-frame">
        <svg
          viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
          role="group"
          aria-label={`${meta.label}串流圖表；可用方向鍵、Page Up、Page Down、Home、End 查看資料點`}
          tabIndex={0}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              onBrushRangeChange?.(null);
            }
            handleChartNavigationKeyDown(
              event,
              announcedIndex,
              points.length,
              (index) => onSelect(points[index].elapsed_s),
              onClearSelection,
            );
          }}
          onPointerMove={(event) => {
            const elapsed = elapsedFromPointer(event);
            if (dragStartRef.current != null) {
              if (Math.abs(elapsed - dragStartRef.current) > 2) {
                onBrushRangeChange?.({
                  startElapsedS: Math.min(dragStartRef.current, elapsed),
                  endElapsedS: Math.max(dragStartRef.current, elapsed),
                });
              }
            } else {
              if (!event.pointerType || event.pointerType === "mouse") onHover(elapsed);
              else if (
                typeof event.currentTarget.hasPointerCapture === "function" &&
                event.currentTarget.hasPointerCapture(event.pointerId)
              ) {
                onSelect(elapsed);
              }
            }
          }}
          onPointerLeave={onClearHover}
          onPointerDown={(event) => {
            if (typeof event.currentTarget.setPointerCapture === "function") {
              event.currentTarget.setPointerCapture(event.pointerId);
            }
            const elapsed = elapsedFromPointer(event);
            dragStartRef.current = elapsed;
            onSelect(elapsed);
          }}
          onPointerUp={(event) => {
            if (
              typeof event.currentTarget.hasPointerCapture === "function" &&
              event.currentTarget.hasPointerCapture(event.pointerId) &&
              typeof event.currentTarget.releasePointerCapture === "function"
            ) {
              event.currentTarget.releasePointerCapture(event.pointerId);
            }
            dragStartRef.current = null;
          }}
        >
          <title>{meta.label}隨時間變化；聚焦後可用鍵盤查看詳細值</title>
          <defs>
            <pattern
              id={`zone-pattern-${name}`}
              width="8"
              height="8"
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <line className="chart-zone-pattern-line" x1="0" x2="0" y1="0" y2="8" />
            </pattern>
          </defs>
          {metric?.state === "available" &&
            metric.zones.map((zone) => {
              const low = Math.max(zone.lower_bound ?? yDomain[0], yDomain[0]);
              const high = Math.min(zone.upper_bound ?? yDomain[1], yDomain[1]);
              if (high <= low) return null;
              const firstY = scaleLinear(low, yDomain, yRange);
              const secondY = scaleLinear(high, yDomain, yRange);
              const y = Math.min(firstY, secondY);
              const height = Math.abs(firstY - secondY);
              return (
                <g key={zone.key} className="chart-zone-band" aria-hidden="true">
                  <rect
                    x={CHART_PLOT.left}
                    y={y}
                    width={CHART_PLOT.right - CHART_PLOT.left}
                    height={height}
                    fill={zoneColor(zone.key)}
                  />
                  <rect
                    className="chart-zone-pattern"
                    x={CHART_PLOT.left}
                    y={y}
                    width={CHART_PLOT.right - CHART_PLOT.left}
                    height={height}
                    fill={`url(#zone-pattern-${name})`}
                  />
                  {height >= 14 && (
                    <text
                      className="chart-zone-label"
                      x={CHART_PLOT.left + 4}
                      y={y + Math.min(height / 2 + 4, height - 2)}
                    >
                      {zone.label}
                    </text>
                  )}
                </g>
              );
            })}
          {brushRange && (
            <g className="chart-brush" aria-hidden="true">
              <rect
                className="chart-brush-selection"
                x={scaleLinear(
                  Math.min(brushRange.startElapsedS, brushRange.endElapsedS),
                  [0, elapsedMax],
                  [CHART_PLOT.left, CHART_PLOT.right],
                )}
                y={CHART_PLOT.top}
                width={Math.max(
                  2,
                  Math.abs(
                    scaleLinear(brushRange.endElapsedS, [0, elapsedMax], [CHART_PLOT.left, CHART_PLOT.right]) -
                      scaleLinear(brushRange.startElapsedS, [0, elapsedMax], [CHART_PLOT.left, CHART_PLOT.right]),
                  ),
                )}
                height={CHART_PLOT.bottom - CHART_PLOT.top}
              />
              <line
                className="chart-brush-edge"
                x1={scaleLinear(brushRange.startElapsedS, [0, elapsedMax], [CHART_PLOT.left, CHART_PLOT.right])}
                x2={scaleLinear(brushRange.startElapsedS, [0, elapsedMax], [CHART_PLOT.left, CHART_PLOT.right])}
                y1={CHART_PLOT.top}
                y2={CHART_PLOT.bottom}
              />
              <line
                className="chart-brush-edge"
                x1={scaleLinear(brushRange.endElapsedS, [0, elapsedMax], [CHART_PLOT.left, CHART_PLOT.right])}
                x2={scaleLinear(brushRange.endElapsedS, [0, elapsedMax], [CHART_PLOT.left, CHART_PLOT.right])}
                y1={CHART_PLOT.top}
                y2={CHART_PLOT.bottom}
              />
            </g>
          )}
          <ChartAxes
            xTicks={xTicks}
            yTicks={yTicks}
            xLabel="經過時間"
            yLabel={`${meta.label} (${metricUnit})`}
          />
          {points.slice(0, -1).map((point, index) => {
            const following = points[index + 1];
            if (following.segment_break_before) return null;
            const x = scaleLinear(
              point.elapsed_s,
              [0, elapsedMax],
              [CHART_PLOT.left, CHART_PLOT.right],
            );
            const width = Math.max(
              1,
              scaleLinear(
                following.elapsed_s,
                [0, elapsedMax],
                [CHART_PLOT.left, CHART_PLOT.right],
              ) - x,
            );
            return (
              <rect
                key={`state-${point.timestamp}-${index}`}
                className={`chart-state-strip chart-state-${point.movement_state ?? "unknown"}`}
                x={x}
                y={CHART_PLOT.bottom - 8}
                width={width}
                height={8}
                aria-hidden="true"
              />
            );
          })}
          <path className="chart-line" d={path} stroke={meta.color} />
          <rect
            className="chart-hit-area"
            x={CHART_PLOT.left}
            y={CHART_PLOT.top}
            width={CHART_PLOT.right - CHART_PLOT.left}
            height={CHART_PLOT.bottom - CHART_PLOT.top}
            aria-hidden="true"
          />
          {cursorX != null && selectedY != null && (
            <ChartCursor x={cursorX} y={selectedY} tone={zoneColor(selectedZone) || meta.color} />
          )}
        </svg>
        {selected && cursorX != null && (
          <div
            className={`chart-tooltip chart-tooltip-${tooltipPosition(cursorX)}`}
            style={{
              left: `${((cursorX - CHART_PLOT.left) / (CHART_PLOT.right - CHART_PLOT.left)) * 100}%`,
            }}
            aria-hidden="true"
          >
            <strong>{meta.label}</strong>
            <span>{formatElapsed(selected.elapsed_s)}</span>
            <b>{streamValue(name, selected.value, metricUnit)}</b>
            <span>{zoneLabel(metric, selectedZone)} · {movementLabel(selected.movement_state)}</span>
          </div>
        )}
        <small className="chart-help">
          移動滑鼠可預覽；拖曳可框選區段分析；點擊或觸控可固定單點。鍵盤支援方向鍵、Page Up／Down、Home／End，Escape 清除。
        </small>
        {announced && (
          <ChartDetail
            title={`${meta.label} 詳細資料`}
            rows={[
              { label: "時間戳", value: formatTimestamp(announced.timestamp) },
              { label: "經過時間", value: formatElapsed(announced.elapsed_s) },
              { label: "數值", value: streamValue(name, announced.value, metricUnit) },
              {
                label: "區間",
                value: zoneLabel(metric, zoneForPoint(name, announced)),
              },
              { label: "狀態", value: movementLabel(announced.movement_state) },
              {
                label: "基準",
                value: metric?.basis
                  ? `${metric.basis.method} · ${metric.basis.source_date}`
                  : "無可靠基準",
              },
            ]}
          />
        )}
        <ChartDataTable
          title={`${meta.label}串流數值`}
          columns={["時間戳", "經過時間", "數值", "區間", "狀態"]}
          rows={points.map((point, index) => ({
            key: `${point.timestamp}-${index}`,
            cells: [
              formatTimestamp(point.timestamp),
              formatElapsed(point.elapsed_s),
              streamValue(name, point.value, metricUnit),
              zoneLabel(metric, zoneForPoint(name, point)),
              movementLabel(point.movement_state),
            ],
          }))}
        />
      </div>
    </section>
  );
}

export type ActivityChartProps = {
  streams: StreamsResponse;
  activeSeries: string[];
  intensity?: ActivityIntensityResponse;
  activeElapsedS?: number | null;
  onActiveElapsedChange?: (elapsedS: number | null) => void;
  brushRange?: BrushRange | null;
  onBrushRangeChange?: (range: BrushRange | null) => void;
};

export function ActivityChart({
  streams,
  activeSeries,
  intensity,
  activeElapsedS,
  onActiveElapsedChange,
  brushRange: externalBrushRange,
  onBrushRangeChange: externalOnBrushRangeChange,
}: ActivityChartProps) {
  const [localElapsedS, setLocalElapsedS] = useState<number | null>(null);
  const [hoverElapsedS, setHoverElapsedS] = useState<number | null>(null);
  const [localBrushRange, setLocalBrushRange] = useState<BrushRange | null>(null);

  const selectedElapsedS = activeElapsedS === undefined ? localElapsedS : activeElapsedS;
  const setSelectedElapsedS = onActiveElapsedChange ?? setLocalElapsedS;

  const brushRange = externalBrushRange !== undefined ? externalBrushRange : localBrushRange;
  const setBrushRange = externalOnBrushRangeChange ?? setLocalBrushRange;

  const series = activeSeries.filter((key) => streams.series[key]?.length);

  const segmentStats = useMemo(() => {
    if (!brushRange) return null;
    return computeSegmentStats(streams, brushRange.startElapsedS, brushRange.endElapsedS);
  }, [streams, brushRange]);

  if (!series.length) return <p className="chart-empty">沒有可用的活動串流。</p>;
  const elapsedMax = Math.max(
    1,
    ...series.flatMap((key) => streams.series[key].map((point) => point.elapsed_s)),
  );

  const activeOrHoverElapsed = hoverElapsedS ?? selectedElapsedS ?? null;

  return (
    <div className="chart-stack">
      <div className="chart-telemetry-hud" role="region" aria-label="即時多軌遙測數據 HUD">
        <span className="chart-telemetry-item">
          <span className="chart-telemetry-label">⏱ 經過時間</span>
          <span className="chart-telemetry-value">
            {activeOrHoverElapsed != null ? formatElapsed(activeOrHoverElapsed) : "游標懸停顯示"}
          </span>
        </span>
        {series.map((key) => {
          const pts = streams.series[key];
          const idx = activeOrHoverElapsed != null && pts?.length
            ? nearestElapsedIndex(pts, activeOrHoverElapsed)
            : null;
          const pt = idx != null ? pts[idx] : null;
          const meta = streamMeta(key);
          const zKey = pt ? zoneForPoint(key, pt) : null;
          return (
            <span className="chart-telemetry-item" key={`hud-${key}`}>
              <span className="chart-telemetry-label">{meta.label}</span>
              <span className="chart-telemetry-value" style={{ color: meta.color }}>
                {pt != null
                  ? key === "pace_s_per_km"
                    ? `${formatPace(pt.value)} min/km`
                    : `${formatNumber(pt.value)} ${meta.unit}`
                  : "—"}
              </span>
              {zKey && (
                <small style={{ color: zoneColor(zKey), fontWeight: 700 }}>
                  ({zKey.toUpperCase()})
                </small>
              )}
            </span>
          );
        })}
      </div>
      {brushRange && segmentStats && (
        <section className="segment-analysis-card" role="region" aria-label="選定區段分析">
          <header className="segment-analysis-header">
            <h4>
              <span className="segment-indicator" aria-hidden="true" />
              區段分析：{formatElapsed(Math.min(brushRange.startElapsedS, brushRange.endElapsedS))} – {formatElapsed(Math.max(brushRange.startElapsedS, brushRange.endElapsedS))}
              <small>（時長 {formatDuration(segmentStats.durationS)}）</small>
            </h4>
            <Button
              variant="ghost"
              onClick={() => setBrushRange(null)}
              aria-label="清除區段選取"
            >
              清除區段
            </Button>
          </header>
          <div className="segment-analysis-metrics">
            {segmentStats.avgPace != null && (
              <div className="segment-metric-item">
                <span>區段平均配速</span>
                <strong>{formatPace(segmentStats.avgPace)} <small>min/km</small></strong>
              </div>
            )}
            {segmentStats.avgHr != null && (
              <div className="segment-metric-item">
                <span>區段平均心率</span>
                <strong>{segmentStats.avgHr} <small>bpm</small></strong>
              </div>
            )}
            {segmentStats.maxHr != null && (
              <div className="segment-metric-item">
                <span>區段最高心率</span>
                <strong>{segmentStats.maxHr} <small>bpm</small></strong>
              </div>
            )}
            {segmentStats.avgPower != null && (
              <div className="segment-metric-item">
                <span>區段平均功率</span>
                <strong>{segmentStats.avgPower} <small>W</small></strong>
              </div>
            )}
            {segmentStats.avgCadence != null && (
              <div className="segment-metric-item">
                <span>區段平均步頻</span>
                <strong>{segmentStats.avgCadence} <small>spm</small></strong>
              </div>
            )}
            {segmentStats.elevationGainM != null && (
              <div className="segment-metric-item">
                <span>區段爬升</span>
                <strong>{segmentStats.elevationGainM} <small>m</small></strong>
              </div>
            )}
          </div>
        </section>
      )}
      {series.map((key) => (
        <StreamPanel
          key={key}
          name={key}
          points={streams.series[key]}
          metric={metricForSeries(key, intensity)}
          elapsedMax={elapsedMax}
          cursorElapsedS={hoverElapsedS ?? selectedElapsedS ?? null}
          announcedElapsedS={selectedElapsedS ?? null}
          brushRange={brushRange}
          onBrushRangeChange={setBrushRange}
          onHover={setHoverElapsedS}
          onSelect={(elapsed) => {
            setHoverElapsedS(null);
            setSelectedElapsedS(elapsed);
          }}
          onClearHover={() => setHoverElapsedS(null)}
          onClearSelection={() => {
            setHoverElapsedS(null);
            setSelectedElapsedS(null);
            setBrushRange(null);
          }}
        />
      ))}
    </div>
  );
}

export function RouteChart({ points }: { points: RouteResponse["points"] }) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  if (!points.length) return <p className="chart-empty">這筆活動沒有 GPS 路線。</p>;
  const latitudes = points.map((point) => point.lat);
  const longitudes = points.map((point) => point.lon);
  const xDomain = paddedDomain(longitudes, 0.00001);
  const yDomain = paddedDomain(latitudes, 0.00001);
  const xTicks = makeTicks(xDomain, 5).map((value) => ({
    position: scaleLinear(value, xDomain, [CHART_PLOT.left, CHART_PLOT.right]),
    label: value.toFixed(5),
  }));
  const yTicks = makeTicks(yDomain, 5).map((value) => ({
    position: scaleLinear(value, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]),
    label: value.toFixed(5),
  }));
  const selected = selectedIndex == null ? null : points[selectedIndex];

  return (
    <div className="chart-frame route-frame">
      <svg
        viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
        role="group"
        aria-label="本機 GPS 路線圖表；可用方向鍵查看路線點"
        tabIndex={0}
        onKeyDown={(event) =>
          handleChartNavigationKeyDown(
            event,
            selectedIndex,
            points.length,
            setSelectedIndex,
            () => setSelectedIndex(null),
          )
        }
      >
        <title>本機 GPS 路線；路段依後端配速區間著色</title>
        <ChartAxes
          xTicks={xTicks}
          yTicks={yTicks}
          xLabel="經度 (°)"
          yLabel="緯度 (°)"
        />
        {points.slice(1).map((point, index) => {
          const previous = points[index];
          if (point.segment_break_before) return null;
          return (
            <line
              key={`route-segment-${index}`}
              className="chart-route-segment"
              x1={scaleLinear(previous.lon, xDomain, [CHART_PLOT.left, CHART_PLOT.right])}
              y1={scaleLinear(previous.lat, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}
              x2={scaleLinear(point.lon, xDomain, [CHART_PLOT.left, CHART_PLOT.right])}
              y2={scaleLinear(point.lat, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}
              stroke={zoneColor(point.pace_zone ?? previous.pace_zone)}
              data-zone={point.pace_zone ?? previous.pace_zone ?? "missing"}
            />
          );
        })}
        {selected && (
          <circle
            className="chart-cursor-point"
            cx={scaleLinear(selected.lon, xDomain, [CHART_PLOT.left, CHART_PLOT.right])}
            cy={scaleLinear(selected.lat, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}
            r={5}
            fill={zoneColor(selected.pace_zone)}
            aria-hidden="true"
          />
        )}
      </svg>
      <small className="chart-help">
        X 軸為經度、Y 軸為緯度；路段使用後端提供的配速區間，缺口不連線。聚焦後可用方向鍵查看路線點。
      </small>
      {selected && (
        <ChartDetail
          title="GPS 點詳細資料"
          rows={[
            { label: "時間戳", value: formatTimestamp(selected.timestamp) },
            { label: "經過時間", value: formatElapsed(selected.elapsed_s) },
            { label: "緯度", value: `${selected.lat.toFixed(6)}°` },
            { label: "經度", value: `${selected.lon.toFixed(6)}°` },
            { label: "配速區間", value: selected.pace_zone?.toUpperCase() ?? "未分類" },
            { label: "狀態", value: movementLabel(selected.movement_state) },
          ]}
        />
      )}
      <ChartDataTable
        title="GPS 路線點數值"
        columns={["點位", "時間戳", "經過時間", "緯度", "經度", "配速", "區間", "狀態"]}
        rows={points.map((point, index) => ({
          key: `${point.timestamp}-${index}`,
          cells: [
            index + 1,
            formatTimestamp(point.timestamp),
            formatElapsed(point.elapsed_s),
            `${point.lat.toFixed(6)}°`,
            `${point.lon.toFixed(6)}°`,
            point.pace_s_per_km == null
              ? "資料不足"
              : `${formatPace(point.pace_s_per_km)} min/km`,
            point.pace_zone?.toUpperCase() ?? "未分類",
            movementLabel(point.movement_state),
          ],
        }))}
      />
    </div>
  );
}
