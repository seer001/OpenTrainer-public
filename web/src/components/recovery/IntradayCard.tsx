import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getIntraday, type IntradayResponse } from "../../api/client";
import { AccessibleSeriesChart, type AccessibleChartDatum } from "../charts/AccessibleSeriesChart";
import { Card, EmptyState, ErrorState, Metric, Skeleton } from "../ui";

const SERIES_LABEL: Record<string, string> = {
  hr: "心率",
  stress: "壓力",
  spo2: "血氧",
};

/** Samples arrive at their own cadence — heart rate every two minutes, blood
 *  oxygen roughly hourly — so each series gets its own chart rather than one
 *  chart with three axes and mostly-empty rows. */
const SERIES_ORDER = ["hr", "stress", "spo2"] as const;

/** Axis unit for series the API reports without one. */
const AXIS_FALLBACK: Record<string, string> = { stress: "分" };

const EXPLAIN: Record<string, string> = {
  hr: "全天心率，不只訓練期間。夜間的低點就是靜息心率的來源；白天無故的高原期，通常對應壓力或睡眠不足。",
  stress: "手錶依心率變異度推出的壓力估計，0–100。訓練期間必然偏高，要看的是沒在訓練的時段有沒有降下來。",
  spo2: "夜間血氧。偶爾掉到 90% 以下多半是量測雜訊；整夜持續偏低才值得留意。",
};

function summary(points: { value: number }[]): { min: number; max: number; mean: number } | null {
  if (points.length === 0) return null;
  const values = points.map((point) => point.value);
  return {
    min: Math.min(...values),
    max: Math.max(...values),
    mean: values.reduce((total, value) => total + value, 0) / values.length,
  };
}

function clockLabel(iso: string): string {
  // Samples are stored in UTC. Slicing the ISO string would label a Taipei
  // midnight as 16:00 — every point on the axis eight hours out.
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return iso.slice(11, 16);
  return `${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
}

function chartPoints(series: IntradayResponse["series"][string]): AccessibleChartDatum[] {
  return series.points.map((point) => ({
    key: point.timestamp,
    // Only the clock matters within a single day, and a full ISO string would
    // not fit on the axis.
    label: clockLabel(point.timestamp),
    values: { value: point.value },
  }));
}

/**
 * A day of continuous samples, from tables that had no endpoint at all.
 *
 * Heart rate, stress and blood oxygen are captured continuously by the daily
 * sync and were write-only: the daily summaries were
 * derived from them, but nothing could show the samples themselves.
 */
export function IntradayCard({ today }: { today: string }) {
  // Null means "whatever the newest day with samples is" — the backend knows,
  // and between midnight and the 05:30 sync that is not today.
  const [day, setDay] = useState<string | null>(null);
  const intraday = useQuery({
    queryKey: ["wellness", "intraday", day ?? "latest"],
    queryFn: ({ signal }) => getIntraday(day, signal),
    retry: false,
  });
  const shown = day ?? intraday.data?.date ?? "";

  return (
    <Card>
      <div className="section-heading">
        <h2>全天生理數據</h2>
        <label className="intraday-day">
          <span>日期</span>
          <input type="date" value={shown} max={today} onChange={(event) => setDay(event.target.value)} />
        </label>
      </div>
      <p className="field-hint">
        手錶整天持續記錄的心率、壓力與血氧。每日摘要就是從這些取樣算出來的。
      </p>

      {intraday.isPending && <Skeleton height="12rem" />}
      {intraday.isError && (
        <ErrorState title="全天資料無法載入" onRetry={() => void intraday.refetch()} />
      )}
      {intraday.data && (
        <div className="intraday-grid">
          {SERIES_ORDER.map((name) => {
            const series = intraday.data.series[name];
            if (!series || series.points.length === 0) return null;
            const stats = summary(series.points);
            const unit = series.unit || "";
            // An axis reading "壓力 (壓力)" is what happens when a unitless
            // series borrows its own name as a unit.
            const axisUnit = unit || AXIS_FALLBACK[name] || "";
            return (
              <section key={name}>
                <div className="detail-summary">
                  <Metric
                    label={`${SERIES_LABEL[name]}最低`}
                    value={stats ? `${Math.round(stats.min)}${unit && ` ${unit}`}` : "—"}
                    term={null}
                  />
                  <Metric
                    label={`${SERIES_LABEL[name]}平均`}
                    value={stats ? `${Math.round(stats.mean)}${unit && ` ${unit}`}` : "—"}
                    term={null}
                  />
                  <Metric
                    label={`${SERIES_LABEL[name]}最高`}
                    value={stats ? `${Math.round(stats.max)}${unit && ` ${unit}`}` : "—"}
                    term={null}
                  />
                  <Metric label="取樣點" value={String(series.points.length)} term={null} />
                </div>
                <AccessibleSeriesChart
                  title={SERIES_LABEL[name]}
                  unit={axisUnit}
                  xLabel="時間"
                  points={chartPoints(series)}
                  series={[{ key: "value", label: SERIES_LABEL[name], color: "var(--primary)" }]}
                  explain={EXPLAIN[name]}
                  nonNegative
                />
              </section>
            );
          })}
          {SERIES_ORDER.every((name) => (intraday.data.series[name]?.points.length ?? 0) === 0) && (
            <EmptyState title="這一天沒有全天取樣">
              手錶當天可能沒有配戴，或這一天的資料尚未同步。
            </EmptyState>
          )}
        </div>
      )}
    </Card>
  );
}
