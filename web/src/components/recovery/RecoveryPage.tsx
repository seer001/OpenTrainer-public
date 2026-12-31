import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { createHealthEvent, deleteHealthEvent, getRecovery, getRecoveryHistory, mutationErrorMessage, patchHealthEvent, putRecoveryNote, type HealthEventResource, type RecoveryHistoryPoint } from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { localDateDaysAgo } from "../../utils/date";
import { reasonLabel, sourceLabel } from "../../utils/labels";
import { AnalysisMaintenanceState } from "../analysis/AnalysisMaintenanceState";
import { IntradayCard } from "./IntradayCard";
import { Button, Card, ConfirmDialog, EmptyState, Metric, Skeleton, Status } from "../ui";
import { RecoveryTrendChart } from "./RecoveryTrendChart";
import { BodyCompositionCard } from "./BodyCompositionCard";

type RecoveryLight = "green" | "yellow" | "red" | "unknown";
type StatusKind = "positive" | "caution" | "danger" | "unknown";
type SubjectiveKey = "mental_state" | "fatigue" | "stress" | "soreness";
type SubjectiveValues = Record<SubjectiveKey, number | null>;
type EventDraft = {
  eventType: "injury" | "illness";
  startDate: string;
  endDate: string;
  severity: string;
  bodyPart: string;
  title: string;
  notes: string;
};

const SUBJECTIVE_FIELDS: Array<{ key: SubjectiveKey; label: string }> = [
  { key: "mental_state", label: "心理狀態" },
  { key: "fatigue", label: "疲勞" },
  { key: "stress", label: "壓力" },
  { key: "soreness", label: "痠痛" },
];
const LIGHT_LABEL: Record<RecoveryLight, string> = {
  green: "良好",
  yellow: "留意",
  red: "警示",
  unknown: "資料不足",
};
/** The raw measurement behind each recovery component, keyed as the API keys it.
 *
 * The component values are 0–100 contributions, not measurements: an athlete
 * with a 44 bpm resting heart rate scores 90 on `rhr`. Showing "靜息心率 90.0"
 * alone invites reading that as 90 bpm — the exact opposite of what it means —
 * so the score is labelled as a score and the measurement is shown beside it.
 */
const COMPONENT_MEASUREMENT: Record<
  string,
  { key: keyof RecoveryHistoryPoint; unit: string; decimals?: number }
> = {
  rhr: { key: "resting_hr_bpm", unit: "bpm" },
  resting_hr: { key: "resting_hr_bpm", unit: "bpm" },
  hrv: { key: "hrv_last_night_ms", unit: "ms" },
  sleep: { key: "sleep_duration_h", unit: "h", decimals: 1 },
  sleep_debt: { key: "sleep_debt_h", unit: "h", decimals: 1 },
  weight: { key: "weight_kg", unit: "kg", decimals: 1 },
  body_fat: { key: "body_fat_pct", unit: "%", decimals: 1 },
};

/** The newest non-null reading for a component, or null when it never arrived. */
function latestMeasurement(
  key: string,
  points: readonly RecoveryHistoryPoint[],
): string | null {
  const spec = COMPONENT_MEASUREMENT[key];
  if (!spec) return null;
  for (let i = points.length - 1; i >= 0; i -= 1) {
    const value = points[i][spec.key];
    if (typeof value === "number" && Number.isFinite(value)) {
      return `${value.toFixed(spec.decimals ?? 0)} ${spec.unit}`;
    }
  }
  return null;
}

const COMPONENT_LABEL: Record<string, string> = {
  resting_hr: "靜息心率",
  rhr: "靜息心率",
  hrv: "HRV",
  sleep: "睡眠",
  sleep_debt: "睡眠債",
  training_load: "訓練負荷",
  weight: "體重",
  body_fat: "體脂率",
};
const FRESHNESS_LABEL: Record<string, string> = {
  current: "最新",
  stale: "已過期",
  missing: "缺少資料",
  not_provided: "裝置未提供",
  unknown: "狀態未知",
};

function lightKind(light: unknown): StatusKind {
  if (light === "green") return "positive";
  if (light === "yellow") return "caution";
  if (light === "red") return "danger";
  return "unknown";
}

function recordValue(value: unknown, key: string): unknown {
  if (!value || typeof value !== "object") return null;
  return (value as Record<string, unknown>)[key];
}

function noteText(value: unknown): string {
  const note = recordValue(value, "note");
  return typeof note === "string" ? note : "";
}

function noteSubjective(value: unknown): SubjectiveValues {
  return Object.fromEntries(SUBJECTIVE_FIELDS.map(({ key }) => {
    const candidate = recordValue(value, key);
    return [key, typeof candidate === "number" && Number.isFinite(candidate) ? candidate : null];
  })) as SubjectiveValues;
}

function eventDraftFrom(event: HealthEventResource): EventDraft {
  return {
    eventType: event.event_type === "illness" ? "illness" : "injury",
    startDate: event.start_date,
    endDate: event.end_date ?? "",
    severity: event.severity == null ? "" : String(event.severity),
    bodyPart: event.body_part ?? "",
    title: event.title,
    notes: event.notes ?? "",
  };
}

function eventResource(value: Record<string, unknown>): HealthEventResource | null {
  if (typeof value.id !== "number" || typeof value.title !== "string" || typeof value.start_date !== "string") return null;
  return {
    id: value.id,
    event_type: value.event_type === "illness" ? "illness" : "injury",
    start_date: value.start_date,
    end_date: typeof value.end_date === "string" ? value.end_date : null,
    severity: typeof value.severity === "number" ? value.severity : null,
    body_part: typeof value.body_part === "string" ? value.body_part : null,
    title: value.title,
    notes: typeof value.notes === "string" ? value.notes : null,
    created_at: typeof value.created_at === "string" ? value.created_at : "",
    updated_at: typeof value.updated_at === "string" ? value.updated_at : "",
  };
}

function eventPayload(draft: EventDraft): {
  event_type: "injury" | "illness";
  start_date: string;
  end_date: string | null;
  severity: number | null;
  body_part: string | null;
  title: string;
  notes: string | null;
} {
  return {
    event_type: draft.eventType,
    start_date: draft.startDate,
    end_date: draft.endDate || null,
    severity: draft.severity ? Number(draft.severity) : null,
    body_part: draft.bodyPart.trim() || null,
    title: draft.title.trim(),
    notes: draft.notes.trim() || null,
  };
}

function EventFields({ draft, onChange }: { draft: EventDraft; onChange: (next: EventDraft) => void }) {
  const set = (key: keyof EventDraft, value: string) => onChange({ ...draft, [key]: value });
  return <>
    <select aria-label="健康事件類型" value={draft.eventType} onChange={(event) => set("eventType", event.target.value)}><option value="injury">受傷</option><option value="illness">生病</option></select>
    <input aria-label="健康事件標題" value={draft.title} onChange={(event) => set("title", event.target.value)} placeholder="例如：左膝不適" required />
    <input aria-label="健康事件開始日期" type="date" value={draft.startDate} onChange={(event) => set("startDate", event.target.value)} required />
    <input aria-label="健康事件結束日期" type="date" value={draft.endDate} onChange={(event) => set("endDate", event.target.value)} />
    <input aria-label="健康事件嚴重度" type="number" min="1" max="5" value={draft.severity} onChange={(event) => set("severity", event.target.value)} placeholder="1-5" />
    <input aria-label="健康事件部位" value={draft.bodyPart} onChange={(event) => set("bodyPart", event.target.value)} placeholder="身體部位" />
    <textarea aria-label="健康事件備註" value={draft.notes} onChange={(event) => set("notes", event.target.value)} placeholder="備註" />
  </>;
}

export function RecoveryPage() {
  const today = useLocalDateKey();
  const from = localDateDaysAgo(29);
  const recovery = useQuery({ queryKey: ["recovery", today], queryFn: ({ signal }) => getRecovery(today, signal), retry: false });
  const history = useQuery({ queryKey: ["recovery", "history", from, today], queryFn: ({ signal }) => getRecoveryHistory(from, today, signal), retry: false });
  const queryClient = useQueryClient();
  const [noteDraft, setNoteDraft] = useState<{ date: string; note: string; subjective: SubjectiveValues } | null>(null);
  const [eventDraft, setEventDraft] = useState<EventDraft>({ eventType: "injury", startDate: today, endDate: "", severity: "", bodyPart: "", title: "", notes: "" });
  const [editingEvent, setEditingEvent] = useState<{ id: number; draft: EventDraft } | null>(null);
  const [deletingEvent, setDeletingEvent] = useState<HealthEventResource | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [analysisMaintenance, setAnalysisMaintenance] = useState(false);

  const invalidateDerived = () => {
    setAnalysisMaintenance(true);
    for (const key of ["dashboard", "performance", "health"]) void queryClient.invalidateQueries({ queryKey: [key] });
  };
  const updateCachedEvents = (update: (events: Record<string, unknown>[]) => Record<string, unknown>[]) => {
    queryClient.setQueryData(["recovery", today], (current: unknown) => {
      if (!current || typeof current !== "object") return current;
      const value = current as Record<string, unknown>;
      const events = Array.isArray(value.health_events)
        ? value.health_events.filter((event): event is Record<string, unknown> => Boolean(event) && typeof event === "object")
        : [];
      return { ...value, health_events: update(events) };
    });
  };

  const recoveryDate = recovery.data?.date ?? today;
  const note = noteDraft?.date === recoveryDate ? noteDraft.note : noteText(recovery.data?.note);
  const subjective = noteDraft?.date === recoveryDate ? noteDraft.subjective : noteSubjective(recovery.data?.note);
  const updateNote = (nextNote: string) => setNoteDraft({ date: recoveryDate, note: nextNote, subjective });
  const updateSubjective = (nextSubjective: SubjectiveValues) => setNoteDraft({ date: recoveryDate, note, subjective: nextSubjective });

  const noteSave = useMutation({
    mutationFn: () => putRecoveryNote(today, { ...subjective, note }),
    onSuccess: (saved) => {
      setNoteDraft({
        date: recoveryDate,
        note: saved.note ?? "",
        subjective: { mental_state: saved.mental_state ?? null, fatigue: saved.fatigue ?? null, stress: saved.stress ?? null, soreness: saved.soreness ?? null },
      });
      setMessage("每日紀錄已儲存");
      queryClient.setQueryData(["recovery", today], (current: unknown) => current && typeof current === "object" ? { ...current, note: saved } : current);
      invalidateDerived();
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "每日紀錄儲存失敗")),
  });
  const eventSave = useMutation({
    mutationFn: () => createHealthEvent(eventPayload(eventDraft)),
    onSuccess: (saved) => { updateCachedEvents((events) => [...events, { ...saved }]); setEventDraft({ eventType: "injury", startDate: today, endDate: "", severity: "", bodyPart: "", title: "", notes: "" }); setMessage("健康事件已新增"); invalidateDerived(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "健康事件新增失敗")),
  });
  const eventUpdate = useMutation({
    mutationFn: ({ id, draft }: { id: number; draft: EventDraft }) => patchHealthEvent(id, eventPayload(draft)),
    onSuccess: (saved) => { updateCachedEvents((events) => events.map((event) => event.id === saved.id ? { ...saved } : event)); setEditingEvent(null); setMessage("健康事件已更新"); invalidateDerived(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "健康事件更新失敗")),
  });
  const eventEnd = useMutation({
    mutationFn: (id: number) => patchHealthEvent(id, { end_date: today }),
    onSuccess: (saved) => { updateCachedEvents((events) => events.map((event) => event.id === saved.id ? { ...saved } : event)); setMessage("健康事件已結束"); invalidateDerived(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "健康事件結束失敗")),
  });
  const eventDelete = useMutation({
    mutationFn: (id: number) => deleteHealthEvent(id),
    onSuccess: (_deleted, id) => { updateCachedEvents((events) => events.filter((event) => event.id !== id)); setDeletingEvent(null); setMessage("健康事件已刪除"); invalidateDerived(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "健康事件刪除失敗")),
  });

  if (recovery.isPending || history.isPending) return <div className="page-content"><Skeleton width="240px" height="3rem" /><Skeleton height="180px" /></div>;
  if (recovery.isError || history.isError) {
    const error = recovery.error ?? history.error;
    return <div className="page-content"><AnalysisMaintenanceState error={error} onRetry={() => { void recovery.refetch(); void history.refetch(); }} /></div>;
  }
  const status = recovery.data.status as Record<string, unknown>;
  const statusComponents = status.components && typeof status.components === "object" ? status.components as Record<string, unknown> : {};
  const freshness = status.freshness && typeof status.freshness === "object" ? status.freshness as Record<string, unknown> : {};
  const missingReasons = Array.isArray(status.missing_reasons)
    ? status.missing_reasons.map(String).map((reason) => reasonLabel(reason) ?? reason)
    : [];
  const components = Object.entries(statusComponents);
  const score = typeof status.score === "number" ? status.score.toFixed(0) : "—";
  const light = (status.light ?? "unknown") as RecoveryLight;
  const tone = lightKind(light);
  const metricTone = tone === "unknown" ? "neutral" : tone;
  const events = recovery.data.health_events.map((value) => eventResource(value)).filter((event): event is HealthEventResource => event !== null);

  return <div className="page-content recovery-page">
    <header className="page-heading"><div><p className="eyebrow">恢復</p><h1>恢復</h1><p>{recovery.data.date} · {String(status.algorithm_version ?? "版本未知")}</p></div></header>
    {message && <div className="toast" role="status">{message}</div>}
    {analysisMaintenance && <AnalysisMaintenanceState status="stale" onCurrent={() => setAnalysisMaintenance(false)} />}
    <section className="detail-summary"><Metric label="今日分數" value={score} tone={metricTone} /><Metric label="狀態" value={LIGHT_LABEL[light]} /><Metric label="資料元件" value={`${components.length}`} /><Metric label="30 天資料點" value={`${history.data.points.length}`} /></section>
    <Card><div className="section-heading"><h2>恢復指標</h2><Status kind={tone} label={LIGHT_LABEL[light]} detail={missingReasons.length ? missingReasons.join(", ") : "資料新鮮度已標示於各項指標"} /></div><p className="field-hint">下面每一項是該指標對今日分數的貢獻，滿分 100 分。分數底下那一行才是當日的實際量測值。</p><div className="recovery-components">{components.length ? components.map(([key, component]) => {
      const measurement = latestMeasurement(key, history.data.points);
      const fresh = FRESHNESS_LABEL[String(freshness[key] ?? "unknown")] ?? String(freshness[key] ?? "狀態未知");
      return <Metric key={key} label={COMPONENT_LABEL[key] ?? key} value={typeof component === "number" ? `${component.toFixed(0)} 分` : String(component ?? "—")} detail={measurement ? `${measurement} · ${fresh}` : fresh} />;
    }) : <EmptyState title="恢復資料不足" />}</div></Card>
    <Card>
      <div className="section-heading">
        <h2>30 天生理趨勢</h2>
        <span className="muted">{history.data.from} — {history.data.to}</span>
      </div>
      <p className="muted">來源：{sourceLabel(history.data.source)}。資料缺口保留為斷線，不以 0 補值。</p>
      <div className="recovery-trend-grid">
        <RecoveryTrendChart title="靜息心率" explain="晨間靜息心率。個人基準比絕對值重要——比自己平常高 5 bpm 以上，通常是疲勞、睡眠不足或生病的早期訊號。" unit="bpm" points={history.data.points} series={[{ key: "resting_hr_bpm", label: "RHR", color: "var(--primary)" }]} />
        <RecoveryTrendChart title="HRV" explain="夜間心率變異度。單日波動很大，要看七日平均的方向；持續下滑再配上靜息心率上升，是該減量的組合。" unit="ms" points={history.data.points} series={[{ key: "hrv_last_night_ms", label: "昨夜平均", color: "var(--primary)" }, { key: "hrv_weekly_avg_ms", label: "七日平均", color: "var(--positive)" }]} />
        <RecoveryTrendChart title="睡眠時間" explain="每晚實際睡著的時間，不含躺床時間。單看一晚意義不大，看的是這段期間有沒有系統性不足。" unit="h" points={history.data.points} series={[{ key: "sleep_duration_h", label: "睡眠時間", color: "var(--primary)" }]} />
        <RecoveryTrendChart title="睡眠債" explain="最近 14 天累積的睡眠缺口。正值代表欠睡；欠得多的時候，安排高強度課表的效益會明顯下降。" unit="h" nonNegative={false} points={history.data.points} series={[{ key: "sleep_debt_h", label: "14 天睡眠債", color: "var(--caution)" }]} />
        <RecoveryTrendChart title="體重" unit="kg" points={history.data.points} series={[{ key: "weight_kg", label: "體重", color: "var(--primary)" }]} />
        <RecoveryTrendChart title="體脂率" unit="%" points={history.data.points} series={[{ key: "body_fat_pct", label: "體脂率", color: "var(--positive)" }]} />
      </div>
    </Card>
    <IntradayCard today={today} />
    <Card>
      <h2>每日紀錄與主觀狀態</h2>
      <p className="field-hint">量表範圍 1–5 分（1 為極佳／微弱，5 為極度疲勞／嚴重壓力或痠痛）。</p>
      <div className="subjective-grid">{SUBJECTIVE_FIELDS.map(({ key, label }) => <label key={key}>{label}<input aria-label={label} type="number" min="1" max="5" value={subjective[key] ?? ""} onChange={(event) => updateSubjective({ ...subjective, [key]: event.target.value ? Number(event.target.value) : null })} /></label>)}</div>
      <textarea aria-label="每日恢復紀錄" value={note} onChange={(event) => updateNote(event.target.value)} placeholder="記錄今天的主觀感受…" />
      <Button onClick={() => noteSave.mutate()} disabled={noteSave.isPending}>儲存紀錄</Button>
    </Card>
    <BodyCompositionCard />
    <Card><h2>健康事件</h2><form className="event-form" onSubmit={(event) => { event.preventDefault(); eventSave.mutate(); }}><EventFields draft={eventDraft} onChange={setEventDraft} /><Button type="submit" disabled={!eventDraft.title.trim() || eventSave.isPending}>新增事件</Button></form>{events.length ? <ul className="event-list">{events.map((event) => editingEvent?.id === event.id ? <li key={event.id}><form className="event-form" onSubmit={(formEvent) => { formEvent.preventDefault(); eventUpdate.mutate({ id: event.id, draft: editingEvent.draft }); }}><EventFields draft={editingEvent.draft} onChange={(draft) => setEditingEvent({ id: event.id, draft })} /><Button type="submit">儲存事件</Button><Button type="button" variant="secondary" onClick={() => setEditingEvent(null)}>取消</Button></form></li> : <li key={event.id}><strong>{event.title}</strong><span>{event.event_type === "injury" ? "受傷" : "生病"} · {event.start_date}{event.end_date ? ` — ${event.end_date}` : " · 進行中"}</span>{event.severity != null && <span>嚴重度 {event.severity}</span>}{event.body_part && <span>{event.body_part}</span>}{event.notes && <span>{event.notes}</span>}<div><Button variant="ghost" onClick={() => setEditingEvent({ id: event.id, draft: eventDraftFrom(event) })}>編輯</Button>{!event.end_date && <Button variant="secondary" onClick={() => eventEnd.mutate(event.id)}>結束事件</Button>}<Button variant="ghost" onClick={() => setDeletingEvent(event)}>刪除</Button></div></li>)}</ul> : <EmptyState title="目前沒有健康事件" />}</Card>
    {deletingEvent && <ConfirmDialog title="刪除健康事件？" description={`「${deletingEvent.title}」刪除後無法在介面復原。`} confirmLabel="確認刪除" busy={eventDelete.isPending} onConfirm={() => eventDelete.mutate(deletingEvent.id)} onCancel={() => setDeletingEvent(null)} />}
  </div>;
}
