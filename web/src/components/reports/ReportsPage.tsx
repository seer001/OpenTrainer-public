import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import {
  getGroupComparison,
  getHistogram,
  getReportMetrics,
  getStatistics,
  getTrend,
  getWeeklyReport,
} from "../../api/client";
import type { StatisticsResponse, WeeklyReportResponse } from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { localDateKey } from "../../utils/date";
import type { DateRange } from "../../utils/dateRange";
import { formatDateTime, formatDistance, formatDuration } from "../../utils/format";
import {
  reasonLabel,
  reportMetricLabel,
  distanceKeyLabel,
  sportGroupLabel,
  sportLabel,
} from "../../utils/labels";
import {
  AccessibleSeriesChart,
  type AccessibleChartDatum,
} from "../charts/AccessibleSeriesChart";
import { formatNumber } from "../charts/chartUtils";
import { Card, DateRangePicker, EmptyState, ErrorState, Metric, Skeleton, Status } from "../ui";
import { GroupComparisonChart, HistogramChart, TrendChart } from "./ReportCharts";
import { SportTotals } from "./SportTotals";
import { TableScroll } from "../ui";

export type ReportFocus = "weekly" | "statistics" | "group-comparison";

/** The weekly report is sized in whole weeks (1..52), so a free date range is
 *  mapped to the smallest window that still covers it. */
function weeksInRange(from: string, to: string): number {
  const days = Math.round(
    (new Date(`${to}T12:00:00`).getTime() - new Date(`${from}T12:00:00`).getTime()) / 86_400_000,
  );
  return Math.min(52, Math.max(1, Math.ceil((days + 1) / 7)));
}

function oneYearBefore(dateKey: string): string {
  const value = new Date(`${dateKey}T12:00:00`);
  value.setFullYear(value.getFullYear() - 1);
  return localDateKey(value);
}

const ZONE_COLORS = [
  "var(--primary)",
  "var(--positive)",
  "var(--caution)",
  "var(--danger)",
  "var(--text-muted)",
];

function WeeklyReportVisuals({ data }: { data: WeeklyReportResponse }) {
  const latest = data.items.at(-1);
  const points: AccessibleChartDatum[] = data.items.map((row) => ({
    key: row.week_end,
    label: row.week_end,
    values: {
      trimp: row.trimp,
      distance: row.distance_km,
      easy: row.easy_pct,
      hard: row.hard_pct,
      ...Object.fromEntries(
        Object.entries(row.zone_hours ?? {}).map(([zone, hours]) => [`zone_${zone}`, hours]),
      ),
    },
  }));
  const zones = [
    ...new Set(data.items.flatMap((row) => Object.keys(row.zone_hours ?? {}))),
  ].sort((left, right) => Number(left) - Number(right));

  return (
    <>
      <Status
        kind={data.coverage.state === "current" ? "positive" : "caution"}
        label={`資料涵蓋率 ${Math.round((data.coverage.ratio ?? 0) * 100)}%`}
        detail={reasonLabel(data.coverage.reason) ?? data.algorithm_version}
      />
      {data.items.length === 0 && (
        <EmptyState title="這段期間沒有週報資料" />
      )}
      {latest && (
        <section className="detail-summary" aria-label="本週摘要">
          <Metric label="距離" value={`${formatNumber(latest.distance_km)} km`} />
          <Metric label="時間" value={`${formatNumber(latest.moving_time_h)} 小時`} />
          <Metric label="TRIMP" value={formatNumber(latest.trimp)} />
          <Metric
            label="負荷增幅"
            value={latest.ramp_pct == null ? "—" : `${formatNumber(latest.ramp_pct)}%`}
            detail={latest.ramp_flag ? "超過建議增幅" : "未觸發增幅警示"}
          />
          <Metric label="活動數" value={latest.activity_count} />
          <Metric
            label="TSB"
            value={data.latest_tsb == null ? "—" : formatNumber(data.latest_tsb)}
          />
          <Metric
            label="VO₂max 方向"
            value={
              data.vo2max_direction === "up"
                ? "↗ 上升"
                : data.vo2max_direction === "down"
                  ? "↘ 下降"
                  : data.vo2max_direction === "flat"
                    ? "→ 持平"
                    : "—"
            }
          />
          <Metric
            label="低強度占比"
            value={latest.easy_pct == null ? "—" : `${formatNumber(latest.easy_pct)}%`}
          />
        </section>
      )}
      <section className="analytics-chart-grid" aria-label="週報歷史圖表">
        <AccessibleSeriesChart
          title="每週訓練負荷"
          unit="TRIMP"
          xLabel="週末"
          points={points}
          series={[{ key: "trimp", label: "TRIMP", color: "var(--caution)" }]}
          nonNegative
        />
        <AccessibleSeriesChart
          title="每週距離"
          unit="km"
          xLabel="週末"
          points={points}
          series={[{ key: "distance", label: "距離", color: "var(--primary)" }]}
          nonNegative
        />
        {zones.length > 0 && (
          <AccessibleSeriesChart
            title="每週心率區間"
            unit="h"
            xLabel="週末"
            points={points}
            series={zones.map((zone, index) => ({
              key: `zone_${zone}`,
              label: `Z${zone}`,
              color: ZONE_COLORS[index % ZONE_COLORS.length],
            }))}
            nonNegative
          />
        )}
        {data.items.some((row) => row.easy_pct != null || row.hard_pct != null) && (
          <AccessibleSeriesChart
            title="低／高強度占比"
            unit="%"
            xLabel="週末"
            points={points}
            series={[
              { key: "easy", label: "低強度", color: "var(--positive)" },
              { key: "hard", label: "高強度", color: "var(--danger)" },
            ]}
            nonNegative
          />
        )}
      </section>
      <TableScroll>
        <table className="ui-table">
          <caption>最近 16 週訓練摘要</caption>
          <thead>
            <tr>
              <th scope="col">週末</th>
              <th scope="col">距離</th>
              <th scope="col">時間</th>
              <th scope="col">TRIMP</th>
              <th scope="col">負荷增幅</th>
              <th scope="col">區間資料涵蓋率</th>
            </tr>
          </thead>
          <tbody>
            {data.items.slice().reverse().map((row) => (
              <tr key={row.week_end}>
                <td>{row.week_end}</td>
                <td>{formatNumber(row.distance_km)} km</td>
                <td>{formatNumber(row.moving_time_h)} 小時</td>
                <td>{formatNumber(row.trimp)}</td>
                <td>
                  {row.ramp_pct == null ? "—" : `${formatNumber(row.ramp_pct)}%`}
                  {row.ramp_flag ? " !" : ""}
                </td>
                <td>
                  {row.zone_coverage == null
                    ? "—"
                    : `${Math.round(row.zone_coverage * 100)}%`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
    </>
  );
}

/** Volume by period, each row against the one before it.
 *
 * A column of distances says how much; the change beside it says which way
 * things are going, which is what the reader came for. Printed beside every
 * month, it is the fastest thing on the page to read.
 */
function PeriodComparison({
  rows,
  distance,
}: {
  rows: StatisticsResponse["mileage"];
  distance: boolean;
}) {
  if (rows.length === 0) return null;
  // Newest first: the current period is the one being asked about.
  const ordered = [...rows].reverse();
  return (
    <TableScroll>
      <table className="ui-table">
        <caption>各期間與前一期的比較</caption>
        <thead>
          <tr>
            <th scope="col">期間末日</th>
            <th scope="col">次數</th>
            <th scope="col">{distance ? "距離" : "時間"}</th>
            <th scope="col">與前一期</th>
          </tr>
        </thead>
        <tbody>
          {ordered.map((row, index) => {
            const value = distance ? row.distance_km : row.moving_time_h;
            const previous = ordered[index + 1];
            const before = previous ? (distance ? previous.distance_km : previous.moving_time_h) : null;
            // No baseline, or a baseline of zero: a percentage change from
            // nothing is not a number worth printing.
            const change = before && before > 0 && value != null ? ((value - before) / before) * 100 : null;
            return (
              <tr key={row.period_end}>
                <th scope="row">{row.period_end}</th>
                <td>{row.count}</td>
                <td>{value == null ? "—" : `${formatNumber(value)} ${distance ? "km" : "小時"}`}</td>
                <td className={change == null ? undefined : change >= 0 ? "delta-up" : "delta-down"}>
                  {change == null ? "—" : `${change >= 0 ? "+" : "−"}${Math.abs(change).toFixed(0)}%`}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}

function StatisticsVisuals({
  data,
  volumeMetric,
}: {
  data: StatisticsResponse;
  volumeMetric: "distance" | "time";
}) {
  const distance = volumeMetric === "distance";
  const unit = distance ? "km" : "h";
  const mileagePoints: AccessibleChartDatum[] = data.mileage.map((row) => ({
    key: row.period_end,
    label: row.period_end,
    values: {
      volume: distance ? row.distance_km : row.moving_time_h,
      average: distance
        ? row.moving_average_distance_km
        : row.moving_average_time_h,
    },
  }));
  const calendarPoints: AccessibleChartDatum[] = data.calendar.map((row) => ({
    key: row.date,
    label: row.date,
    values: { value: row.value },
  }));
  const seasonYears = [...new Set(data.seasons.map((row) => row.year))].sort();
  const seasonRows = new Map<number, AccessibleChartDatum>();
  for (const row of data.seasons) {
    const point = seasonRows.get(row.day_of_year) ?? {
      key: String(row.day_of_year),
      label: String(row.day_of_year),
      values: {},
    };
    point.values[`year_${row.year}`] = row.cumulative;
    seasonRows.set(row.day_of_year, point);
  }
  const hasDetails = data.mileage.length > 0
    || data.records.length > 0
    || data.sport_distribution.length > 0
    || data.group_distribution.length > 0
    || data.climbs.length > 0
    || data.calendar.length > 0
    || data.seasons.length > 0
    || data.achievements.length > 0;

  return (
    <>
      <section className="detail-summary" aria-label="統計摘要">
        <Metric label="里程分組" value={data.mileage.length} />
        <Metric label="紀錄" value={data.records.length} />
        <Metric label="運動種類" value={data.sport_distribution.length} />
        <Metric label="目前連續天數" value={`${data.streaks.current} 天`} />
        <Metric label="最長連續天數" value={`${data.streaks.longest} 天`} />
        <Metric label="成就" value={data.achievements.length} />
      </section>
      {!hasDetails && <EmptyState title="這段期間沒有統計明細" />}
      {mileagePoints.length > 0 && (
        <AccessibleSeriesChart
          title={distance ? "訓練距離趨勢" : "訓練時間趨勢"}
          unit={unit}
          xLabel="期間末日"
          points={mileagePoints}
          series={[
            { key: "volume", label: distance ? "距離" : "時間", color: "var(--primary)" },
            { key: "average", label: "4 期移動平均", color: "var(--positive)" },
          ]}
          nonNegative
        />
      )}
      <PeriodComparison distance={distance} rows={data.mileage} />
      <SportTotals />
      <section className="report-grid report-detail-grid">
        <div>
          <h3>運動群組</h3>
          {data.group_distribution.length ? (
            <ul className="report-list">
              {data.group_distribution.map((row) => (
                <li key={row.key}>
                  <span>{sportGroupLabel(row.key)} · {row.count} 筆</span>
                  <strong>
                    {distance
                      ? `${formatNumber(row.distance_km)} km`
                      : `${formatNumber(row.moving_time_h)} 小時`}
                  </strong>
                </li>
              ))}
            </ul>
          ) : <EmptyState title="沒有運動群組資料" />}
        </div>
        <div>
          <h3>運動種類分布</h3>
          {data.sport_distribution.length ? (
            <ul className="report-list">
              {data.sport_distribution.map((row) => (
                <li key={row.key}>
                  <span>{sportLabel(row.key)} · {row.count} 筆</span>
                  <strong>{formatNumber(row.share_pct ?? 0)}%</strong>
                </li>
              ))}
            </ul>
          ) : <EmptyState title="沒有運動種類資料" />}
        </div>
      </section>
      {data.records.length > 0 && (
        <TableScroll>
          <table className="ui-table">
            <caption>
              期間內最佳成績
              {/* Not "個人最佳紀錄": these are scoped to the selected window,
                  so the same 5 km can read 30:43 here and 21:02 on the
                  performance page, which computes over all history. */}
              <small className="ui-detail">{data.from} — {data.to} 之間跑出的最好成績。全時期紀錄見「表現分析」的成績預測。</small>
            </caption>
            <thead>
              <tr><th scope="col">距離</th><th scope="col">成績</th><th scope="col">日期</th><th scope="col">活動</th></tr>
            </thead>
            <tbody>
              {data.records.map((record) => (
                <tr key={`${record.distance_key}-${record.activity_id}`}>
                  <th scope="row">{distanceKeyLabel(record.distance_key, record.label)}</th>
                  <td>{formatDuration(record.duration_s)}</td>
                  <td>{record.achieved_on}</td>
                  <td><Link to={`/activities/${record.activity_id}`}>#{record.activity_id}</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      {data.climbs.length > 0 && (
        <section>
          <h3>爬升表現</h3>
          <div className="detail-summary">
            {data.climbs.map((climb) => (
              <Metric
                key={climb.group}
                label={climb.group === "hike" ? "健行" : "越野跑"}
                value={`${formatNumber(climb.elevation_gain_m)} m`}
                detail={`${climb.activity_count} 筆 · ${formatNumber(climb.moving_time_h)} 小時 · 中位爬升率 ${climb.median_ascent_rate_m_per_h == null ? "—" : `${formatNumber(climb.median_ascent_rate_m_per_h)} m/h`}`}
              />
            ))}
          </div>
        </section>
      )}
      <section className="analytics-chart-grid" aria-label="日曆與年度比較">
        {calendarPoints.length > 0 && (
          <AccessibleSeriesChart
            title="訓練日曆"
            unit={unit}
            xLabel="日期"
            points={calendarPoints}
            series={[{ key: "value", label: distance ? "距離" : "時間", color: "var(--positive)" }]}
            nonNegative
          />
        )}
        {seasonRows.size > 0 && (
          <AccessibleSeriesChart
            title="年度累積比較"
            unit={unit}
            xLabel="年度第幾天"
            points={[...seasonRows.values()]}
            series={seasonYears.map((year, index) => ({
              key: `year_${year}`,
              label: String(year),
              color: ZONE_COLORS[index % ZONE_COLORS.length],
            }))}
            nonNegative
          />
        )}
      </section>
      {data.achievements.length > 0 && (
        <TableScroll>
          <table className="ui-table">
            <caption>成就與徽章</caption>
            <thead>
              <tr><th scope="col">類型</th><th scope="col">名稱</th><th scope="col">日期</th><th scope="col">數值</th></tr>
            </thead>
            <tbody>
              {data.achievements.map((achievement) => (
                <tr key={`${achievement.kind}-${achievement.key}`}>
                  <td>{achievement.kind === "badge" ? "徽章" : "個人紀錄"}</td>
                  <th scope="row">{achievement.name}</th>
                  <td>{formatDateTime(achievement.achieved_at)}</td>
                  <td>{achievementValue(achievement.value, achievement.unit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </>
  );
}

/** A record's value in the shape its unit calls for.
 *
 * Garmin reports a time record in seconds and a distance record in metres, so
 * printing the raw figure gives "5733.61 s" where "1:35:34" is meant. Units the
 * backend could not name fall through to the plain number — better an
 * unexplained figure than a wrong label.
 */
function achievementValue(value: number | null | undefined, unit: string | null | undefined): string {
  if (value == null) return "—";
  if (unit === "s") return formatDuration(value);
  if (unit === "m") return formatDistance(value);
  return unit ? `${formatNumber(value)} ${unit}` : formatNumber(value);
}

export function ReportsPage({ focus }: { focus?: ReportFocus } = {}) {
  const asOf = useLocalDateKey();
  const initialRange = () => ({ from: oneYearBefore(asOf), to: asOf });
  const [range, setRange] = useState<DateRange>(initialRange);
  // An inverted range would be a simultaneous 400 from every report endpoint, so
  // only valid edits are applied; the inputs keep showing what was typed.
  const [{ from, to }, setAppliedRange] = useState<DateRange>(initialRange);
  function updateRange(next: DateRange) {
    setRange(next);
    if (next.from <= next.to) setAppliedRange(next);
  }
  const overview = focus == null;
  const needsMetrics = overview || focus === "group-comparison";
  const metrics = useQuery({ queryKey: ["reports", "metrics"], queryFn: ({ signal }) => getReportMetrics(signal), enabled: needsMetrics, retry: false });
  const [metric, setMetric] = useState("distance");
  const [trendBucket, setTrendBucket] = useState<"day" | "week" | "month" | "year">("week");
  const [slopeUnit, setSlopeUnit] = useState<"per_bucket" | "per_day">("per_bucket");
  const [bins, setBins] = useState(12);
  const [hideEmpty, setHideEmpty] = useState(true);
  const [frequency, setFrequency] = useState<"week" | "month" | "year">("week");
  const [volumeMetric, setVolumeMetric] = useState<"distance" | "time">("distance");
  const trendPayload = { metric, group: "all", bucket: trendBucket, slope_unit: slopeUnit, from, to };
  const histogramPayload = { metric, group: "all", bins, hide_empty: hideEmpty, from, to };
  const trend = useQuery({ queryKey: ["reports", "trend", trendPayload], queryFn: ({ signal }) => getTrend(trendPayload, signal), enabled: metrics.isSuccess && overview, retry: false });
  const histogram = useQuery({ queryKey: ["reports", "histogram", histogramPayload], queryFn: ({ signal }) => getHistogram(histogramPayload, signal), enabled: metrics.isSuccess && overview, retry: false });
  // Sports are compared against each other; temperature bands only mean
  // something inside one sport, so that grouping carries a sport with it.
  const [groupBy, setGroupBy] = useState<"sport_group" | "temperature_band">("sport_group");
  const [comparisonSport, setComparisonSport] = useState("run");
  const comparisonScope = groupBy === "sport_group" ? "all" : comparisonSport;
  const comparison = useQuery({ queryKey: ["reports", "group-comparison", metric, from, to, groupBy, comparisonScope], queryFn: ({ signal }) => getGroupComparison({ metric, group: comparisonScope, group_by: groupBy, from, to }, signal), enabled: metrics.isSuccess && (overview || focus === "group-comparison"), retry: false });
  const weeklyWindow = weeksInRange(from, to);
  const weekly = useQuery({ queryKey: ["reports", "weekly", weeklyWindow, to], queryFn: ({ signal }) => getWeeklyReport(weeklyWindow, signal, to), enabled: overview || focus === "weekly", retry: false });
  const statistics = useQuery({ queryKey: ["reports", "statistics", from, to, frequency, volumeMetric], queryFn: ({ signal }) => getStatistics(from, to, frequency, volumeMetric, signal), enabled: overview || focus === "statistics", retry: false });

  if (needsMetrics && metrics.isPending) return <div className="page-content"><Skeleton width="240px" height="3rem" /><Skeleton height="200px" /></div>;
  if (needsMetrics && metrics.isError) return <div className="page-content"><ErrorState title="報告無法載入" /></div>;
  const metricUnit = metrics.data?.items.find((item) => item.name === metric)?.unit ?? "";

  return (
    <div className="page-content reports-page">
      <header className="page-heading"><div><p className="eyebrow">報告</p><h1>{focus === "weekly" ? "週報" : focus === "statistics" ? "統計" : focus === "group-comparison" ? "群組比較" : "報告"}</h1><p>所有公式由 Python 分析核心計算；空值保留為資料不足，不補零。</p></div></header>
      <DateRangePicker value={range} onChange={updateRange} max={asOf} />
      <nav className="performance-domain-nav" aria-label="報告路由">
        <Link to="/reports">總覽</Link>
        <Link to="/reports/weekly">週報</Link>
        <Link to="/reports/statistics">統計</Link>
        <Link to="/reports/group-comparison">群組比較</Link>
      </nav>
      {(overview || focus === "group-comparison") && (
      <section className="report-toolbar">
        <label>指標<select value={metric} onChange={(event) => setMetric(event.target.value)}>{metrics.data?.items.map((item) => <option key={item.name} value={item.name}>{reportMetricLabel(item.name)} · {item.unit}</option>)}</select></label>
        {overview && <>
        <label>趨勢分組<select value={trendBucket} onChange={(event) => setTrendBucket(event.target.value as typeof trendBucket)}><option value="day">日</option><option value="week">週</option><option value="month">月</option><option value="year">年</option></select></label>
        <label>斜率單位<select value={slopeUnit} onChange={(event) => setSlopeUnit(event.target.value as typeof slopeUnit)}><option value="per_bucket">每分組</option><option value="per_day">每日</option></select></label>
        <label>直方圖區間數<input aria-label="直方圖區間數" type="number" min={2} max={50} value={bins} onChange={(event) => setBins(Math.min(50, Math.max(2, Number(event.target.value))))} /></label>
        <label><input type="checkbox" checked={hideEmpty} onChange={(event) => setHideEmpty(event.target.checked)} />隱藏空區間</label>
        </>}
      </section>
      )}
      {(overview || focus === "group-comparison") && (
      <section className="report-grid">
        {overview && <>
        <Card><h2>趨勢</h2>{trend.isError ? <ErrorState title="趨勢無法載入" onRetry={() => { void trend.refetch(); }} /> : trend.data ? <><TrendChart data={trend.data} /><p className="muted">斜率：{trend.data.trend.slope == null ? "—" : `${formatNumber(Number(trend.data.trend.slope))} ${trend.data.trend.slope_unit === "per_day" ? "每日" : "每分組"}`}</p></> : <EmptyState title="資料不足以判斷趨勢" />}</Card>
        <Card><h2>直方圖</h2>{histogram.isError ? <ErrorState title="直方圖無法載入" onRetry={() => { void histogram.refetch(); }} /> : histogram.data ? <HistogramChart data={histogram.data} /> : <EmptyState title="沒有直方圖區間" />}</Card>
        </>}
        <Card>
          <h2>描述性群組比較（{metricUnit}）</h2>
          <div className="comparison-controls">
              <label>
                <span>分組方式</span>
                <select onChange={(event) => setGroupBy(event.target.value as typeof groupBy)} value={groupBy}>
                  <option value="sport_group">依運動</option>
                  <option value="temperature_band">依氣溫</option>
                </select>
              </label>
              {groupBy === "temperature_band" && (
                <label>
                  <span>運動</span>
                  <select onChange={(event) => setComparisonSport(event.target.value)} value={comparisonSport}>
                    <option value="run">跑步</option>
                    <option value="cycle">自行車</option>
                    <option value="hike">健行</option>
                  </select>
                </label>
              )}
            </div>
            {groupBy === "temperature_band" && (
              <p className="muted">
                同一項運動在不同氣溫下的表現。天氣資料涵蓋約 88% 的活動；沒有氣溫紀錄的不列入比較。
              </p>
            )}
            {comparison.isError ? <ErrorState title="群組比較無法載入" onRetry={() => { void comparison.refetch(); }} /> : comparison.data?.groups.length ? <><p className="muted">{reasonLabel(comparison.data.note) ?? comparison.data.note}</p><GroupComparisonChart data={comparison.data} /><ul className="report-list">{comparison.data.groups.map((group) => <li key={group.group}><span>{sportGroupLabel(group.group)} · 樣本數 {group.count} · Q1 {group.q1 == null ? "—" : formatNumber(group.q1)} · Q3 {group.q3 == null ? "—" : formatNumber(group.q3)}</span><strong>中位數 {group.median == null ? "—" : formatNumber(group.median)} · 平均數 {group.mean == null ? "—" : formatNumber(group.mean)} {metricUnit}</strong></li>)}</ul></> : <EmptyState title="沒有分組資料" />}
        </Card>
      </section>
      )}
      {(overview || focus === "weekly") && (
      <Card>
        <h2>週報</h2>
        {weekly.isPending ? <Skeleton height="10rem" /> : weekly.isError ? <ErrorState title="週報無法載入" onRetry={() => { void weekly.refetch(); }} /> : weekly.data.coverage.state === "missing" ? <Status kind="unknown" label="週報資料不足" detail={reasonLabel(weekly.data.missing_reason) ?? "選定期間沒有活動"} /> : <WeeklyReportVisuals data={weekly.data} />}
      </Card>
      )}
      {(overview || focus === "statistics") && (
      <Card>
        <div className="section-heading">
          <h2>統計</h2>
          <div className="report-toolbar"><label>期間<select value={frequency} onChange={(event) => setFrequency(event.target.value as typeof frequency)}><option value="week">週</option><option value="month">月</option><option value="year">年</option></select></label><label>訓練量<select value={volumeMetric} onChange={(event) => setVolumeMetric(event.target.value as typeof volumeMetric)}><option value="distance">距離</option><option value="time">時間</option></select></label></div>
        </div>
        {statistics.isPending ? <Skeleton height="10rem" /> : statistics.isError ? <ErrorState title="統計資料無法載入" onRetry={() => { void statistics.refetch(); }} /> : statistics.data.coverage.state === "missing" ? <Status kind="unknown" label="統計資料不足" detail={reasonLabel(statistics.data.missing_reason) ?? "選定期間沒有活動"} /> : (
          <>
            <Status
              kind={statistics.data.coverage.state === "current" ? "positive" : "caution"}
              label={`資料涵蓋率 ${Math.round((statistics.data.coverage.ratio ?? 0) * 100)}%`}
              detail={reasonLabel(statistics.data.coverage.reason) ?? statistics.data.algorithm_version}
            />
            <StatisticsVisuals data={statistics.data} volumeMetric={volumeMetric} />
          </>
        )}
      </Card>
      )}
    </div>
  );
}
