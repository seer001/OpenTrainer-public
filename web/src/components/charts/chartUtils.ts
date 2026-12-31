import type { KeyboardEvent as ReactKeyboardEvent } from "react";

import { formatPace as formatPaceShared } from "../../utils/format";

export { formatDistance } from "../../utils/format";

export const CHART_VIEWBOX = { width: 640, height: 320 };
export const CHART_PLOT = { left: 78, right: 622, top: 24, bottom: 258 };

export type ChartTick = { position: number; label: string };

export function paddedDomain(values: number[], minimumPadding = 1, includeZero = false): [number, number] {
  if (!values.length) return [0, 1];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const padding = span === 0 ? minimumPadding : Math.max(span * 0.08, minimumPadding * 0.01);
  let low = min - padding;
  let high = max + padding;
  if (includeZero) {
    low = Math.min(low, 0);
    high = Math.max(high, 0);
  }
  return [low, high];
}

export function scaleLinear(value: number, domain: [number, number], range: [number, number]): number {
  const span = Math.max(domain[1] - domain[0], Number.EPSILON);
  return range[0] + ((value - domain[0]) / span) * (range[1] - range[0]);
}

export function nearestElapsedIndex(
  points: Array<{ elapsed_s: number }>,
  elapsedS: number,
): number | null {
  if (!points.length || !Number.isFinite(elapsedS)) return null;
  if (elapsedS <= points[0].elapsed_s) return 0;
  const last = points.length - 1;
  if (elapsedS >= points[last].elapsed_s) return last;
  let low = 0;
  let high = last;
  while (low + 1 < high) {
    const middle = Math.floor((low + high) / 2);
    if (points[middle].elapsed_s <= elapsedS) low = middle;
    else high = middle;
  }
  return elapsedS - points[low].elapsed_s <= points[high].elapsed_s - elapsedS
    ? low
    : high;
}

export function clientXToElapsed(
  clientX: number,
  bounds: { left: number; width: number },
  elapsedMax: number,
): number {
  if (!Number.isFinite(clientX) || bounds.width <= 0 || elapsedMax <= 0) return 0;
  const viewBoxX = ((clientX - bounds.left) / bounds.width) * CHART_VIEWBOX.width;
  const clampedX = Math.max(CHART_PLOT.left, Math.min(CHART_PLOT.right, viewBoxX));
  return scaleLinear(
    clampedX,
    [CHART_PLOT.left, CHART_PLOT.right],
    [0, elapsedMax],
  );
}

export function makeTicks(domain: [number, number], count = 5): number[] {
  if (count <= 1 || domain[0] === domain[1]) return [domain[0]];
  return Array.from({ length: count }, (_, index) => domain[0] + ((domain[1] - domain[0]) * index) / (count - 1));
}

export function indexedTicks(labels: string[], maxTicks = 5): ChartTick[] {
  if (!labels.length) return [];
  if (labels.length <= maxTicks) return labels.map((label, index) => ({ position: index, label }));
  const indices = [...new Set([0, Math.round((labels.length - 1) / 2), labels.length - 1])];
  return indices.map((index) => ({ position: index, label: labels[index] }));
}

export function formatNumber(value: number, maximumFractionDigits?: number): string {
  const digits = maximumFractionDigits ?? (Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2);
  return value.toLocaleString("en-US", { maximumFractionDigits: digits });
}

export function formatPace(seconds: number): string {
  return formatPaceShared(seconds);
}

export function formatElapsed(seconds: number): string {
  const rounded = Math.max(0, Math.round(seconds));
  if (rounded >= 3600) {
    const hours = Math.floor(rounded / 3600);
    const minutes = Math.floor(rounded / 60) % 60;
    return minutes ? `${hours} 小時 ${minutes} 分鐘` : `${hours} 小時`;
  }
  if (rounded >= 60) {
    const minutes = Math.floor(rounded / 60);
    const remainder = rounded % 60;
    return remainder ? `${minutes} 分 ${remainder} 秒` : `${minutes} 分鐘`;
  }
  return `${rounded} 秒`;
}

export function formatDateTick(value: string): string {
  return value.length >= 10 ? value.slice(5, 10) : value;
}

export function formatTimestamp(value: string): string {
  return value.replace("T", " ").replace(/\.\d+Z$/, "").replace(/Z$/, "");
}

export function handleChartNavigationKeyDown(
  event: ReactKeyboardEvent<SVGElement>,
  selectedIndex: number | null,
  itemCount: number,
  onSelect: (index: number) => void,
  onClear?: () => void,
): void {
  if (itemCount <= 0) return;
  let next: number | null = null;
  if (event.key === "ArrowRight" || event.key === "ArrowDown") {
    next = selectedIndex == null ? 0 : Math.min(selectedIndex + 1, itemCount - 1);
  } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
    next = selectedIndex == null ? itemCount - 1 : Math.max(selectedIndex - 1, 0);
  } else if (event.key === "Home") {
    next = 0;
  } else if (event.key === "End") {
    next = itemCount - 1;
  } else if (event.key === "PageDown") {
    const step = Math.max(1, Math.ceil(itemCount / 10));
    next = selectedIndex == null ? 0 : Math.min(selectedIndex + step, itemCount - 1);
  } else if (event.key === "PageUp") {
    const step = Math.max(1, Math.ceil(itemCount / 10));
    next = selectedIndex == null ? itemCount - 1 : Math.max(selectedIndex - step, 0);
  } else if ((event.key === "Enter" || event.key === " ") && selectedIndex == null) {
    next = 0;
  } else if (event.key === "Escape") {
    if (onClear) {
      event.preventDefault();
      onClear();
    }
    return;
  }
  if (next == null) return;
  event.preventDefault();
  onSelect(next);
}
