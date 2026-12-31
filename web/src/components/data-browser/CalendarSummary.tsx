import { useQuery } from "@tanstack/react-query";

import { getActivityCalendar } from "../../api/client";
import type { PeriodRange } from "./PeriodNavigator";
import { EmptyState, Skeleton } from "../ui";

export function CalendarSummary({ range }: { range: PeriodRange }) {
  const query = useQuery({ queryKey: ["calendar", range.from, range.to], queryFn: ({ signal }) => getActivityCalendar(range.from, range.to, signal), retry: false });
  if (query.isPending) return <div className="calendar-strip"><Skeleton width="100%" height="72px" /></div>;
  if (query.isError || !Array.isArray(query.data?.days)) return null;
  if (query.data.days.every((day) => day.activities.length === 0 && day.planned_workouts.length === 0)) return <EmptyState title="這段期間沒有活動或計畫" />;
  return <div className="calendar-strip" aria-label="每日活動與計畫摘要">{query.data.days.map((day) => <article key={day.date} className={day.activities.length || day.planned_workouts.length ? "has-work" : ""}><strong>{day.date.slice(5)}</strong><span>{day.activities.length ? `${day.activities.length} 活動` : "休息"}</span>{day.planned_workouts.length > 0 && <small>{day.planned_workouts.length} 計畫</small>}</article>)}</div>;
}
