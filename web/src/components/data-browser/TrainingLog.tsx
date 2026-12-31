import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import {
  getActivityCalendar,
  mutationErrorMessage,
  putRecoveryNote,
  type ActivityCalendarResponse,
} from "../../api/client";
import { formatDistance, formatDuration, formatPace } from "../../utils/format";
import { sportLabel } from "../../utils/labels";
import { Button, EmptyState, ErrorState, Skeleton, Status } from "../ui";
import type { PeriodRange } from "./PeriodNavigator";
import { TableScroll } from "../ui";

type Day = ActivityCalendarResponse["days"][number];

const WEEKDAYS = ["日", "一", "二", "三", "四", "五", "六"] as const;

function weekdayOf(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  return WEEKDAYS[new Date(year, month - 1, day).getDay()];
}

/** ISO week key, so a log spanning a month still groups by training week. */
function isoWeekKey(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  const at = new Date(Date.UTC(year, month - 1, day));
  // Thursday of this week decides the year the week belongs to.
  at.setUTCDate(at.getUTCDate() + 4 - (at.getUTCDay() || 7));
  const yearStart = new Date(Date.UTC(at.getUTCFullYear(), 0, 1));
  const week = Math.ceil(((at.getTime() - yearStart.getTime()) / 86_400_000 + 1) / 7);
  return `${at.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

type Totals = { count: number; distance: number; duration: number; load: number };

function addDay(totals: Totals, day: Day): Totals {
  return {
    count: totals.count + day.summary.activity_count,
    distance: totals.distance + (day.summary.distance_m ?? 0),
    duration: totals.duration + (day.summary.duration_s ?? 0),
    load: totals.load + (day.summary.load ?? 0),
  };
}

const EMPTY: Totals = { count: 0, distance: 0, duration: 0, load: 0 };

/** Pace of a whole week or day, from its totals rather than an average of
 *  averages — which would weight a 2 km jog the same as a 20 km long run. */
function aggregatePace(totals: Totals): number | null {
  if (totals.distance <= 0 || totals.duration <= 0) return null;
  return totals.duration / (totals.distance / 1000);
}

/** A bar showing this day's load against the busiest day on screen.
 *
 * The point of a training log is the shape of a week, and a column of numbers
 * does not have a shape. Scaled to the visible maximum rather than an absolute
 * one so the contrast stays useful whatever the athlete's volume.
 */
function LoadBar({ load, peak }: { load: number; peak: number }) {
  if (load <= 0 || peak <= 0) return null;
  const pct = Math.max(4, Math.round((load / peak) * 100));
  return (
    <span className="log-bar" aria-hidden="true">
      <i style={{ width: `${pct}%` }} />
    </span>
  );
}

/** The day's note, editable in place.
 *
 * `PUT /recovery/notes/{date}` has existed since the table did, reachable only
 * from a single form on the recovery page that always writes today. Nothing
 * linked to any other day, and the table has stayed empty ever since. A log
 * row is where a day is actually being thought about.
 */
function DayNote({ date, note, onSaved }: { date: string; note: string | null; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(note ?? "");
  const [failed, setFailed] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: (text: string) => putRecoveryNote(date, { note: text.trim() ? text.trim() : null }),
    onSuccess: () => {
      setFailed(null);
      setEditing(false);
      onSaved();
    },
    onError: (error) => setFailed(mutationErrorMessage(error, "筆記儲存失敗")),
  });

  if (!editing) {
    return note ? (
      <button className="log-note" onClick={() => { setDraft(note); setEditing(true); }} type="button">
        {note}
      </button>
    ) : (
      <button
        className="log-note log-note-empty"
        onClick={() => setEditing(true)}
        type="button"
      >
        <span aria-hidden="true">＋</span>
        <span className="visually-hidden">{`為 ${date} 新增筆記`}</span>
      </button>
    );
  }

  return (
    <div className="log-note-editor">
      <textarea
        aria-label={`${date} 的筆記`}
        onChange={(event) => setDraft(event.target.value)}
        placeholder="這一天感覺如何？"
        value={draft}
      />
      <div>
        <Button disabled={save.isPending} onClick={() => save.mutate(draft)}>
          {save.isPending ? "儲存中…" : "儲存"}
        </Button>
        <Button onClick={() => { setEditing(false); setFailed(null); }} variant="ghost">
          取消
        </Button>
      </div>
      {failed && <Status kind="danger" label={failed} />}
    </div>
  );
}

function DayRow({ day, peak, onNoteSaved }: { day: Day; peak: number; onNoteSaved: () => void }) {
  const rest = day.activities.length === 0;
  const totals = addDay(EMPTY, day);
  const pace = aggregatePace(totals);
  return (
    <tr className={rest ? "log-rest" : undefined}>
      <th scope="row">
        <time dateTime={day.date}>{day.date.slice(5)}</time>
        <small>{weekdayOf(day.date)}</small>
      </th>
      <td className="log-what">
        {rest ? (
          <span className="log-rest-label">
            {day.planned_workouts.length > 0 ? "休息（計畫內）" : "休息"}
          </span>
        ) : (
          day.activities.map((activity) => {
            const sport = sportLabel(activity.sport);
            const name = activity.title ?? activity.activity_type ?? sport;
            // Only add the second line when it says something the first does
            // not — otherwise every untitled run reads "跑步 / 跑步".
            const kind = activity.activity_type ?? sport;
            return (
              <Link key={activity.id} to={`/activities/${activity.id}`}>
                <strong>{name}</strong>
                {kind !== name && <small>{kind}</small>}
              </Link>
            );
          })
        )}
      </td>
      <td className="log-num">{rest ? "" : formatDistance(totals.distance)}</td>
      <td className="log-num">{rest ? "" : formatDuration(totals.duration)}</td>
      <td className="log-num">{pace == null ? "" : formatPace(pace, { suffix: true })}</td>
      <td className="log-num">
        {day.activities.some((activity) => activity.avg_hr != null)
          ? `${Math.round(
              day.activities.reduce((sum, a) => sum + (a.avg_hr ?? 0), 0)
                / day.activities.filter((a) => a.avg_hr != null).length,
            )} bpm`
          : ""}
      </td>
      <td className="log-num">{totals.load > 0 ? Math.round(totals.load) : ""}</td>
      <td className="log-load">
        <LoadBar load={totals.load} peak={peak} />
      </td>
      <td className="log-note-cell">
        <DayNote date={day.date} note={day.note?.note ?? null} onSaved={onNoteSaved} />
      </td>
    </tr>
  );
}

function WeekRow({ week, totals }: { week: string; totals: Totals }) {
  const pace = aggregatePace(totals);
  return (
    <tr className="log-week">
      <th scope="row">{week.replace(/^\d{4}-/, "")}</th>
      <td className="log-what">{totals.count} 次訓練</td>
      <td className="log-num">{formatDistance(totals.distance)}</td>
      <td className="log-num">{formatDuration(totals.duration)}</td>
      <td className="log-num">{pace == null ? "" : formatPace(pace, { suffix: true })}</td>
      <td className="log-num" />
      <td className="log-num">{Math.round(totals.load)}</td>
      <td className="log-load" />
      <td className="log-note-cell" />
    </tr>
  );
}

/**
 * The training log as a calendar: one row per day, rest days included.
 *
 * A list that only shows the days you trained cannot answer the question a
 * log exists to answer — how a week was arranged. Printing the blank days
 * with a weekly subtotal underneath is what makes the table readable at a
 * glance.
 */
export function TrainingLog({ range }: { range: PeriodRange }) {
  const queryClient = useQueryClient();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["calendar"] });
  const query = useQuery({
    queryKey: ["calendar", "log", range.from, range.to],
    queryFn: ({ signal }) => getActivityCalendar(range.from, range.to, signal),
    retry: false,
  });

  if (query.isPending) return <Skeleton height="220px" />;
  if (query.isError) {
    return <ErrorState title="訓練日誌無法載入" onRetry={() => void query.refetch()} />;
  }
  const days = query.data.days;
  if (days.length === 0) return <EmptyState title="這段期間沒有任何一天" />;

  const peak = Math.max(...days.map((day) => day.summary.load ?? 0), 0);
  const weeks = new Map<string, Totals>();
  for (const day of days) {
    const key = isoWeekKey(day.date);
    weeks.set(key, addDay(weeks.get(key) ?? EMPTY, day));
  }

  // Rows in date order, with each week's subtotal appearing after its last day.
  const rows: React.ReactNode[] = [];
  days.forEach((day, index) => {
    rows.push(<DayRow day={day} key={day.date} onNoteSaved={refresh} peak={peak} />);
    const week = isoWeekKey(day.date);
    const nextWeek = index + 1 < days.length ? isoWeekKey(days[index + 1].date) : null;
    if (week !== nextWeek) {
      rows.push(<WeekRow key={`week-${week}`} totals={weeks.get(week) ?? EMPTY} week={week} />);
    }
  });

  return (
    <TableScroll>
      <table className="training-log">
        <caption>訓練日誌 · 含休息日與每週小計</caption>
        <thead>
          <tr>
            <th scope="col">日期</th>
            <th scope="col">內容</th>
            <th scope="col">距離</th>
            <th scope="col">時間</th>
            <th scope="col">配速</th>
            <th scope="col">心率</th>
            <th scope="col">負荷</th>
            <th scope="col">
              <span className="visually-hidden">負荷長條</span>
            </th>
            <th scope="col">筆記</th>
          </tr>
        </thead>
        <tbody>{rows}</tbody>
      </table>
    </TableScroll>
  );
}
