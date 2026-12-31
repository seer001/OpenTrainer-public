/* eslint-disable react-refresh/only-export-components -- range hook and component share one page contract. */

import { useEffect, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import { localDateKey } from "../../utils/date";

export type Period = "week" | "month" | "year" | "custom";
export type PeriodRange = { from: string; to: string; period: Period; anchor: string };

function parseDate(value: string | null, fallback: Date): Date {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return fallback;
  const parsed = new Date(`${value}T00:00:00`);
  return Number.isNaN(parsed.getTime()) ? fallback : parsed;
}

function addDays(date: Date, days: number): Date {
  const next = new Date(date.getTime());
  next.setDate(next.getDate() + days);
  return next;
}

function rangeFor(period: Period, anchor: Date, customFrom: string | null, customTo: string | null): { from: string; to: string } {
  if (period === "custom") {
    const from = parseDate(customFrom, anchor);
    const to = parseDate(customTo, from);
    return from <= to ? { from: localDateKey(from), to: localDateKey(to) } : { from: localDateKey(to), to: localDateKey(from) };
  }
  if (period === "month") {
    return { from: localDateKey(new Date(anchor.getFullYear(), anchor.getMonth(), 1)), to: localDateKey(new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0)) };
  }
  if (period === "year") {
    return { from: localDateKey(new Date(anchor.getFullYear(), 0, 1)), to: localDateKey(new Date(anchor.getFullYear(), 11, 31)) };
  }
  const mondayOffset = (anchor.getDay() + 6) % 7;
  const from = addDays(anchor, -mondayOffset);
  return { from: localDateKey(from), to: localDateKey(addDays(from, 6)) };
}

export function calculatePeriodRange(period: Period, anchorKey: string, customFrom?: string | null, customTo?: string | null): PeriodRange {
  const today = new Date();
  const anchor = parseDate(anchorKey, today);
  const range = rangeFor(period, anchor, customFrom ?? null, customTo ?? null);
  return { ...range, period, anchor: localDateKey(anchor) };
}

function shiftAnchor(period: Period, anchor: Date, direction: number): Date {
  if (period === "week") return addDays(anchor, direction * 7);
  if (period === "year") return new Date(anchor.getFullYear() + direction, 0, 1);
  if (period === "month") return new Date(anchor.getFullYear(), anchor.getMonth() + direction, 1);
  return addDays(anchor, direction * 7);
}

export function usePeriodRange(): { range: PeriodRange; move: (direction: number) => void; today: () => void; setPeriod: (period: Period) => void; setCustom: (key: "from" | "to", value: string) => void } {
  const [params, setParams] = useSearchParams();
  const periodValue = params.get("period");
  const period: Period = periodValue === "month" || periodValue === "year" || periodValue === "custom" ? periodValue : "week";
  const todayKey = localDateKey(new Date());
  const range = useMemo(() => calculatePeriodRange(period, params.get("anchor") ?? todayKey, params.get("from"), params.get("to")), [period, params, todayKey]);

  useEffect(() => {
    const next = new URLSearchParams(params);
    if (!next.get("period")) next.set("period", range.period);
    if (!next.get("anchor")) next.set("anchor", range.anchor);
    if (!next.get("from")) next.set("from", range.from);
    if (!next.get("to")) next.set("to", range.to);
    if (next.toString() !== params.toString()) setParams(next, { replace: true });
  }, [params, range, setParams]);

  function update(values: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(values)) next.set(key, value);
    next.set("page", "1");
    setParams(next);
  }

  function move(direction: number) {
    const anchor = parseDate(range.anchor, new Date());
    const nextAnchor = shiftAnchor(range.period, anchor, direction);
    const nextRange = calculatePeriodRange(range.period, localDateKey(nextAnchor), range.period === "custom" ? range.from : null, range.period === "custom" ? range.to : null);
    update({ anchor: nextRange.anchor, from: nextRange.from, to: nextRange.to });
  }

  function today() {
    const nextRange = calculatePeriodRange(range.period, todayKey, range.period === "custom" ? todayKey : null, range.period === "custom" ? todayKey : null);
    update({ anchor: todayKey, from: nextRange.from, to: nextRange.to });
  }

  return {
    range,
    move,
    today,
    setPeriod: (nextPeriod) => { const nextRange = calculatePeriodRange(nextPeriod, range.anchor); update({ period: nextPeriod, anchor: range.anchor, from: nextRange.from, to: nextRange.to }); },
    setCustom: (key, value) => { const next = { from: key === "from" ? value : range.from, to: key === "to" ? value : range.to }; update(next); },
  };
}

export function PeriodNavigator() {
  const { range, move, today, setPeriod, setCustom } = usePeriodRange();
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (target?.matches("input, select, textarea, [contenteditable='true']")) return;
      if (event.key === "ArrowLeft") { event.preventDefault(); move(-1); }
      if (event.key === "ArrowRight") { event.preventDefault(); move(1); }
      if (event.key.toLowerCase() === "t") { event.preventDefault(); today(); }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [move, today]);

  return (
    <section className="period-navigator" aria-label="期間導覽">
      <div className="period-controls"><button type="button" aria-label="上一個期間" onClick={() => move(-1)}>←</button><button type="button" aria-label="下一個期間" onClick={() => move(1)}>→</button><button type="button" onClick={today}>今天</button><strong>{range.from} — {range.to}</strong></div>
      <label>期間<select aria-label="期間" value={range.period} onChange={(event) => setPeriod(event.target.value as Period)}><option value="week">週</option><option value="month">月</option><option value="year">年</option><option value="custom">自訂</option></select></label>
      {range.period === "custom" && <div className="custom-period"><label>從<input type="date" value={range.from} onChange={(event) => setCustom("from", event.target.value)} /></label><label>到<input type="date" value={range.to} onChange={(event) => setCustom("to", event.target.value)} /></label></div>}
    </section>
  );
}
