import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import {
  getDashboardLayout,
  getDashboardPanel,
  listActivities,
  mutationErrorMessage,
  putDashboardLayout,
  type ActivityListItem,
  type DashboardPanelId,
  type DashboardPanelLayout,
  type DashboardPanelResponse,
} from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { useWeekStart } from "../../hooks/useWeekStart";
import { SUMMARY_PERIODS, summaryRange, type SummaryPeriod } from "../../utils/date";
import { qualityLabel, raceTargetLabel, reasonLabel, reasonRemedy, sportLabel } from "../../utils/labels";
import { AnalysisMaintenanceState } from "../analysis/AnalysisMaintenanceState";
import { formatRelativeTime } from "../../utils/format";
import {
  acRatioTone,
  acRatioWorking,
  peakContext,
  tsbBandLabel,
  tsbTone,
  tsbWorking,
} from "../../utils/interpret";
import { Button, Card, EmptyState, ErrorState, InsufficientData, Metric, Skeleton, Status } from "../ui";
import { WeeklyVolumePanel } from "./WeeklyVolumePanel";

/** `source: "local"` panels fetch their own data because their content depends
 *  on choices the reader makes inside the panel, and `GET /dashboard/panels/{id}`
 *  takes no parameters beyond a date range. They still take part in the layout. */
type PanelDefinition = {
  id: DashboardPanelId | "weekly_volume";
  title: string;
  source: "api" | "local";
  width?: 1 | 2 | 3;
};

const PANEL_DEFINITIONS: ReadonlyArray<PanelDefinition> = [
  { id: "activity_browser", title: "活動總覽", source: "api", width: 3 },
  { id: "weekly_volume", title: "週總量趨勢", source: "local", width: 3 },
  { id: "load", title: "訓練負荷", source: "api" },
  { id: "performance", title: "表現趨勢", source: "api" },
  { id: "recovery", title: "恢復狀態", source: "api" },
  { id: "prognosis", title: "成績預測", source: "api" },
  { id: "training_plan", title: "訓練計畫", source: "api" },
  { id: "sync", title: "同步與資料新鮮度", source: "api" },
];

const API_PANELS = PANEL_DEFINITIONS.filter(
  (panel): panel is PanelDefinition & { id: DashboardPanelId } => panel.source === "api",
);

type DashboardPanel = DashboardPanelResponse["panel"];

function defaultLayout(): DashboardPanelLayout[] {
  return PANEL_DEFINITIONS.map(({ id, width }, order) => ({
    id,
    visible: true,
    order,
    width: width ?? 1,
  }));
}

function numberValue(data: object, key: string): string {
  const value = (data as Record<string, unknown>)[key];
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(1) : "—";
}

function recoveryStatusKind(light: unknown): "positive" | "caution" | "danger" | "unknown" {
  if (light === "green") return "positive";
  if (light === "yellow") return "caution";
  if (light === "red") return "danger";
  return "unknown";
}

function recoveryStatusLabel(light: unknown): string {
  if (light === "green") return "恢復良好";
  if (light === "yellow") return "需要留意";
  if (light === "red") return "建議休息";
  return "資料不足";
}

/** A panel's state, when it is worth saying.
 *
 * "資料正常" appeared above all eight panels at once, which is the same as
 * saying nothing while taking up the line where the panel's name should lead.
 * A status that never varies carries no information; the ones that do still
 * announce themselves.
 */
function panelStatusLabel(
  status: DashboardPanel["status"] | "loading" | "error" | undefined,
): string | null {
  if (status === "ok") return null;
  if (status === "maintenance") return "需要維護";
  if (status === "error") return "載入失敗";
  return "載入中";
}

function syncStatusLabel(status: unknown): string {
  if (status === "success") return "完成";
  if (status === "partial") return "部分完成";
  if (status === "failed") return "失敗";
  if (status === "running") return "執行中";
  if (status === "cancelled") return "已取消";
  return "尚無同步紀錄";
}

type PrognosisSummary = {
  targetKey: string;
  label: string;
  minMinutes: number;
  maxMinutes: number;
  models: number;
  worstQuality: string | undefined;
};

// The API emits one prediction per (distance, model) on purpose — it presents
// several methods rather than pretending one is authoritative, and the
// performance page renders that as a distance-by-model matrix. A dashboard
// panel has room for a handful of rows, and slicing the first four raw items
// used to show "5 km" three times with three different times, which reads as
// a broken number rather than as three methods disagreeing. Summarise per
// distance instead, and show the spread when the methods do not agree.
const QUALITY_ORDER = ["good", "extrapolated", "stale", "insufficient"];

function summarisePrognosis(items: ReadonlyArray<Record<string, unknown>>): PrognosisSummary[] {
  const byTarget = new Map<string, PrognosisSummary>();
  for (const item of items) {
    const targetKey = String(item.target_key ?? item.label ?? "");
    const minutes = Number(item.predicted_s ?? 0) / 60;
    if (!Number.isFinite(minutes)) continue;
    const level = (item.quality as Record<string, unknown> | undefined)?.level;
    const quality = typeof level === "string" ? level : undefined;
    const existing = byTarget.get(targetKey);
    if (!existing) {
      byTarget.set(targetKey, {
        targetKey,
        label: raceTargetLabel(targetKey, String(item.label ?? targetKey)),
        minMinutes: minutes,
        maxMinutes: minutes,
        models: 1,
        worstQuality: quality,
      });
      continue;
    }
    existing.minMinutes = Math.min(existing.minMinutes, minutes);
    existing.maxMinutes = Math.max(existing.maxMinutes, minutes);
    existing.models += 1;
    // Report the least confident of the methods rather than the first one.
    if (
      quality
      && QUALITY_ORDER.indexOf(quality) > QUALITY_ORDER.indexOf(existing.worstQuality ?? "good")
    ) {
      existing.worstQuality = quality;
    }
  }
  return [...byTarget.values()];
}

function ActivityList({ activities }: { activities?: ActivityListItem[] }) {
  return (
    <ul className="dashboard-list dashboard-activity-list">
      {(activities ?? []).map((activity) => (
        <li key={activity.id} className="dashboard-activity-card-item">
          <Link to={`/activities/${activity.id}`}>
            <div className="dashboard-activity-card-lead">
              <span className={`dashboard-activity-icon sport-${activity.sport}`} aria-hidden="true">
                {activity.sport === "running" ? "🏃" : activity.sport === "cycling" ? "🚴" : activity.sport === "swimming" ? "🏊" : "⚡"}
              </span>
              <div className="dashboard-activity-info">
                <strong>{activity.title ?? sportLabel(activity.sport)}</strong>
                <span>
                  {activity.date} · {activity.distance_m == null ? "—" : `${(activity.distance_m / 1000).toFixed(1)} km`} ·{" "}
                  {activity.load == null ? "負荷未知" : `負荷 ${Math.round(activity.load)}`}
                </span>
              </div>
            </div>
            <div className="dashboard-activity-card-metrics">
              <span className="dashboard-activity-stat">
                {activity.distance_m == null ? "—" : `${(activity.distance_m / 1000).toFixed(1)} km`}
              </span>
              <span className="dashboard-activity-substat">
                {activity.load == null ? "負荷未知" : `負荷 ${Math.round(activity.load)}`}
              </span>
            </div>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function PanelContent({ panel, activities }: { panel: DashboardPanel; activities?: ActivityListItem[] }) {
  if (!panel.data) return <EmptyState title="此面板等待資料維護" />;
  if (panel.id === "activity_browser") {
    const data = panel.data;
    return (
      <>
        <div className="dashboard-metrics">
          <Metric label="活動" value={numberValue(data, "count")} />
          <Metric label="距離" value={`${(Number(data.distance_m ?? 0) / 1000).toFixed(1)} km`} />
          <Metric label="時間" value={`${Math.round(Number(data.duration_s ?? 0) / 3600)} h`} />
          <Metric label="負荷" value={numberValue(data, "load")} />
        </div>
        <ActivityList activities={activities} />
      </>
    );
  }
  if (panel.id === "load") {
    const data = panel.data;
    const ctl = data.ctl ?? null;
    const atl = data.atl ?? null;
    return (
      <div className="dashboard-metrics">
        <Metric
          label="CTL"
          value={numberValue(data, "ctl")}
          context={peakContext(data.ctl_max, data.ctl_pct_all_time_max)}
        />
        <Metric
          label="ATL"
          value={numberValue(data, "atl")}
          context={peakContext(data.atl_max, data.atl_pct_all_time_max)}
        />
        <Metric
          label="TSB"
          value={numberValue(data, "tsb")}
          context={tsbWorking(ctl, atl, data.tsb_band)}
          tone={tsbTone(data.tsb_band)}
        />
        <Metric
          label="A:C"
          value={numberValue(data, "ac_ratio")}
          context={acRatioWorking(atl, ctl, data.ac_ratio_band)}
          tone={acRatioTone(data.ac_ratio_band)}
        />
      </div>
    );
  }
  if (panel.id === "performance") {
    const data = panel.data;
    return (
      <div className="dashboard-metrics">
        <Metric label="有效 VO₂max" value={numberValue(data.latest ?? {}, "effective_vo2max_shape")} />
        <Metric label="馬拉松狀態" value={numberValue(data.latest ?? {}, "marathon_shape")} />
        <span className="dashboard-note">所選日期範圍的表現曲線，可進入表現分析查看。</span>
      </div>
    );
  }
  if (panel.id === "recovery") {
    const data = panel.data;
    const light = data.status?.light ?? "unknown";
    if (light === "unknown" || data.status?.score == null) {
      const rawReasons = data.status?.missing_reasons;
      const reasons = Array.isArray(rawReasons)
        ? rawReasons.filter((reason): reason is string => typeof reason === "string")
        : [];
      return (
        <InsufficientData
          title="恢復資料不足"
          reasons={reasons}
          fallback="至少需要兩項當日生理資料，缺少的資料不會以 0 代替。"
        />
      );
    }
    return (
      <div className="dashboard-copy">
        <Status
          kind={recoveryStatusKind(light)}
          label={recoveryStatusLabel(light)}
          detail={String(data.date ?? "尚無今日 recovery snapshot")}
        />
      </div>
    );
  }
  if (panel.id === "prognosis") {
    const summaries = summarisePrognosis(panel.data.items ?? []).slice(0, 4);
    return summaries.length ? (
      <ul className="dashboard-list">
        {summaries.map((summary) => {
          const low = Math.round(summary.minMinutes);
          const high = Math.round(summary.maxMinutes);
          const spread = low === high ? `${low} 分` : `${low}–${high} 分`;
          return (
            <li key={summary.targetKey}>
              <strong>{summary.label}</strong>
              <span>
                {spread} · {qualityLabel(summary.worstQuality)}
                {summary.models > 1 && ` · ${summary.models} 種模型`}
              </span>
            </li>
          );
        })}
      </ul>
    ) : (
      <InsufficientData
        title="預測資料不足"
        reasons={[panel.data.quality?.reason ?? "no_run_bests"]}
      />
    );
  }
  if (panel.id === "training_plan") {
    const data = panel.data;
    return (
      <div className="dashboard-metrics">
        <Metric label="計畫課表" value={numberValue(data, "planned_count")} />
        <Metric label="目標負荷" value={numberValue(data, "target_load")} />
        <Metric label="目標時間" value={`${Math.round(Number(data.target_duration_s ?? 0) / 60)} min`} />
      </div>
    );
  }
  const last = panel.data.last as Record<string, unknown> | null | undefined;
  return (
    <div className="dashboard-copy">
      <Status
        kind={last?.status === "partial" ? "caution" : "positive"}
        label={syncStatusLabel(last?.status)}
        detail={last?.ended_at ? formatRelativeTime(String(last.ended_at)) : "本機資料來源"}
      />
    </div>
  );
}

function getCoachAdvice(
  tsbBand: string | null | undefined,
  acBand: string | null | undefined,
  recoveryLight: string | null | undefined,
  tsb: number | null | undefined,
): {
  headline: string;
  advice: string;
  tone: "positive" | "caution" | "danger" | "neutral";
  focusTag: string;
} {
  if (recoveryLight === "red" || tsbBand === "high_fatigue") {
    return {
      headline: "高疲勞警示，優先修復",
      advice: "當前生理恢復呈現警示燈號或體能處於高疲勞區。今日強烈建議進行動態伸展、滾筒放鬆或完全休息，避免額外高強度刺激。",
      tone: "danger",
      focusTag: "主動修復 / 減量",
    };
  }
  // Two different reasons to hold back, kept apart so the headline never blames
  // the load for a recovery reading while the A:C panel says "balanced".
  if (acBand === "elevated_load" || acBand === "high_load") {
    return {
      headline: "負荷迅速累積，注意節奏控制",
      advice: "短期訓練衝量上升較快。今日建議以 Z1–Z2 有氧耐力或技術節奏課表為主，並密切留意心率與自覺用力程度（RPE）。",
      tone: "caution",
      focusTag: "基礎耐力 / 觀察",
    };
  }
  if (recoveryLight === "yellow") {
    return {
      headline: "恢復指標需要留意",
      advice: "恢復燈號偏黃，部分生理指標尚未回到理想範圍。今日建議以 Z1–Z2 有氧耐力或技術節奏課表為主，並密切留意心率與自覺用力程度（RPE）。",
      tone: "caution",
      focusTag: "基礎耐力 / 觀察",
    };
  }
  if (recoveryLight === "green" && (tsbBand === "fresh" || tsbBand === "productive")) {
    return {
      headline: "體能與恢復俱佳，質量課表良機",
      advice: "夜間生理指標恢復充足且訓練處於良好適應區。今日非常適合執行計畫中的重點強度課表（如乳酸閾值間歇、長距離漸速或比賽配速跑）。",
      tone: "positive",
      focusTag: "重點質量訓練",
    };
  }
  if (tsb != null && tsb > 15) {
    return {
      headline: "體能新鮮充沛，可適度注入刺激",
      advice: "狀態指標偏向新鮮（TSB > 15），代表近期負荷較輕。可評估自身週期目標，按計畫逐步拉升有氧跑量或進行短衝刺激活。",
      tone: "neutral",
      focusTag: "適度刺激 / 激活",
    };
  }
  return {
    headline: "週期穩健推進中",
    advice: "各項指標呈現均衡常態。維持規律作息與訓練週期，穩固日常有氧基底與體能儲備。",
    tone: "neutral",
    focusTag: "穩態累積",
  };
}

function CoachGuidanceBanner({
  loadData,
  recoveryData,
}: {
  loadData?: Record<string, unknown>;
  recoveryData?: Record<string, unknown>;
}) {
  if (!loadData && !recoveryData) return null;
  const status = recoveryData?.status as Record<string, unknown> | undefined;
  const light = typeof status?.light === "string" ? status.light : undefined;
  const ctl = typeof loadData?.ctl === "number" ? loadData.ctl : undefined;
  const atl = typeof loadData?.atl === "number" ? loadData.atl : undefined;
  const tsb = typeof loadData?.tsb === "number" ? loadData.tsb : undefined;
  const tsbBand = typeof loadData?.tsb_band === "string" ? loadData.tsb_band : undefined;
  const acBand = typeof loadData?.ac_ratio_band === "string" ? loadData.ac_ratio_band : undefined;

  const advice = getCoachAdvice(tsbBand, acBand, light, tsb);

  return (
    <aside className={`coach-guidance-card tone-${advice.tone}`} aria-label="今日教練視角洞察">
      <div className="coach-guidance-header">
        <div className="coach-guidance-title-area">
          <span className="coach-guidance-badge">教練視角洞察</span>
          <h2 className="coach-guidance-headline">{advice.headline}</h2>
        </div>
        <span className={`ui-badge ui-badge-${advice.tone} coach-focus-tag`}>{advice.focusTag}</span>
      </div>
      <p className="coach-guidance-body">{advice.advice}</p>
      <div className="coach-guidance-footer">
        <div className="coach-guidance-metrics">
          {tsb != null && (
            <span className="coach-stat-item">
              <span className="coach-stat-label">TSB 狀態</span>
              <span className="coach-stat-value">{tsb.toFixed(1)} ({tsbBandLabel(tsbBand) ?? "中性"})</span>
            </span>
          )}
          {ctl != null && atl != null && (
            <span className="coach-stat-item">
              <span className="coach-stat-label">CTL / ATL</span>
              <span className="coach-stat-value">{ctl.toFixed(1)} / {atl.toFixed(1)}</span>
            </span>
          )}
        </div>
        <div className="coach-guidance-links">
          <Link to="/performance" className="coach-deep-link">表現與負荷趨勢 →</Link>
          <Link to="/recovery" className="coach-deep-link">恢復日誌與體感 →</Link>
        </div>
      </div>
    </aside>
  );
}

export function DashboardPage() {
  const asOf = useLocalDateKey();
  const weekStart = useWeekStart();
  const [period, setPeriod] = useState<SummaryPeriod>("rolling30");
  const { from, to } = summaryRange(period, asOf, weekStart);
  const panelQueries = useQueries({
    queries: API_PANELS.map(({ id }) => ({
      queryKey: ["dashboard", "panel", id, from, to],
      queryFn: ({ signal }: { signal: AbortSignal }) => getDashboardPanel(id, from, to, signal),
      retry: false,
    })),
  });
  const layoutQuery = useQuery({
    queryKey: ["dashboard", "layout"],
    queryFn: ({ signal }) => getDashboardLayout(signal),
    retry: false,
  });
  const activityResponse = panelQueries[0].data;
  const activities = useQuery({
    queryKey: ["dashboard", "activities", activityResponse?.from, activityResponse?.to],
    queryFn: ({ signal }) => listActivities({
      from: activityResponse?.from,
      to: activityResponse?.to,
      page: 1,
      page_size: 5,
    }, signal),
    enabled: panelQueries[0].isSuccess,
    retry: false,
  });
  const [layout, setLayout] = useState<DashboardPanelLayout[]>(defaultLayout);
  const [editing, setEditing] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const hydrated = useRef(false);
  const queryClient = useQueryClient();

  useEffect(() => {
    if (hydrated.current || layoutQuery.isPending) return;
    const saved = layoutQuery.data?.panels as DashboardPanelLayout[] | undefined;
    setLayout(saved?.length ? saved : defaultLayout());
    hydrated.current = true;
  }, [layoutQuery.data, layoutQuery.isPending]);

  useEffect(() => {
    if (!toast) return;
    const timeout = window.setTimeout(() => setToast(null), 5000);
    return () => window.clearTimeout(timeout);
  }, [toast]);

  const save = useMutation({
    mutationFn: putDashboardLayout,
    onSuccess: (next) => {
      queryClient.setQueryData(["dashboard", "layout"], next);
      setToast("面板配置已儲存");
    },
    onError: (error) => {
      setToast(mutationErrorMessage(error, "面板配置儲存失敗，已復原上一版配置"));
    },
  });
  const orderedPanels = useMemo(() => {
    const byId = new Map(layout.map((item) => [item.id, item]));
    return PANEL_DEFINITIONS
      .map((definition) => ({
        definition,
        query: definition.source === "api"
          ? panelQueries[API_PANELS.findIndex((panel) => panel.id === definition.id)]
          : undefined,
        // A panel added after this layout was saved is not in it. Falling back
        // to width 1 put a chart in a third of a row.
        layout: byId.get(definition.id) ?? {
          id: definition.id,
          visible: true,
          order: 99,
          width: definition.width ?? (1 as const),
        },
      }))
      .filter((item) => item.layout.visible)
      .sort((a, b) => a.layout.order - b.layout.order);
  }, [layout, panelQueries]);
  const firstResponse = panelQueries.find((query) => query.data)?.data;

  function updateLayout(next: DashboardPanelLayout[]) {
    const previous = layout;
    setLayout(next);
    save.mutate(next, { onError: () => setLayout(previous) });
  }

  function toggleVisible(id: string) {
    updateLayout(layout.map((item) => item.id === id ? { ...item, visible: !item.visible } : item));
  }

  function reorder(sourceId: string, targetId: string) {
    const next = [...layout].sort((a, b) => a.order - b.order);
    const sourceIndex = next.findIndex((item) => item.id === sourceId);
    const targetIndex = next.findIndex((item) => item.id === targetId);
    if (sourceIndex < 0 || targetIndex < 0) return;
    const [source] = next.splice(sourceIndex, 1);
    next.splice(targetIndex, 0, source);
    updateLayout(next.map((item, order) => ({ ...item, order })));
  }

  function movePanel(id: string, direction: -1 | 1) {
    const visible = orderedPanels.map(({ definition }) => definition.id);
    const index = visible.indexOf(id as DashboardPanelId | "weekly_volume");
    const target = index + direction;
    if (index < 0 || target < 0 || target >= visible.length) return;
    reorder(id, visible[target]);
  }

  const loadPanel = panelQueries[API_PANELS.findIndex((panel) => panel.id === "load")]?.data?.panel;
  const recoveryPanel = panelQueries[API_PANELS.findIndex((panel) => panel.id === "recovery")]?.data?.panel;

  return (
    <div className="page-content dashboard-page">
      <header className="page-heading">
        <div>
          <p className="eyebrow">訓練總覽</p>
          <h1>儀表板</h1>
          <p>{firstResponse ? `${firstResponse.from} — ${firstResponse.to}` : `截至 ${asOf}`}</p>
        </div>
        <div className="page-heading-actions">
          <div className="summary-period" role="group" aria-label="摘要期間">
            {SUMMARY_PERIODS.map(({ id, label }) => (
              <Button
                key={id}
                variant={id === period ? "primary" : "ghost"}
                aria-pressed={id === period}
                onClick={() => setPeriod(id)}
              >
                {label}
              </Button>
            ))}
          </div>
          <Button variant="secondary" onClick={() => setEditing((value) => !value)}>
            {editing ? "完成編輯" : "編輯面板"}
          </Button>
        </div>
      </header>
      {firstResponse && <AnalysisMaintenanceState analysis={firstResponse.analysis} />}
      {layoutQuery.isError && (
        <ErrorState
          title="儀表板配置暫時無法載入"
          detail="目前使用預設配置；各資料面板仍可獨立使用。"
          onRetry={() => void layoutQuery.refetch()}
        />
      )}
      {toast && (
        <div className="toast dashboard-toast" role="status" aria-live="polite">
          <span>{toast}</span>
          <Button variant="ghost" aria-label="關閉通知" onClick={() => setToast(null)}>×</Button>
        </div>
      )}
      {editing && (
        <Card className="panel-editor">
          <strong>面板顯示</strong>
          <div>
            {PANEL_DEFINITIONS.map((panel) => (
              <label key={panel.id}>
                <input
                  type="checkbox"
                  checked={layout.find((item) => item.id === panel.id)?.visible ?? true}
                  onChange={() => toggleVisible(panel.id)}
                />{" "}
                {panel.title}
              </label>
            ))}
          </div>
          <small>拖曳面板卡片可調整順序；設定會寫入本機 preference。</small>
        </Card>
      )}
      <CoachGuidanceBanner
        loadData={loadPanel?.data as Record<string, unknown> | undefined}
        recoveryData={recoveryPanel?.data as Record<string, unknown> | undefined}
      />
      <section className="dashboard-grid" aria-label="儀表板面板">
        {orderedPanels.map(({ definition, query, layout: panelLayout }, index) => {
          const panel = query?.data?.panel;
          const title = panel?.title ?? definition.title;
          const local = definition.source === "local";
          const activityListFailed = definition.id === "activity_browser" && activities.isError;
          return (
            <Card
              key={definition.id}
              className={`dashboard-panel width-${panelLayout.width}`}
              draggable={editing}
              onDragStart={(event) => event.dataTransfer.setData("text/plain", definition.id)}
              onDragOver={(event) => editing && event.preventDefault()}
              onDrop={(event) => {
                event.preventDefault();
                const source = event.dataTransfer.getData("text/plain");
                if (source) reorder(source, definition.id);
              }}
            >
              <header>
                <div>
                  {(() => {
                    const state = local
                      ? null
                      : panelStatusLabel(panel?.status ?? (query?.isPending ? "loading" : "error"));
                    return state ? <p className="eyebrow">{state}</p> : null;
                  })()}
                  <h2>{title}</h2>
                </div>
                <div className="dashboard-panel-actions">
                  {editing && (
                    <>
                      <Button
                        variant="ghost"
                        aria-label={`上移面板 ${title}`}
                        disabled={index === 0}
                        onClick={() => movePanel(definition.id, -1)}
                      >
                        ↑
                      </Button>
                      <Button
                        variant="ghost"
                        aria-label={`下移面板 ${title}`}
                        disabled={index === orderedPanels.length - 1}
                        onClick={() => movePanel(definition.id, 1)}
                      >
                        ↓
                      </Button>
                    </>
                  )}
                  {panel?.status === "maintenance" && (
                    <Status
                      kind="caution"
                      label="需要維護"
                      detail={
                        reasonRemedy(panel.reason)
                        ?? reasonLabel(panel.reason)
                        ?? "分析快照需要重建"
                      }
                    />
                  )}
                </div>
              </header>
              {local && definition.id === "weekly_volume" && <WeeklyVolumePanel />}
              {!local && query?.isPending && <Skeleton height="96px" />}
              {!local && query?.isError && (
                <ErrorState
                  title={`${title} 載入失敗`}
                  detail={mutationErrorMessage(query.error, "無法連線到本機 API")}
                  onRetry={() => void query.refetch()}
                />
              )}
              {panel && definition.id === "activity_browser" && activities.isPending && <Skeleton height="72px" />}
              {panel && activityListFailed && (
                <ErrorState
                  title="近期活動載入失敗"
                  onRetry={() => void activities.refetch()}
                />
              )}
              {panel && !activityListFailed && !(definition.id === "activity_browser" && activities.isPending) && (
                <PanelContent
                  panel={panel}
                  activities={definition.id === "activity_browser" ? activities.data?.items : undefined}
                />
              )}
              {definition.id === "activity_browser" && <Link to="/activities">開啟活動列表 →</Link>}
              {definition.id === "performance" && <Link to="/performance">查看表現分析 →</Link>}
            </Card>
          );
        })}
      </section>
      {!orderedPanels.length && <EmptyState title="所有儀表板面板皆已隱藏" />}
    </div>
  );
}
