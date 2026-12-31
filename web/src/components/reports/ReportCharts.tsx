import { useState } from "react";

import type { GroupComparisonResponse, HistogramResponse, TrendResponse } from "../../api/client";
import { bucketLabel, reportMetricLabel, sportGroupLabel } from "../../utils/labels";
import { ChartAxes, ChartDataTable, ChartDetail } from "../charts/ChartPrimitives";
import {
  CHART_PLOT,
  CHART_VIEWBOX,
  formatNumber,
  handleChartNavigationKeyDown,
  indexedTicks,
  makeTicks,
  paddedDomain,
  scaleLinear,
} from "../charts/chartUtils";

function reportValue(value: number, unit: string): string {
  return `${formatNumber(value)} ${unit}`;
}

export function TrendChart({ data }: { data: TrendResponse }) {
  const points = data.points.filter((point) => point.value != null && Number.isFinite(point.value));
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  if (!points.length) return <p className="chart-empty">資料不足以判斷趨勢。</p>;
  const values = points.map((point) => point.value as number);
  const padded = paddedDomain(values, 0.01);
  const yDomain: [number, number] = [Math.max(0, padded[0]), Math.max(padded[1], 0.01)];
  const xDomain: [number, number] = [0, Math.max(points.length - 1, 1)];
  const xTicks = indexedTicks(points.map((point) => point.bucket)).map((tick) => ({ ...tick, position: scaleLinear(tick.position, xDomain, [CHART_PLOT.left, CHART_PLOT.right]) }));
  const yTicks = makeTicks(yDomain, 5).map((tick) => ({ position: scaleLinear(tick, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]), label: formatNumber(tick) }));
  const path = points.map((point, index) => `${index ? "L" : "M"}${scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right])},${scaleLinear(point.value as number, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top])}`).join(" ");
  const selected = selectedIndex == null ? null : points[selectedIndex];

  return (
    <div className="chart-frame report-chart">
      <header className="chart-panel-header"><h3>{reportMetricLabel(data.metric)}趨勢（{data.unit}）</h3><span>Y 軸：{data.unit}</span></header>
      <svg
        viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
        role="group"
        aria-label="報表趨勢圖表；可用方向鍵查看資料點"
        tabIndex={0}
        onKeyDown={(event) => handleChartNavigationKeyDown(
          event,
          selectedIndex,
          points.length,
          setSelectedIndex,
        )}
      >
        <title>{reportMetricLabel(data.metric)}按{bucketLabel(data.bucket)}分組的趨勢；聚焦後可用方向鍵查看詳細值</title>
        <ChartAxes xTicks={xTicks} yTicks={yTicks} xLabel={`${bucketLabel(data.bucket)}區間`} yLabel={`${reportMetricLabel(data.metric)}（${data.unit}）`} />
        <path className="chart-line" d={path} stroke="var(--primary)" />
        {points.map((point, index) => {
          const x = scaleLinear(index, xDomain, [CHART_PLOT.left, CHART_PLOT.right]);
          const y = scaleLinear(point.value as number, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]);
          return <circle key={`${point.bucket}-${index}`} className="chart-point" cx={x} cy={y} r={selectedIndex === index ? 5 : 3.5} fill="var(--primary)" aria-hidden="true" onClick={() => setSelectedIndex(index)} />;
        })}
      </svg>
      <small className="chart-help">X 軸為時間區間、Y 軸為 {data.unit}；聚焦圖表後可用方向鍵查看樣本數與分布統計。</small>
      {selected && <ChartDetail title="趨勢資料詳細資料" rows={[{ label: "區間", value: selected.bucket }, { label: "數值", value: selected.value == null ? "—" : reportValue(selected.value, data.unit) }, { label: "樣本數", value: selected.count }, ...(selected.median == null ? [] : [{ label: "中位數", value: reportValue(selected.median, data.unit) }]), ...(selected.p10 == null ? [] : [{ label: "P10", value: reportValue(selected.p10, data.unit) }]), ...(selected.p90 == null ? [] : [{ label: "P90", value: reportValue(selected.p90, data.unit) }])]} />}
      <ChartDataTable
        title={`${reportMetricLabel(data.metric)}趨勢數值`}
        columns={["區間", "數值", "樣本數", "中位數", "P10", "P90"]}
        rows={points.map((point, index) => ({
          key: `${point.bucket}-${index}`,
          cells: [
            point.bucket,
            point.value == null ? "資料不足" : reportValue(point.value, data.unit),
            point.count,
            point.median == null ? "資料不足" : reportValue(point.median, data.unit),
            point.p10 == null ? "資料不足" : reportValue(point.p10, data.unit),
            point.p90 == null ? "資料不足" : reportValue(point.p90, data.unit),
          ],
        }))}
      />
    </div>
  );
}

export function HistogramChart({ data }: { data: HistogramResponse }) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  if (!data.buckets.length) return <p className="chart-empty">沒有直方圖區間。</p>;
  const maxCount = Math.max(...data.buckets.map((bucket) => bucket.count), 1);
  const yDomain: [number, number] = [0, Math.max(maxCount * 1.15, 1)];
  const step = (CHART_PLOT.right - CHART_PLOT.left) / data.buckets.length;
  const xTicks = indexedTicks(data.buckets.map((bucket) => bucket.bucket)).map((tick) => ({ ...tick, position: CHART_PLOT.left + (tick.position + 0.5) * step }));
  const yTicks = makeTicks(yDomain, 5).map((tick) => ({ position: scaleLinear(tick, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]), label: formatNumber(tick, 0) }));
  const selected = selectedIndex == null ? null : data.buckets[selectedIndex];

  return (
    <div className="chart-frame histogram-chart">
      <header className="chart-panel-header"><h3>分布（{data.unit}）</h3><span>Y 軸：筆數</span></header>
      <svg
        viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`}
        role="group"
        aria-label="報表直方圖；可用方向鍵查看區間"
        tabIndex={0}
        onKeyDown={(event) => handleChartNavigationKeyDown(
          event,
          selectedIndex,
          data.buckets.length,
          setSelectedIndex,
        )}
      >
        <title>{reportMetricLabel(data.metric)}分布；聚焦後可用方向鍵查看區間細節</title>
        <ChartAxes xTicks={xTicks} yTicks={yTicks} xLabel="數值區間" yLabel="筆數 (筆)" />
        {data.buckets.map((bucket, index) => {
          const height = CHART_PLOT.bottom - scaleLinear(bucket.count, yDomain, [CHART_PLOT.bottom, CHART_PLOT.top]);
          const x = CHART_PLOT.left + index * step + step * 0.15;
          const y = CHART_PLOT.bottom - height;
          return <rect key={`${bucket.bucket}-${index}`} className="chart-bar" x={x} y={y} width={Math.max(step * 0.7, 4)} height={Math.max(height, 1)} rx="4" aria-hidden="true" onClick={() => setSelectedIndex(index)} />;
        })}
      </svg>
      <small className="chart-help">X 軸為數值區間、Y 軸為樣本筆數；聚焦圖表後可用方向鍵查看最小值與最大值。</small>
      {selected && <ChartDetail title="直方圖區間詳細資料" rows={[{ label: "區間", value: selected.bucket }, { label: "下界", value: reportValue(selected.lower, data.unit) }, { label: "上界", value: reportValue(selected.upper, data.unit) }, { label: "筆數", value: selected.count }, ...(selected.minimum == null ? [] : [{ label: "最小值", value: reportValue(selected.minimum, data.unit) }]), ...(selected.maximum == null ? [] : [{ label: "最大值", value: reportValue(selected.maximum, data.unit) }]), ...(selected.value == null ? [] : [{ label: "代表值", value: reportValue(selected.value, data.unit) }])]} />}
      <ChartDataTable
        title={`${reportMetricLabel(data.metric)}分布數值`}
        columns={["區間", "下界", "上界", "筆數", "最小值", "最大值"]}
        rows={data.buckets.map((bucket, index) => ({
          key: `${bucket.bucket}-${index}`,
          cells: [
            bucket.bucket,
            reportValue(bucket.lower, data.unit),
            reportValue(bucket.upper, data.unit),
            bucket.count,
            bucket.minimum == null ? "資料不足" : reportValue(bucket.minimum, data.unit),
            bucket.maximum == null ? "資料不足" : reportValue(bucket.maximum, data.unit),
          ],
        }))}
      />
    </div>
  );
}

export function GroupComparisonChart({ data }: { data: GroupComparisonResponse }) {
  const groups = data.groups.filter(
    (group) => group.count > 0
      && group.minimum != null
      && group.q1 != null
      && group.median != null
      && group.q3 != null
      && group.maximum != null,
  );
  if (!groups.length) return <p className="chart-empty">沒有可繪製的群組分布。</p>;
  const maximum = Math.max(...groups.map((group) => group.maximum as number), 1);
  const domain: [number, number] = [0, maximum * 1.05];
  const rowHeight = Math.min(48, 190 / groups.length);
  const top = 38;
  const ticks = makeTicks(domain, 5).map((tick) => ({
    position: scaleLinear(tick, domain, [CHART_PLOT.left, CHART_PLOT.right]),
    label: formatNumber(tick),
  }));
  return (
    <div className="chart-frame report-chart">
      <header className="chart-panel-header"><h3>群組分布（{data.unit}）</h3><span>箱體 Q1–Q3；線段為最小值至最大值</span></header>
      <svg viewBox={`0 0 ${CHART_VIEWBOX.width} ${CHART_VIEWBOX.height}`} role="img" aria-label="描述性群組箱形圖">
        <title>各群組的最小值、四分位數、中位數、平均數與最大值</title>
        {ticks.map((tick) => <g key={tick.label}><line className="chart-grid-line" x1={tick.position} x2={tick.position} y1={top - 18} y2={CHART_PLOT.bottom} /><text className="chart-axis-label" x={tick.position} y={CHART_PLOT.bottom + 22} textAnchor="middle">{tick.label}</text></g>)}
        {groups.map((group, index) => {
          const y = top + index * rowHeight;
          const xMin = scaleLinear(group.minimum as number, domain, [CHART_PLOT.left, CHART_PLOT.right]);
          const xQ1 = scaleLinear(group.q1 as number, domain, [CHART_PLOT.left, CHART_PLOT.right]);
          const xMedian = scaleLinear(group.median as number, domain, [CHART_PLOT.left, CHART_PLOT.right]);
          const xQ3 = scaleLinear(group.q3 as number, domain, [CHART_PLOT.left, CHART_PLOT.right]);
          const xMax = scaleLinear(group.maximum as number, domain, [CHART_PLOT.left, CHART_PLOT.right]);
          const xMean = group.mean == null ? null : scaleLinear(group.mean, domain, [CHART_PLOT.left, CHART_PLOT.right]);
          return <g key={group.group}><text className="chart-axis-label" x={CHART_PLOT.left - 10} y={y + 4} textAnchor="end">{sportGroupLabel(group.group)}</text><line className="chart-line" x1={xMin} x2={xMax} y1={y} y2={y} /><line className="chart-line" x1={xMin} x2={xMin} y1={y - 7} y2={y + 7} /><line className="chart-line" x1={xMax} x2={xMax} y1={y - 7} y2={y + 7} /><rect className="chart-bar" x={xQ1} y={y - 11} width={Math.max(xQ3 - xQ1, 1)} height={22} rx={2} /><line x1={xMedian} x2={xMedian} y1={y - 11} y2={y + 11} stroke="var(--text)" strokeWidth={2} />{xMean != null && <circle cx={xMean} cy={y} r={3.5} fill="var(--surface)" stroke="var(--text)" strokeWidth={1.5} />}</g>;
        })}
      </svg>
      <small className="chart-help">不進行顯著性檢定；圓點為平均數，完整數值見下方清單。</small>
      <ChartDataTable
        title={`${reportMetricLabel(data.metric)}群組分布數值`}
        columns={["群組", "樣本數", "最小值", "Q1", "中位數", "平均數", "Q3", "最大值"]}
        rows={groups.map((group) => ({
          key: group.group,
          cells: [
            sportGroupLabel(group.group),
            group.count,
            reportValue(group.minimum as number, data.unit),
            reportValue(group.q1 as number, data.unit),
            reportValue(group.median as number, data.unit),
            group.mean == null ? "資料不足" : reportValue(group.mean, data.unit),
            reportValue(group.q3 as number, data.unit),
            reportValue(group.maximum as number, data.unit),
          ],
        }))}
      />
    </div>
  );
}
