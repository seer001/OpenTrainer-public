import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useMemo, useState } from "react";

import {
  activatePlanningPlan,
  archivePlanningPlan,
  confirmPlanningMatch,
  deletePlanningDraft,
  getPlanningAdaptation,
  getPlanningAdherence,
  getPlanningCalendar,
  getPlanningFeasibility,
  getPlanningHistory,
  getPlanningMenu,
  getPlanningPlan,
  getPlanningPlans,
  getPlanningReadiness,
  mutationErrorMessage,
  previewPlanningPlan,
  savePlanningDraft,
  acceptPlanningAdaptation,
  clearPlanningAdaptation,
  getInjuryStatus,
  reportInjury,
  type InjuryReport,
  type PlanningAdaptationResponse,
  type PlanningDraftRequest,
  type PlanningPreviewResponse,
} from "../../api/client";
import {
  abilityLabel,
  phaseLabel,
  qualityLabel,
  reasonLabel,
  sportLabel,
  workoutLabel,
} from "../../utils/labels";
import { PeriodNavigator, usePeriodRange } from "../data-browser/PeriodNavigator";
import { RoutineCard } from "./RoutinePanel";
import { Button, Card, EmptyState, ErrorState, Metric, Skeleton, Status } from "../ui";

const EVENTS: Record<PlanningDraftRequest["discipline"], Array<{ value: string; label: string }>> = {
  road_run: [
    { value: "3k", label: "3 公里" },
    { value: "5k", label: "5 公里" },
    { value: "10k", label: "10 公里" },
    { value: "hm", label: "半程馬拉松" },
    { value: "marathon", label: "馬拉松" },
  ],
  trail: [
    { value: "trail_short", label: "短距離越野" },
    { value: "trail_long", label: "長距離越野" },
  ],
  cycling: [
    { value: "ftp", label: "FTP／計時" },
    { value: "long", label: "長距離耐力" },
    { value: "criterium", label: "繞圈賽" },
    { value: "climb", label: "爬坡" },
  ],
};

const PLAN_STATUS_LABEL = { draft: "草稿", active: "使用中", archived: "已封存" } as const;
const READINESS_LABEL = { green: "狀態良好", amber: "需要留意", red: "優先恢復", unknown: "資料不足" } as const;
const COMPONENT_LABEL: Record<string, string> = {
  hrv: "HRV",
  sleep: "睡眠",
  rhr: "靜息心率",
  resting_hr: "靜息心率",
  training_load: "訓練負荷",
  // The readiness endpoint also contributes these two; without them the panel
  // printed the raw API keys beside the translated ones.
  body_battery: "身體電量",
  tsb: "訓練壓力平衡",
};

function eventLabel(
  discipline: PlanningDraftRequest["discipline"] | string | null | undefined,
  eventType: string | null | undefined,
): string {
  if (!eventType) return "未命名";
  if (discipline === "road_run" || discipline === "trail" || discipline === "cycling") {
    return EVENTS[discipline].find((event) => event.value === eventType)?.label ?? eventType;
  }
  return eventType;
}

function localIsoDate(offsetDays = 0): string {
  const value = new Date();
  value.setDate(value.getDate() + offsetDays);
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function readinessKind(band: "green" | "amber" | "red" | "unknown") {
  if (band === "green") return "positive";
  if (band === "amber") return "caution";
  if (band === "red") return "danger";
  return "unknown";
}

function targetLabel(discipline: PlanningDraftRequest["discipline"], eventType: string): string {
  if (discipline !== "cycling") return "目標完賽時間（HH:MM:SS）";
  if (eventType === "climb") return "目標 W/kg";
  if (eventType === "long") return "目標距離（公里）";
  return "目標功率（W）";
}

function parseTargetValue(
  discipline: PlanningDraftRequest["discipline"],
  raw: string,
): number | null {
  const value = raw.trim();
  if (!value) return null;
  if (discipline === "cycling") {
    const parsed = Number(value);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  }
  const parts = value.split(":").map(Number);
  if (
    (parts.length !== 2 && parts.length !== 3)
    || parts.some((part) => !Number.isInteger(part) || part < 0)
  ) return null;
  const [hours, minutes, seconds] =
    parts.length === 3 ? parts : [0, parts[0], parts[1]];
  if (minutes >= 60 || seconds >= 60) return null;
  const total = hours * 3600 + minutes * 60 + seconds;
  return total > 0 ? total : null;
}

function formatPercent(value: number | null | undefined): string {
  return value == null ? "—" : `${Math.round(value * 100)}%`;
}

/** A training load, as a whole number.
 *
 * Target loads arrive as the raw product of a generator's arithmetic, so a
 * prescribed 76 can reach the client as 76.05000000000001. Every load shown to
 * a person goes through here, so a new call site cannot reintroduce that by
 * forgetting to round.
 */
function loadValue(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "—" : String(Math.round(value));
}


/** The verdict, and — the part that matters — how well founded it is. */
function WeekVerdict({ week }: { week: NonNullable<PlanningAdaptationResponse["week"]> }) {
  const CONFIDENCE: Record<string, { label: string; kind: "positive" | "caution" | "unknown" }> = {
    supported: { label: "有證據支持的標記", kind: "positive" },
    unsupported: { label: "僅依恢復指標連續低落——證據支持度較弱", kind: "caution" },
    unavailable: { label: "沒有可用的過度努力標記", kind: "unknown" },
  };
  const confidence = CONFIDENCE[week.confidence] ?? CONFIDENCE.unavailable;
  const signals = week.signals ?? [];
  const missing = week.missing_markers ?? [];
  return (
    <div className="planning-week-verdict">
      <Status
        kind={week.verdict === "recovery_week" ? "caution" : "positive"}
        label={week.verdict === "recovery_week" ? "本週建議降為恢復週" : "本週維持原計畫"}
        detail={confidence.label}
      />
      {signals.length > 0 && (
        <p className="planning-note">
          依據：{signals.map((signal) => reasonLabel(signal) ?? signal).join("、")}
        </p>
      )}
      {missing.length > 0 && (
        <p className="planning-note planning-missing">
          <strong>算不出來的標記：</strong>
          {missing.map((marker) => markerLabel(marker)).join("、")}
          ——這些是研究支持的過度努力指標，本系統目前沒有它們的資料。
        </p>
      )}
    </div>
  );
}

const MARKER_LABELS: Record<string, string> = {
  efficiency_factor: "效率因子",
  hr_recovery: "心率恢復",
  rpe: "自覺強度",
  mood: "情緒／疲勞量表",
  power_output: "功率輸出",
};

function markerLabel(marker: string): string {
  return MARKER_LABELS[marker] ?? marker;
}

/** Today's adjustment against the days after it. The shape is the point: the
 *  effect fades, so a bad night does not rewrite next week. */
function ModulationCurve({ modulations }: { modulations: PlanningAdaptationResponse["modulations"] }) {
  if (!modulations || modulations.length === 0) return null;
  const shown = modulations.slice(0, 8);
  return (
    <div className="planning-modulations">
      <p className="planning-note">調整幅度隨天數遞減（今天影響最大）</p>
      <ul>
        {shown.map((item) => {
          const percent = Math.round((item.scale - 1) * 100);
          return (
            <li key={item.date}>
              <span>{item.days_ahead === 0 ? "今天" : `+${item.days_ahead} 天`}</span>
              <span className="planning-modulation-bar">
                <i
                  className={percent < 0 ? "down" : "up"}
                  style={{ width: `${Math.min(40, Math.abs(percent) * 2)}%` }}
                />
              </span>
              <span className="planning-modulation-value">
                {percent === 0 ? "—" : `${percent > 0 ? "+" : ""}${percent}%`}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function AdaptationActions({
  planId,
  changes,
  accepted,
}: {
  planId: number | null;
  changes: number;
  accepted: number;
}) {
  const queryClient = useQueryClient();
  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["planning", "adaptation"] });
    void queryClient.invalidateQueries({ queryKey: ["planning", "menu"] });
  };
  const accept = useMutation({
    mutationFn: () => acceptPlanningAdaptation(planId as number),
    onSuccess: invalidate,
  });
  const clear = useMutation({
    mutationFn: () => clearPlanningAdaptation(planId as number),
    onSuccess: invalidate,
  });
  if (planId == null) return null;
  return (
    <div className="planning-adaptation-actions">
      <Button
        onClick={() => accept.mutate()}
        disabled={changes === 0 || accept.isPending}
      >
        {accept.isPending ? "套用中…" : `套用調整（${changes} 天）`}
      </Button>
      {accepted > 0 && (
        <Button
          variant="ghost"
          onClick={() => clear.mutate()}
          disabled={clear.isPending}
        >
          {clear.isPending ? "還原中…" : `還原原計畫（已套用 ${accepted} 天）`}
        </Button>
      )}
      <p className="planning-note">
        套用之前，這裡的預覽會跟著你的狀態每天變動。套用後課表固定，隨時可以還原。
      </p>
    </div>
  );
}


const INJURY_STATES: Array<{ value: "none" | "niggle" | "acute" | "returning"; label: string; help: string }> = [
  { value: "none", label: "沒有問題", help: "課表照原計畫排" },
  { value: "niggle", label: "有點不對勁", help: "保留訓練量，拿掉高強度" },
  { value: "acute", label: "急性傷病", help: "暫停主項；除骨應力外提供交叉訓練替代" },
  { value: "returning", label: "回歸中", help: "分階段回復，強度比量晚回來" },
];

const TISSUES: Array<{ value: string; label: string }> = [
  { value: "", label: "未指定" },
  { value: "muscle", label: "肌肉" },
  { value: "tendon", label: "肌腱" },
  { value: "joint", label: "關節" },
  { value: "bone_stress", label: "骨應力（疑似）" },
  { value: "other", label: "其他" },
];

/** Reporting an injury, and what the scheduler will refuse once it is reported.
 *  The constraint has existed for a while; nothing in the product could reach it. */
function InjuryPanel({ planId }: { planId: number | null }) {
  const queryClient = useQueryClient();
  const [state, setState] = useState<InjuryReport["state"]>("none");
  const [tissue, setTissue] = useState("");
  const [site, setSite] = useState("");

  const status = useQuery({
    queryKey: ["planning", "injury", planId],
    queryFn: ({ signal }) => getInjuryStatus(planId, signal),
    retry: false,
  });
  const report = useMutation({
    mutationFn: () =>
      reportInjury({
        state,
        plan_id: planId,
        tissue: (tissue || null) as InjuryReport["tissue"],
        site: site || null,
        stage: 0,
      }),
    onSuccess: (next) => {
      // The response IS the new status, so use it rather than refetching what
      // was just sent.
      queryClient.setQueryData(["planning", "injury", planId], next);
      void queryClient.invalidateQueries({ queryKey: ["planning", "adaptation"] });
      void queryClient.invalidateQueries({ queryKey: ["planning", "menu"] });
    },
  });

  const constraint = status.data?.constraint;
  const current = status.data?.current;
  return (
    <Card>
      <h2>傷病狀態</h2>
      {status.isPending && <Skeleton height="4rem" />}
      {status.isError && <Status kind="unknown" label="傷病狀態無法取得" />}
      {constraint && (
        <>
          {current && current.state !== "none" ? (
            <Status
              kind={constraint.clinical_referral ? "danger" : "caution"}
              label={INJURY_STATES.find((item) => item.value === current.state)?.label ?? current.state}
              detail={
                constraint.suspend_primary_sport
                  ? constraint.offload_sport
                    ? "已暫停主項，改以交叉訓練維持有氧"
                    : "已暫停所有排課"
                  : `強度上限：${constraint.max_zone.toUpperCase()}`
              }
            />
          ) : (
            <Status kind="positive" label="目前沒有回報傷病" detail="課表照原計畫排" />
          )}
          {constraint.clinical_referral && (
            <p className="planning-note planning-missing">
              本系統不做診斷，只會停止把課排到傷處上。請由臨床人員評估。
              {(constraint.reasons ?? []).includes("screen_energy_availability") &&
                "疑似骨應力損傷時，同時建議做相對能量不足（REDs）篩檢。"}
            </p>
          )}
        </>
      )}

      <div className="planning-injury-form">
        <label>
          目前狀態
          <select value={state} onChange={(event) => setState(event.target.value as InjuryReport["state"])}>
            {INJURY_STATES.map((item) => (
              <option key={item.value} value={item.value}>{item.label}</option>
            ))}
          </select>
        </label>
        {state !== "none" && (
          <>
            <label>
              組織
              <select value={tissue} onChange={(event) => setTissue(event.target.value)}>
                {TISSUES.map((item) => (
                  <option key={item.value} value={item.value}>{item.label}</option>
                ))}
              </select>
            </label>
            <label>
              部位
              <input value={site} placeholder="例如：左小腿" onChange={(event) => setSite(event.target.value)} maxLength={80} />
            </label>
          </>
        )}
        <Button onClick={() => report.mutate()} disabled={report.isPending}>
          {report.isPending ? "回報中…" : "回報"}
        </Button>
        <p className="planning-note">
          {INJURY_STATES.find((item) => item.value === state)?.help}
        </p>
      </div>
    </Card>
  );
}

export function PlanningPage() {
  const { range } = usePeriodRange();
  const queryClient = useQueryClient();
  const [selectedPlanId, setSelectedPlanId] = useState<number | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [preview, setPreview] = useState<PlanningPreviewResponse | null>(null);
  const [discipline, setDiscipline] = useState<PlanningDraftRequest["discipline"]>("road_run");
  const [eventType, setEventType] = useState("10k");
  const [startDate, setStartDate] = useState(localIsoDate());
  const [raceDate, setRaceDate] = useState(localIsoDate(112));
  const [weeklyHours, setWeeklyHours] = useState(6);
  const [mode, setMode] = useState<PlanningDraftRequest["periodization_mode"]>("hybrid");
  const [targetValue, setTargetValue] = useState("");
  const [bRaces, setBRaces] = useState("");

  const plans = useQuery({
    queryKey: ["planning", "plans"],
    queryFn: ({ signal }) => getPlanningPlans(signal),
    retry: false,
  });
  const effectivePlanId = selectedPlanId ?? plans.data?.active_plan_id ?? null;

  const explicitPreviewPlanId =
    selectedPlanId != null && selectedPlanId !== plans.data?.active_plan_id
      ? selectedPlanId
      : undefined;
  const calendar = useQuery({
    queryKey: ["planning", "calendar", range.from, range.to, explicitPreviewPlanId],
    queryFn: ({ signal }) =>
      getPlanningCalendar(range.from, range.to, signal, explicitPreviewPlanId),
    retry: false,
  });
  const detail = useQuery({
    queryKey: ["planning", "plan", effectivePlanId],
    queryFn: ({ signal }) => getPlanningPlan(effectivePlanId!, signal),
    enabled: effectivePlanId != null,
    retry: false,
  });
  const readiness = useQuery({
    queryKey: ["planning", "readiness"],
    queryFn: ({ signal }) => getPlanningReadiness(undefined, signal),
    retry: false,
  });
  const menu = useQuery({
    queryKey: ["planning", "menu", effectivePlanId],
    queryFn: ({ signal }) => getPlanningMenu(effectivePlanId!, undefined, 14, signal),
    enabled: effectivePlanId != null,
    retry: false,
  });
  const feasibility = useQuery({
    queryKey: ["planning", "feasibility", effectivePlanId],
    queryFn: ({ signal }) => getPlanningFeasibility(effectivePlanId!, undefined, signal),
    enabled: effectivePlanId != null,
    retry: false,
  });
  const adaptation = useQuery({
    queryKey: ["planning", "adaptation", effectivePlanId],
    queryFn: ({ signal }) => getPlanningAdaptation(effectivePlanId!, undefined, 14, signal),
    enabled: effectivePlanId != null,
    retry: false,
  });
  const adherence = useQuery({
    queryKey: ["planning", "adherence", effectivePlanId],
    queryFn: ({ signal }) => getPlanningAdherence(effectivePlanId!, undefined, signal),
    enabled: effectivePlanId != null,
    retry: false,
  });
  const history = useQuery({
    queryKey: ["planning", "history", effectivePlanId],
    queryFn: ({ signal }) => getPlanningHistory(effectivePlanId!, signal),
    enabled: effectivePlanId != null,
    retry: false,
  });

  const invalidatePlanning = () => {
    void queryClient.invalidateQueries({ queryKey: ["planning"] });
  };
  const lifecycle = useMutation({
    mutationFn: async ({ action, planId }: { action: "activate" | "archive" | "delete"; planId: number }) => {
      if (action === "activate") return activatePlanningPlan(planId);
      if (action === "archive") return archivePlanningPlan(planId);
      return deletePlanningDraft(planId);
    },
    onSuccess: (result) => {
      setMessage(result.status === "deleted" ? "草稿已刪除" : `計畫已更新為「${PLAN_STATUS_LABEL[result.status]}」`);
      if (result.status === "deleted") setSelectedPlanId(null);
      invalidatePlanning();
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "計畫狀態更新失敗")),
  });
  const confirm = useMutation({
    mutationFn: ({ workoutId, activityId, confirmed }: { workoutId: number; activityId: number; confirmed: boolean }) =>
      confirmPlanningMatch(workoutId, activityId, confirmed),
    onSuccess: (_result, variables) => {
      setMessage(variables.confirmed ? "活動配對已確認" : "活動配對已取消");
      invalidatePlanning();
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "活動配對更新失敗")),
  });
  const previewMutation = useMutation({
    mutationFn: (payload: PlanningDraftRequest) => previewPlanningPlan(payload, payload.start_date),
    onSuccess: (result) => {
      setPreview(result);
      setMessage("預覽已由 Python 分析核心產生，尚未寫入資料庫");
    },
    onError: (error) => {
      setPreview(null);
      setMessage(mutationErrorMessage(error, "無法產生計畫預覽"));
    },
  });
  const saveDraft = useMutation({
    mutationFn: savePlanningDraft,
    onSuccess: (result) => {
      setMessage(`草稿 #${result.plan_id} 已儲存`);
      setSelectedPlanId(result.plan_id);
      setPreview(null);
      setShowCreate(false);
      invalidatePlanning();
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "草稿儲存失敗")),
  });

  const draftPayload = useMemo<PlanningDraftRequest>(() => {
    return {
      discipline,
      event_type: eventType,
      start_date: startDate,
      race_date: raceDate,
      weekly_hours: weeklyHours,
      periodization_mode: mode,
      target_value: parseTargetValue(discipline, targetValue),
      b_races: bRaces.split(",").map((value) => value.trim()).filter(Boolean),
    };
  }, [bRaces, discipline, eventType, mode, raceDate, startDate, targetValue, weeklyHours]);

  const submitPreview = (event: FormEvent) => {
    event.preventDefault();
    previewMutation.mutate(draftPayload);
  };

  if (calendar.isPending || plans.isPending) {
    return <div className="page-content"><Skeleton width="240px" height="3rem" /><Skeleton height="220px" /></div>;
  }
  if (calendar.isError || plans.isError) {
    return <div className="page-content"><ErrorState title="訓練計畫無法載入" detail="請確認本機訓練計畫 API 狀態。" /></div>;
  }

  const selectedSummary = plans.data.items.find((plan) => plan.id === effectivePlanId);
  const plannedCount = calendar.data.days.reduce((total, day) => total + day.planned.length, 0);
  const confirmedCount = calendar.data.days.reduce(
    (total, day) => total + day.matches.filter((match) => match.confirmed).length,
    0,
  );

  return (
    <div className="page-content planning-page">
      <header className="page-heading planning-heading">
        <div>
          <p className="eyebrow">訓練計畫核心</p>
          <h1>訓練計畫</h1>
          <p>預覽、啟用與動態調整均沿用 Python 分析核心；草稿不會混入目前訓練統計。</p>
        </div>
        <Button onClick={() => setShowCreate((value) => !value)}>
          {showCreate ? "關閉建立表單" : "建立新目標"}
        </Button>
      </header>

      {message && (
        <div className="toast" role={lifecycle.isError || previewMutation.isError || saveDraft.isError ? "alert" : "status"} aria-live="polite">
          {message}
          <button type="button" aria-label="關閉通知" onClick={() => setMessage(null)}>×</button>
        </div>
      )}

      <Card className="planning-plan-bar">
        <label>
          檢視計畫
          <select
            value={effectivePlanId ?? ""}
            onChange={(event) => setSelectedPlanId(event.target.value ? Number(event.target.value) : null)}
          >
            <option value="">目前沒有使用中的計畫</option>
            {plans.data.items.map((plan) => (
              <option key={plan.id} value={plan.id}>
                #{plan.id} · {eventLabel(plan.discipline, plan.event_type)} · {PLAN_STATUS_LABEL[plan.status]} · {plan.race_date}
              </option>
            ))}
          </select>
        </label>
        {selectedSummary && (
          <div className="planning-lifecycle-actions">
            <Status
              kind={selectedSummary.status === "active" ? "positive" : selectedSummary.status === "draft" ? "caution" : "unknown"}
              label={PLAN_STATUS_LABEL[selectedSummary.status]}
              detail={`${selectedSummary.discipline ? sportLabel(selectedSummary.discipline) : "未指定項目"} · ${selectedSummary.race_date}`}
            />
            {selectedSummary.status !== "active" && (
              <Button disabled={lifecycle.isPending} onClick={() => lifecycle.mutate({ action: "activate", planId: selectedSummary.id })}>
                啟用計畫
              </Button>
            )}
            {selectedSummary.status !== "archived" && (
              <Button variant="secondary" disabled={lifecycle.isPending} onClick={() => {
                if (window.confirm("封存後仍保留完整歷史。要繼續嗎？")) {
                  lifecycle.mutate({ action: "archive", planId: selectedSummary.id });
                }
              }}>
                封存
              </Button>
            )}
            {selectedSummary.status === "draft" && (
              <Button variant="ghost" disabled={lifecycle.isPending} onClick={() => {
                if (window.confirm("確定永久刪除這份草稿？")) {
                  lifecycle.mutate({ action: "delete", planId: selectedSummary.id });
                }
              }}>
                刪除草稿
              </Button>
            )}
          </div>
        )}
      </Card>

      {showCreate && (
        <Card className="planning-builder">
          <div>
            <p className="eyebrow">目標與預覽</p>
            <h2>建立目標</h2>
            <p className="muted">先預覽完整階段與 14 天課表，再決定是否儲存為草稿。</p>
          </div>
          <form className="planning-form" onSubmit={submitPreview}>
            <label>
              項目
              <select value={discipline} onChange={(event) => {
                const next = event.target.value as PlanningDraftRequest["discipline"];
                setDiscipline(next);
                setEventType(EVENTS[next][0].value);
                setPreview(null);
              }}>
                <option value="road_run">公路跑步</option>
                <option value="trail">越野跑</option>
                <option value="cycling">自行車</option>
              </select>
            </label>
            <label>
              賽事
              <select value={eventType} onChange={(event) => { setEventType(event.target.value); setPreview(null); }}>
                {EVENTS[discipline].map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
            </label>
            <label>
              開始日
              <input type="date" required value={startDate} onChange={(event) => { setStartDate(event.target.value); setPreview(null); }} />
            </label>
            <label>
              A 賽日期
              <input type="date" required min={startDate} value={raceDate} onChange={(event) => { setRaceDate(event.target.value); setPreview(null); }} />
            </label>
            <label>
              每週可訓練時數
              <input type="number" min="3" max="20" step="0.5" value={weeklyHours} onChange={(event) => { setWeeklyHours(Number(event.target.value)); setPreview(null); }} />
            </label>
            <label>
              週期模式
              <select value={mode} onChange={(event) => { setMode(event.target.value as PlanningDraftRequest["periodization_mode"]); setPreview(null); }}>
                <option value="hybrid">混合（推薦）</option>
                <option value="traditional">傳統</option>
                <option value="block">區塊</option>
              </select>
            </label>
            <label>
              {targetLabel(discipline, eventType)}
              <input
                type={discipline === "cycling" ? "number" : "text"}
                min={discipline === "cycling" ? "0" : undefined}
                step={discipline === "cycling" ? "any" : undefined}
                placeholder={discipline === "cycling" ? undefined : "00:50:00"}
                pattern={discipline === "cycling" ? undefined : "(?:\\d+:)?[0-5]?\\d:[0-5]\\d"}
                value={targetValue}
                onChange={(event) => { setTargetValue(event.target.value); setPreview(null); }}
              />
            </label>
            <label>
              B 賽日期（逗號分隔）
              <input type="text" placeholder="2026-09-20, 2026-10-04" value={bRaces} onChange={(event) => { setBRaces(event.target.value); setPreview(null); }} />
            </label>
            <div className="planning-form-actions">
              <Button type="submit" disabled={previewMutation.isPending}>
                {previewMutation.isPending ? "計算中…" : "產生預覽"}
              </Button>
              <Button type="button" variant="secondary" disabled={!preview || saveDraft.isPending} onClick={() => saveDraft.mutate(draftPayload)}>
                儲存草稿
              </Button>
            </div>
          </form>
          {preview && (
            <div className="planning-preview" aria-label="計畫預覽">
              <div className="detail-summary">
                <Metric label="階段" value={preview.phases.length} />
                <Metric label="課表日" value={preview.workouts.length} />
                <Metric label="目標信心" value={preview.feasibility.confidence == null ? "—" : `${preview.feasibility.confidence}/100`} />
                <Metric label="準備狀態" value={READINESS_LABEL[preview.readiness.band]} />
              </div>
              {preview.warnings.length > 0 && <Status kind="caution" label="計畫警示" detail={preview.warnings.map((warning) => reasonLabel(warning) ?? warning).join("；")} />}
              <div className="planning-phase-strip">
                {preview.phases.map((phase) => (
                  <div key={`${phase.phase_index}-${phase.start_date}`}>
                    <strong>{phaseLabel(phase.phase_type)}</strong>
                    <span>{phase.start_date} → {phase.end_date}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Card>
      )}

      <section className="detail-summary">
        <Metric label="期間課表" value={plannedCount} />
        <Metric label="全部計畫" value={plans.data.total} />
        <Metric label="已確認配對" value={confirmedCount} />
        <Metric label="目前計畫" value={plans.data.active_plan_id == null ? "無" : `#${plans.data.active_plan_id}`} />
      </section>

      <section className="planning-insights">
        <Card>
          <h2>今日準備狀態</h2>
          {readiness.isPending && <Skeleton height="4rem" />}
          {readiness.isError && <Status kind="unknown" label="準備資料無法取得" />}
          {readiness.data && (
            <>
              <Status kind={readinessKind(readiness.data.band)} label={READINESS_LABEL[readiness.data.band]} detail={reasonLabel(readiness.data.reason)} />
              <p className="muted">
                {Object.entries(readiness.data.components).map(([key, value]) => `${COMPONENT_LABEL[key] ?? key} ${value.toFixed(2)}`).join(" · ") || "至少需要兩個新鮮生理組件"}
              </p>
            </>
          )}
        </Card>
        <Card>
          <h2>目標可行性</h2>
          {!effectivePlanId && <EmptyState title="請先選擇計畫" />}
          {feasibility.isPending && <Skeleton height="4rem" />}
          {feasibility.isError && <Status kind="unknown" label="可行性資料無法取得" />}
          {feasibility.data && (
            feasibility.data.state === "current"
              ? <><Metric label="信心" value={`${feasibility.data.confidence ?? 0}/100`} /><p className="muted">{qualityLabel(feasibility.data.band)} · {reasonLabel(feasibility.data.note) ?? feasibility.data.note}</p></>
              : <Status kind="unknown" label={feasibility.data.state === "not_requested" ? "尚未設定量化目標" : "資料不足"} detail={reasonLabel(feasibility.data.reason)} />
          )}
        </Card>
        <Card>
          <h2>目前階段</h2>
          {!effectivePlanId && <EmptyState title="請先選擇計畫" />}
          {menu.isPending && <Skeleton height="4rem" />}
          {menu.data?.current_phase
            ? <><Status kind="positive" label={phaseLabel(menu.data.current_phase.phase_type)} detail={abilityLabel(menu.data.current_phase.ability_focus)} /><p className="muted">{menu.data.current_phase.start_date} → {menu.data.current_phase.end_date}</p></>
            : effectivePlanId && !menu.isPending && <Status kind="unknown" label="目前不在任何訓練階段" />}
        </Card>
      </section>

      {!effectivePlanId && <RoutineCard />}

      {effectivePlanId && <Card>
        <header className="planning-section-heading">
          <div><p className="eyebrow">即將進行</p><h2>未來 14 天課表</h2></div>
          {selectedSummary && <span className="muted">#{selectedSummary.id} · {PLAN_STATUS_LABEL[selectedSummary.status]}</span>}
        </header>
        {menu.isError && <ErrorState title="課表無法載入" detail="請稍後重試。" />}
        {menu.data && menu.data.items.length === 0 && <EmptyState title="未來 14 天沒有課表" />}
        {menu.data && menu.data.items.length > 0 && (
          // Focusable because it genuinely scrolls: its rows have a 620px
          // minimum, and a keyboard user with no pointer has no other way to
          // reach the columns past the fold. Before the page-width fix this
          // container overflowed and was clipped, so nobody could reach them.
          <div aria-label="未來 14 天課表" className="planning-menu-table" role="region" tabIndex={0}>
            {menu.data.items.map((workout) => (
              <div key={`${workout.workout_id ?? "preview"}-${workout.date}`}>
                <time>{workout.date}</time>
                <strong>{workoutLabel(workout.workout_type)}</strong>
                <span>{sportLabel(workout.sport)}</span>
                <span>負荷 {loadValue(workout.target_load)}</span>
                <span>{workout.target_duration_s == null ? "—" : `${Math.round(workout.target_duration_s / 60)} 分`}</span>
              </div>
            ))}
          </div>
        )}
      </Card>}

      <section className="planning-insights planning-analysis-grid">
        <InjuryPanel planId={effectivePlanId} />
        <Card>
          <h2>動態調整預覽</h2>
          {!effectivePlanId && <EmptyState title="請先選擇計畫" />}
          {adaptation.isPending && <Skeleton height="6rem" />}
          {adaptation.isError && <Status kind="unknown" label="調整預覽無法取得" />}
          {adaptation.data?.state === "missing" && <Status kind="unknown" label="不進行推測性調整" detail={reasonLabel(adaptation.data.reason)} />}
          {adaptation.data?.state === "current" && (
            <>
              <Status kind={adaptation.data.macro_preserved ? "positive" : "danger"} label={adaptation.data.macro_preserved ? "大週期保持不變" : "大週期檢查失敗"} detail={reasonLabel(adaptation.data.rationale)} />
              {adaptation.data.week && <WeekVerdict week={adaptation.data.week} />}
              <ModulationCurve modulations={adaptation.data.modulations ?? []} />
              <ul className="planning-change-list">
                {(adaptation.data.changes ?? []).filter((change) => change.action !== "keep").map((change) => (
                  <li key={`${change.date}-${change.action}`}><strong>{change.date}</strong><span>{workoutLabel(change.from_type)} → {workoutLabel(change.to_type)}</span><small>{reasonLabel(change.reason)}</small></li>
                ))}
              </ul>
              <AdaptationActions
                planId={effectivePlanId}
                changes={(adaptation.data.changes ?? []).filter((change) => change.action !== "keep").length}
                accepted={(adaptation.data.accepted_dates ?? []).length}
              />
            </>
          )}
        </Card>
        <Card>
          <h2>執行率</h2>
          {!effectivePlanId && <EmptyState title="請先選擇計畫" />}
          {adherence.isPending && <Skeleton height="6rem" />}
          {adherence.isError && <Status kind="unknown" label="執行率無法取得" />}
          {adherence.data && (
            <>
              <Metric label="整體執行率" value={formatPercent(adherence.data.overall)} />
              <ul className="planning-adherence-list">
                {adherence.data.weeks.slice(-6).map((week) => (
                  <li key={week.week_start}><span>{week.week_start}</span><strong>{Math.round(week.actual_load)} / {Math.round(week.prescribed_load)}</strong><small>{formatPercent(week.ratio)}</small></li>
                ))}
              </ul>
            </>
          )}
        </Card>
        <Card>
          <h2>記錄歷史</h2>
          {!effectivePlanId && <EmptyState title="請先選擇計畫" />}
          {history.isPending && <Skeleton height="6rem" />}
          {history.isError && <Status kind="unknown" label="歷史無法取得" />}
          {history.data && history.data.items.length === 0 && <EmptyState title="尚無每日記錄" />}
          {history.data && history.data.items.length > 0 && (
            <ul className="planning-adherence-list">
              {history.data.items.slice(-8).reverse().map((item) => (
                <li key={item.date}><span>{item.date}</span><strong>{item.actual_load ?? "—"} / {item.prescribed_load ?? "—"}</strong><small>{item.readiness_band ? READINESS_LABEL[item.readiness_band as keyof typeof READINESS_LABEL] ?? qualityLabel(item.readiness_band) : "資料不足"}</small></li>
              ))}
            </ul>
          )}
        </Card>
      </section>

      <section>
        <header className="planning-section-heading">
          <div><p className="eyebrow">行事曆與配對</p><h2>課表與活動配對</h2></div>
          <span className="muted">{calendar.data.from} — {calendar.data.to}</span>
        </header>
        <PeriodNavigator />
        <section className="plan-calendar">
          {calendar.data.days.map((day) => (
            <Card key={day.date}>
              <header><strong>{day.date}</strong><span>{day.completed.length} 個活動</span></header>
              {day.planned.length ? day.planned.map((workout) => {
                const match = day.matches.find((item) => item.workout_id === workout.workout_id);
                return (
                  <div className="workout-row" key={workout.workout_id}>
                    <div><strong>{workoutLabel(workout.workout_type)}</strong><span>{sportLabel(workout.sport)} · 負荷 {loadValue(workout.target_load)}</span></div>
                    {match ? (
                      <div>
                        <Status
                          kind={match.confirmed ? "positive" : match.activity_id ? "caution" : "unknown"}
                          label={match.confirmed ? "已確認" : match.activity_id ? `候選 ${formatPercent(match.confidence)}` : "無合適候選"}
                          detail={reasonLabel(match.reason)}
                        />
                        {match.activity_id && (
                          <Button variant="secondary" disabled={confirm.isPending} onClick={() => confirm.mutate({ workoutId: match.workout_id, activityId: match.activity_id!, confirmed: !match.confirmed })}>
                            {match.confirmed ? "取消配對" : "確認配對"}
                          </Button>
                        )}
                      </div>
                    ) : <span className="muted">尚無完成活動</span>}
                  </div>
                );
              }) : <span className="muted">休息／無計畫</span>}
            </Card>
          ))}
        </section>
      </section>

      {detail.isError && <ErrorState title="計畫明細無法載入" detail="計畫可能已被其他視窗變更。" />}
    </div>
  );
}
