import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import {
  ApiError,
  getActivity,
  getActivityFilterOptions,
  getActivityIntensity,
  getActivityLaps,
  getActivitySplits,
  getActivityRoute,
  getActivityStreams,
  getActivityZones,
  getDisplayPreference,
  mutationErrorMessage,
  patchActivityAnnotation,
  putDisplayPreference,
  replaceActivityEquipment,
  replaceActivityTags,
} from "../../api/client";
import { useDirtyFormBlocker } from "../../hooks/useDirtyFormBlocker";
import { formatDistance, formatDuration, formatPace, formatTimeOfDay } from "../../utils/format";
import { sportLabel, streamLabel, zoneTypeLabel } from "../../utils/labels";
import { AnalysisMaintenanceState } from "../analysis/AnalysisMaintenanceState";
import { Button, Card, ConfirmDialog, EmptyState, ErrorState, Metric, Skeleton, Status } from "../ui";
import { ActivityChart, RouteChart } from "./ActivityChart";
import { ActivityIntensitySummary } from "./ActivityIntensitySummary";
import { ActivityMapBoundary } from "./ActivityMapBoundary";
import { ActivityMetricSections } from "./ActivityMetricSections";
import { RaceMarker } from "./RaceMarker";
import { TableScroll } from "../ui";

const LazyActivityMap = lazy(() =>
  import("./ActivityMap").then((module) => ({ default: module.ActivityMap })),
);

const STREAM_OPTIONS = ["hr", "pace_s_per_km", "power_w", "cadence_spm", "altitude_m", "temperature_c"];
type ActivityMetadataForm = {
  title: string;
  notes: string;
  route_name: string;
  activity_type_id: number | null;
  rpe: number | null;
  feeling: number | null;
  include_in_vo2max: boolean;
  tag_ids: number[];
  equipment_ids: number[];
};
const LAP_QUALITY_LABELS: Record<string, string> = {
  ok: "正常",
  zero_distance: "零距離事件",
  short_event: "極短事件",
  missing_distance: "缺少距離",
  legacy_unclassified: "舊資料未分類",
};
const LAP_SOURCE_LABELS: Record<string, string> = {
  garmin_api: "Garmin API",
  fit_usb: "裝置 FIT",
  legacy_db: "舊資料庫",
  legacy_db_seed: "舊資料重建種子",
  legacy_projection: "舊資料投影",
};
const LAP_COVERAGE_LABELS: Record<string, string> = {
  unknown: "未知",
  pending: "處理中",
  present: "已有資料",
  complete: "完整",
  partial: "部分",
  failed: "失敗",
  not_provided: "裝置未提供",
};
const TAB_LABELS = {
  overview: "總覽",
  charts: "圖表",
  laps: "分圈",
  zones: "訓練區間",
  route: "路線",
} as const;

/** A lap's pace against the activity's own average.
 *
 * This is the column that makes a lap table readable: a list of paces all
 * near 6:00 says nothing, while "-1:05" beside lap 7 says exactly where the
 * effort went.
 */
function paceDelta(lap: number | null | undefined, average: number | null | undefined): string {
  if (lap == null || average == null || !Number.isFinite(lap) || !Number.isFinite(average)) {
    return "—";
  }
  const delta = Math.round(lap - average);
  if (delta === 0) return "±0:00";
  const sign = delta > 0 ? "+" : "−";
  const abs = Math.abs(delta);
  return `${sign}${Math.floor(abs / 60)}:${String(abs % 60).padStart(2, "0")}`;
}

function formFromActivity(activity: Awaited<ReturnType<typeof getActivity>>): ActivityMetadataForm {
  return {
    title: activity.annotation?.title ?? activity.title ?? "",
    notes: activity.annotation?.notes ?? activity.notes ?? "",
    route_name: activity.annotation?.route_name ?? activity.route_name ?? "",
    activity_type_id: activity.annotation?.activity_type_id ?? activity.activity_type?.id ?? null,
    rpe: activity.rpe ?? null,
    feeling: activity.feeling ?? null,
    include_in_vo2max: activity.annotation?.include_in_vo2max ?? true,
    tag_ids: activity.tags.map((tag) => tag.id).sort((left, right) => left - right),
    equipment_ids: activity.equipment.map((item) => item.id).sort((left, right) => left - right),
  };
}

function lapCoverageKind(state: string): "positive" | "caution" | "danger" | "unknown" {
  if (state === "complete" || state === "present") return "positive";
  if (state === "failed") return "danger";
  if (state === "pending" || state === "partial") return "caution";
  return "unknown";
}

export function ActivityDetailPage() {
  const params = useParams(); const navigate = useNavigate(); const queryClient = useQueryClient(); const activityId = Number(params.activityId);
  const detail = useQuery({ queryKey: ["activity", activityId], queryFn: ({ signal }) => getActivity(activityId, signal), enabled: Number.isInteger(activityId), retry: false });
  const options = useQuery({ queryKey: ["activity-filter-options"], queryFn: ({ signal }) => getActivityFilterOptions(signal), enabled: detail.isSuccess, staleTime: 60_000, retry: false });
  const [showRawLaps, setShowRawLaps] = useState(false);
  const [lapMode, setLapMode] = useState<"device" | "auto">("device");
  const [splitKm, setSplitKm] = useState(1);
  const laps = useQuery({ queryKey: ["activity", activityId, "laps", showRawLaps], queryFn: ({ signal }) => getActivityLaps(activityId, showRawLaps, signal), enabled: detail.isSuccess, retry: false });
  const splits = useQuery({ queryKey: ["activity", activityId, "splits", splitKm], queryFn: ({ signal }) => getActivitySplits(activityId, splitKm, signal), enabled: detail.isSuccess && lapMode === "auto", retry: false });
  const zones = useQuery({ queryKey: ["activity", activityId, "zones"], queryFn: ({ signal }) => getActivityZones(activityId, undefined, signal), enabled: detail.isSuccess, retry: false });
  const intensity = useQuery({ queryKey: ["activity", activityId, "intensity"], queryFn: ({ signal }) => getActivityIntensity(activityId, signal), enabled: detail.isSuccess, retry: false });
  const route = useQuery({ queryKey: ["activity", activityId, "route"], queryFn: ({ signal }) => getActivityRoute(activityId, signal), enabled: detail.isSuccess, retry: false });
  const displayPreference = useQuery({ queryKey: ["preference", "display"], queryFn: ({ signal }) => getDisplayPreference(signal), enabled: detail.isSuccess, retry: false });
  const [activeSeries, setActiveSeries] = useState(["hr", "pace_s_per_km"]);
  const [activeElapsedS, setActiveElapsedS] = useState<number | null>(null);
  const [brushRange, setBrushRange] = useState<{ startElapsedS: number; endElapsedS: number } | null>(null);
  const [sessionMapConsent, setSessionMapConsent] = useState(false);
  const [mapSuppressed, setMapSuppressed] = useState(false);
  const [mapFailed, setMapFailed] = useState(false);
  const streams = useQuery({ queryKey: ["activity", activityId, "streams", activeSeries], queryFn: ({ signal }) => getActivityStreams(activityId, activeSeries, signal), enabled: detail.isSuccess && activeSeries.length > 0, retry: false });
  const [draft, setDraft] = useState<{ activityId: number; form: ActivityMetadataForm; baseline: ActivityMetadataForm } | null>(null);
  const [conflict, setConflict] = useState(false); const [rebuildRequired, setRebuildRequired] = useState(false); const [message, setMessage] = useState<string | null>(null); const [tab, setTab] = useState<"overview" | "charts" | "laps" | "zones" | "route">("overview");
  const serverForm = detail.data ? formFromActivity(detail.data) : null;
  const activeDraft = draft?.activityId === activityId ? draft : null;
  const form = activeDraft?.form ?? serverForm;
  const initialForm = activeDraft?.baseline ?? serverForm;
  const setForm = (next: ActivityMetadataForm) => {
    if (!initialForm) return;
    setDraft({ activityId, form: next, baseline: initialForm });
  };
  const dirty = form !== null && initialForm !== null && JSON.stringify(form) !== JSON.stringify(initialForm);
  const navigationBlocker = useDirtyFormBlocker(dirty);
  const saveMapConsent = useMutation({
    mutationFn: async (allow: boolean) => {
      if (!displayPreference.data) throw new Error("display preference is unavailable");
      return putDisplayPreference({
        ...displayPreference.data.value,
        allow_osm_tiles: allow,
      });
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(["preference", "display"], saved);
      if (saved.value.allow_osm_tiles) setMapSuppressed(false);
      else setSessionMapConsent(false);
      setMapFailed(false);
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "地圖同意設定儲存失敗")),
  });
  const save = useMutation({
    mutationFn: async (payload: ActivityMetadataForm) => {
      const { tag_ids, equipment_ids, ...annotationPatch } = payload;
      const annotation = await patchActivityAnnotation(activityId, {
        expected_version: detail.data?.annotation?.version ?? 0,
        ...annotationPatch,
      });
      const [tags, equipment] = await Promise.all([
        replaceActivityTags(activityId, tag_ids),
        replaceActivityEquipment(activityId, equipment_ids),
      ]);
      return { annotation, tags: tags.tags, equipment: equipment.equipment };
    },
    onSuccess: (saved, payload) => {
      const vo2Changed = initialForm !== null && initialForm.include_in_vo2max !== payload.include_in_vo2max;
      const selectedType = options.data?.activity_types.find((item) => item.id === payload.activity_type_id);
      queryClient.setQueryData(
        ["activity", activityId],
        (current: Awaited<ReturnType<typeof getActivity>> | undefined) => current ? {
          ...current,
          title: saved.annotation.title,
          notes: saved.annotation.notes,
          route_name: saved.annotation.route_name,
          rpe: saved.annotation.rpe,
          feeling: saved.annotation.feeling,
          annotation: saved.annotation,
          activity_type: selectedType ? {
            id: selectedType.id,
            name: selectedType.name,
            sport: selectedType.sport,
            color: selectedType.color,
          } : null,
          tags: saved.tags,
          equipment: saved.equipment,
        } : current,
      );
      setDraft({ activityId, form: payload, baseline: payload });
      setRebuildRequired((current) => current || vo2Changed);
      setConflict(false);
      setMessage("活動資料已儲存");
      void queryClient.invalidateQueries({ queryKey: ["activity", activityId] });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) setConflict(true);
      setMessage(mutationErrorMessage(error, "活動資料儲存失敗"));
    },
  });
  const duration = detail.data?.duration_s;
  const availableSeries = streams.data?.available_series ?? STREAM_OPTIONS;
  const rememberedMapConsent = displayPreference.data?.value.allow_osm_tiles ?? false;
  const mapAllowed = !mapSuppressed && (rememberedMapConsent || sessionMapConsent);
  const zoneGroups = (() => { const groups = new Map<string, Array<{ zone_type: string; zone_index: number; time_s?: number | null }>>(); for (const item of zones.data?.items ?? []) groups.set(item.zone_type, [...(groups.get(item.zone_type) ?? []), item]); return [...groups.entries()]; })();
  const activityTypeChoices = [...(options.data?.activity_types ?? [])];
  if (detail.data?.activity_type && !activityTypeChoices.some((item) => item.id === detail.data?.activity_type?.id)) {
    activityTypeChoices.push({ ...detail.data.activity_type, active: false, sort_order: 0, usage_count: 1, created_at: "" });
  }
  const tagChoices = (options.data?.tags ?? []).map((item) => ({ id: item.id, name: item.name, color: item.color ?? null }));
  for (const tag of detail.data?.tags ?? []) {
    if (!tagChoices.some((item) => item.id === tag.id)) {
      tagChoices.push({ id: tag.id, name: tag.name, color: tag.color ?? null });
    }
  }
  const equipmentChoices = (options.data?.equipment ?? []).map((item) => ({ ...item }));
  for (const item of detail.data?.equipment ?? []) {
    if (!equipmentChoices.some((choice) => choice.id === item.id)) {
      equipmentChoices.push({
        id: item.id,
        name: item.name,
        category: item.category,
        brand: item.brand,
        selection_mode: "multiple",
      });
    }
  }

  function stopExternalMap() {
    setMapSuppressed(true);
    setSessionMapConsent(false);
    setMapFailed(false);
    if (rememberedMapConsent) saveMapConsent.mutate(false);
  }

  function toggleTag(tagId: number) {
    if (!form) return;
    const tagIds = form.tag_ids.includes(tagId)
      ? form.tag_ids.filter((id) => id !== tagId)
      : [...form.tag_ids, tagId];
    setForm({ ...form, tag_ids: tagIds.sort((left, right) => left - right) });
  }

  function toggleEquipment(equipmentId: number) {
    if (!form) return;
    const selected = equipmentChoices.find((item) => item.id === equipmentId);
    let equipmentIds = form.equipment_ids.filter((id) => id !== equipmentId);
    if (!form.equipment_ids.includes(equipmentId)) {
      if (selected?.selection_mode === "single") {
        const sameCategoryIds = new Set(
          equipmentChoices
            .filter((item) => item.category === selected.category)
            .map((item) => item.id),
        );
        equipmentIds = equipmentIds.filter((id) => !sameCategoryIds.has(id));
      }
      equipmentIds.push(equipmentId);
    }
    setForm({ ...form, equipment_ids: equipmentIds.sort((left, right) => left - right) });
  }

  if (detail.isPending) return <div className="page-content"><Skeleton width="320px" height="3rem" /><Skeleton height="160px" /></div>;
  if (detail.isError || !detail.data) return <div className="page-content"><ErrorState title="活動無法載入" detail="活動可能不存在，或 API 暫時無法使用。" onRetry={() => void detail.refetch()} /></div>;
  return <div className="page-content activity-detail-page">
    <div className="detail-hero-banner">
      <div className="hero-meta-strip">
        <span className={`sport-badge sport-${detail.data.sport}`}>
          {detail.data.sport === "running" ? "🏃‍♂️" : detail.data.sport === "cycling" ? "🚴‍♂️" : detail.data.sport === "swimming" ? "🏊‍♂️" : "⚡"} {sportLabel(detail.data.sport)}
        </span>
        <span className="hero-chip">📅 {detail.data.date}</span>
        <span className="hero-chip">⏰ {formatTimeOfDay(detail.data.start_time)}</span>
        {detail.data.metrics?.weather_temp_c != null && (
          <span className="hero-chip">☁️ <strong>{Math.round(detail.data.metrics.weather_temp_c)}°C</strong></span>
        )}
        {detail.data.metrics?.sweat_loss_ml != null && (
          <span className="hero-chip">💧 流汗 <strong>{detail.data.metrics.sweat_loss_ml} ml</strong></span>
        )}
        {detail.data.equipment && detail.data.equipment.length > 0 && (
          <span className="hero-chip">👟 <strong>{detail.data.equipment[0].name}</strong></span>
        )}
      </div>
      <header className="detail-header">
        <div>
          <Link to="/activities">← 活動列表</Link>
          <p className="eyebrow">{sportLabel(detail.data.sport)}</p>
          <h1>{detail.data.title ?? sportLabel(detail.data.sport)}</h1>
          <p>{detail.data.date} · {formatTimeOfDay(detail.data.start_time)}</p>
        </div>
        <div className="detail-header-actions">
          <Button variant="secondary" onClick={() => navigate(-1)}>返回</Button>
          <a className="ui-button ui-button-secondary detail-export-link" href={`/api/v1/activities/${activityId}/export/gpx`}>GPX</a>
          <a className="ui-button ui-button-secondary detail-export-link" href={`/api/v1/activities/${activityId}/export/tcx`}>TCX</a>
          <Button onClick={() => form && save.mutate(form)} disabled={!dirty || save.isPending}>{save.isPending ? "儲存中…" : "儲存變更"}</Button>
          <small className="detail-export-note">GPX／TCX 保留完整投影路線與感測器資料；不等同原始 Garmin／FIT 檔</small>
        </div>
      </header>
      <section className="detail-summary">
        <Metric
          label="距離"
          value={formatDistance(detail.data.distance_m)}
          context={detail.data.metrics?.total_steps ? `${detail.data.metrics.total_steps.toLocaleString()} 步` : undefined}
        />
        <Metric
          label="時間"
          value={formatDuration(duration)}
          context={detail.data.duration_s != null && detail.data.metrics?.moving_duration_s != null && Math.abs(detail.data.duration_s - detail.data.metrics.moving_duration_s) >= 1 ? `移動 ${formatDuration(detail.data.metrics.moving_duration_s)}` : undefined}
        />
        <Metric
          label="配速"
          value={formatPace(detail.data.pace_s_per_km, { suffix: true })}
          context={detail.data.metrics?.grade_adjusted_pace_s_per_km ? `GAP ${formatPace(detail.data.metrics.grade_adjusted_pace_s_per_km, { suffix: true })}` : undefined}
        />
        <Metric
          label="訓練負荷"
          value={detail.data.load == null ? "—" : Math.round(detail.data.load)}
          context={detail.data.metrics?.training_effect_aerobic ? `有氧 TE ${detail.data.metrics.training_effect_aerobic.toFixed(1)}` : undefined}
        />
      </section>
    </div>
    {message && <div className="toast" role="alert">{message}</div>}
    {conflict && <div className="conflict-box" role="alert"><Status kind="danger" label="這筆活動註記已被其他寫入者更新" detail={`伺服器版本 ${detail.data.annotation?.version ?? 0}；你的表單尚未覆蓋伺服器內容。`} /><Button variant="secondary" onClick={() => { setConflict(false); setDraft(null); void detail.refetch(); }}>重新載入伺服器內容</Button></div>}
    {rebuildRequired && <AnalysisMaintenanceState status="stale" onCurrent={() => { setRebuildRequired(false); setMessage("分析重建已完成"); }} />}
    <nav className="detail-tabs" aria-label="活動詳細區段">{(["overview", "charts", "laps", "zones", "route"] as const).map((name) => <button key={name} className={tab === name ? "active" : ""} onClick={() => setTab(name)}>{TAB_LABELS[name]}</button>)}</nav>
    {tab === "overview" && <ActivityMetricSections activity={detail.data} />}
    {tab === "overview" && <RaceMarker activity={detail.data} />}
    {tab === "overview" && <section className="detail-grid"><Card><h2>活動資料</h2>{form && <div className="editor-form">
      <label>標題<input value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} /></label>
      <label>活動類型<select value={form.activity_type_id ?? ""} onChange={(event) => setForm({ ...form, activity_type_id: event.target.value ? Number(event.target.value) : null })}><option value="">未指定</option>{activityTypeChoices.map((item) => <option key={item.id} value={item.id}>{item.name}{item.sport ? `（${sportLabel(item.sport)}）` : ""}{item.active ? "" : "（已封存）"}</option>)}</select></label>
      <div className="editor-form-row">
        <label>RPE（1–10）<select value={form.rpe ?? ""} onChange={(event) => setForm({ ...form, rpe: event.target.value ? Number(event.target.value) : null })}><option value="">未填</option>{Array.from({ length: 10 }, (_, index) => index + 1).map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
        <label>感受（1–5）<select value={form.feeling ?? ""} onChange={(event) => setForm({ ...form, feeling: event.target.value ? Number(event.target.value) : null })}><option value="">未填</option>{Array.from({ length: 5 }, (_, index) => index + 1).map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
      </div>
      <label>路線名稱<input value={form.route_name} onChange={(event) => setForm({ ...form, route_name: event.target.value })} /></label>
      <label>備註<textarea value={form.notes} onChange={(event) => setForm({ ...form, notes: event.target.value })} /></label>
      <label><input type="checkbox" checked={form.include_in_vo2max} onChange={(event) => setForm({ ...form, include_in_vo2max: event.target.checked })} /> 納入 VO₂max 計算</label>
      {options.isPending && <Skeleton height="96px" />}
      {options.isError && <ErrorState title="編輯選項無法載入" detail="標籤與裝備目前無法編輯；已輸入的文字不會遺失。" onRetry={() => void options.refetch()} />}
      {options.data && <>
        <fieldset className="metadata-choice-group"><legend>標籤</legend>{tagChoices.length ? tagChoices.map((tag) => <label key={tag.id}><input type="checkbox" checked={form.tag_ids.includes(tag.id)} onChange={() => toggleTag(tag.id)} /> <span className="metadata-color" style={{ backgroundColor: tag.color ?? "var(--unknown)" }} aria-hidden="true" />{tag.name}</label>) : <span>尚未建立標籤</span>}</fieldset>
        <fieldset className="metadata-choice-group"><legend>裝備</legend>{equipmentChoices.length ? equipmentChoices.map((item) => <label key={item.id}><input type="checkbox" checked={form.equipment_ids.includes(item.id)} onChange={() => toggleEquipment(item.id)} /> {item.name}<small>{item.category}{item.brand ? ` · ${item.brand}` : ""}{item.selection_mode === "single" ? " · 單選" : ""}</small></label>) : <span>尚未建立裝備</span>}</fieldset>
      </>}
    </div>}</Card><Card><h2>資料來源</h2><p>分析資料：{detail.data.analysis?.algorithm_version ?? "尚無活動分析快照"}</p><p>標籤：{detail.data.tags.map((tag) => tag.name).join(", ") || "無"}</p><p>裝備：{detail.data.equipment.map((item) => item.name).join(", ") || "無"}</p></Card></section>}
    {tab === "charts" && <Card><h2>活動串流</h2>{intensity.isPending ? <Skeleton height="180px" /> : intensity.isError ? <Status kind="caution" label="個人化區間目前無法載入" detail="圖表仍保留原始數值；不會用圖表最小／最大值猜測區間。" /> : <ActivityIntensitySummary intensity={intensity.data} />}<div className="series-picker">{availableSeries.map((series) => <label key={series}><input type="checkbox" checked={activeSeries.includes(series)} onChange={() => setActiveSeries((current) => current.includes(series) ? current.filter((item) => item !== series) : [...current, series])} /> {streamLabel(series)}</label>)}</div>{streams.isPending ? <Skeleton height="220px" /> : streams.isError ? <EmptyState title="沒有活動串流資料" /> : <ActivityChart streams={streams.data} activeSeries={activeSeries} intensity={intensity.data} activeElapsedS={activeElapsedS} onActiveElapsedChange={setActiveElapsedS} brushRange={brushRange} onBrushRangeChange={setBrushRange} />}</Card>}
    {tab === "laps" && <Card>
      <div className="lap-heading">
        <h2>分圈 / 分段</h2>
        <div className="lap-mode">
          <label>
            <span>分段方式</span>
            <select onChange={(event) => setLapMode(event.target.value as "device" | "auto")} value={lapMode}>
              <option value="device">裝置分圈</option>
              <option value="auto">等距自動分段</option>
            </select>
          </label>
          {lapMode === "auto" && (
            <label>
              <span>每段距離</span>
              <select onChange={(event) => setSplitKm(Number(event.target.value))} value={splitKm}>
                <option value={0.5}>0.5 km</option>
                <option value={1}>1 km</option>
                <option value={5}>5 km</option>
              </select>
            </label>
          )}
          {lapMode === "device" && (
            <label><input type="checkbox" checked={showRawLaps} onChange={(event) => setShowRawLaps(event.target.checked)} /> 顯示原始分圈事件</label>
          )}
        </div>
      </div>
      {lapMode === "auto" && (
        splits.isPending ? <Skeleton height="160px" /> :
        splits.isError ? <ErrorState title="自動分段無法計算" onRetry={() => { void splits.refetch(); }} /> :
        splits.data.items.length === 0 ? <EmptyState title="沒有足夠的感測器資料可切分" >這筆活動沒有逐點紀錄，或紀錄缺少配速。</EmptyState> : (
          <>
            <p className="field-hint">
              {splits.data.source === "device_distance"
                ? "依裝置記錄的累積距離切分。"
                : "由配速對時間積分推得的距離切分，約有 1% 誤差；之後同步的活動會改用裝置距離。"}
            </p>
            <TableScroll className="detail-table-scroll">
              <table className="detail-table">
                <thead><tr><th>分段</th><th>距離</th><th>時間</th><th>配速</th><th>與平均差</th><th className="split-pace-visual-col">配速分佈</th><th>心率</th><th>爬升</th><th>操作</th></tr></thead>
                <tbody>
                  {splits.data.items.map((split, index) => {
                    const startS = splits.data.items.slice(0, index).reduce((acc, s) => acc + s.duration_s, 0);
                    const avgPace = detail.data.pace_s_per_km;
                    const splitPace = split.avg_pace_s_per_km;
                    const diff = avgPace != null && splitPace != null ? avgPace - splitPace : null;
                    const pct = diff != null ? Math.min(50, Math.round((Math.abs(diff) / 60) * 50)) : 0;
                    return (
                      <tr key={split.split_index}>
                        <td>{split.split_index}</td>
                        <td>{formatDistance(split.distance_m)}</td>
                        <td>{formatDuration(split.duration_s)}</td>
                        <td>{formatPace(split.avg_pace_s_per_km)}</td>
                        <td className="lap-delta">{paceDelta(split.avg_pace_s_per_km, detail.data.pace_s_per_km)}</td>
                        <td>
                          <div className="split-pace-progression-bar" title={diff != null ? `${diff >= 0 ? "快於" : "慢於"}平均 ${Math.abs(diff).toFixed(0)} 秒/km` : undefined} aria-hidden="true">
                            <div className="split-pace-progression-center" />
                            {diff != null && diff > 0 && <div className="split-pace-bar-fill faster" style={{ width: `${pct}%` }} />}
                            {diff != null && diff < 0 && <div className="split-pace-bar-fill slower" style={{ width: `${pct}%` }} />}
                          </div>
                        </td>
                        <td>{split.avg_hr ?? "—"}</td>
                        <td>{split.elevation_gain_m == null ? "—" : `${Math.round(split.elevation_gain_m)} m`}</td>
                        <td>
                          <Button
                            variant="ghost"
                            onClick={() => {
                              setBrushRange({ startElapsedS: startS, endElapsedS: startS + split.duration_s });
                              setTab("charts");
                            }}
                            aria-label={`在圖表檢視第 ${split.split_index} 分段`}
                          >
                            檢視
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </TableScroll>
          </>
        )
      )}
      {lapMode === "device" && laps.isPending && <Skeleton height="160px" />}
      {lapMode === "device" && laps.isError && <ErrorState title="分圈資料無法載入" detail="請稍後重試；其他活動資料不受影響。" onRetry={() => void laps.refetch()} />}
      {lapMode === "device" && laps.data && <>
        <Status
          kind={lapCoverageKind(laps.data.coverage.state)}
          label={`分圈資料完整度：${LAP_COVERAGE_LABELS[laps.data.coverage.state] ?? laps.data.coverage.state}`}
          detail={`${LAP_SOURCE_LABELS[laps.data.coverage.source ?? ""] ?? "來源未知"} · 正式 ${laps.data.canonical_count} · 隱藏 ${laps.data.hidden_count}${laps.data.coverage.error_message ? ` · ${laps.data.coverage.error_message}` : ""}`}
        />
        {laps.data.items.length ? (
          <TableScroll className="detail-table-scroll">
            <table className="detail-table">
              <thead><tr><th>分圈</th><th>距離</th><th>時間</th><th>心率</th><th>配速</th><th>與平均差</th><th className="split-pace-visual-col">配速分佈</th><th>品質</th><th>來源／資料沿革</th><th>操作</th></tr></thead>
              <tbody>
                {laps.data.items.map((lap, index) => {
                  const durationS = lap.duration_s ?? 0;
                  const startS = laps.data.items.slice(0, index).reduce((acc, l) => acc + (l.duration_s ?? 0), 0);
                  const avgPace = detail.data.pace_s_per_km;
                  const lapPace = lap.avg_pace_s_per_km;
                  const diff = avgPace != null && lapPace != null ? avgPace - lapPace : null;
                  const pct = diff != null ? Math.min(50, Math.round((Math.abs(diff) / 60) * 50)) : 0;
                  return (
                    <tr key={lap.lap_index} className={lap.is_canonical ? undefined : "lap-noncanonical"}>
                      <td>{lap.lap_index}</td>
                      <td>{formatDistance(lap.distance_m)}</td>
                      <td>{formatDuration(lap.duration_s)}</td>
                      <td>{lap.avg_hr ?? "—"}</td>
                      <td>{formatPace(lap.avg_pace_s_per_km)}</td>
                      <td className="lap-delta">{paceDelta(lap.avg_pace_s_per_km, detail.data.pace_s_per_km)}</td>
                      <td>
                        <div className="split-pace-progression-bar" title={diff != null ? `${diff >= 0 ? "快於" : "慢於"}平均 ${Math.abs(diff).toFixed(0)} 秒/km` : undefined} aria-hidden="true">
                          <div className="split-pace-progression-center" />
                          {diff != null && diff > 0 && <div className="split-pace-bar-fill faster" style={{ width: `${pct}%` }} />}
                          {diff != null && diff < 0 && <div className="split-pace-bar-fill slower" style={{ width: `${pct}%` }} />}
                        </div>
                      </td>
                      <td>{LAP_QUALITY_LABELS[lap.quality_flag] ?? lap.quality_flag}</td>
                      <td>{LAP_SOURCE_LABELS[lap.source] ?? lap.source}{lap.provenance.source_lap_key ? ` · ${lap.provenance.source_lap_key}` : ""}</td>
                      <td>
                        {durationS > 0 && (
                          <Button
                            variant="ghost"
                            onClick={() => {
                              setBrushRange({ startElapsedS: startS, endElapsedS: startS + durationS });
                              setTab("charts");
                            }}
                            aria-label={`在圖表檢視第 ${lap.lap_index} 圈`}
                          >
                            檢視
                          </Button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </TableScroll>
        ) : (
          <EmptyState title={laps.data.coverage.state === "failed" ? "分圈擷取失敗" : "沒有分圈資料"}>
            {laps.data.coverage.state === "not_provided" ? "裝置沒有提供分圈。" : laps.data.coverage.error_message ?? "目前沒有可顯示的正式分圈。"}
          </EmptyState>
        )}
      </>}
    </Card>}
    {tab === "zones" && <Card><h2>個人化訓練區間</h2>{intensity.isPending ? <Skeleton height="240px" /> : intensity.isError ? <EmptyState title="個人化區間無法載入">不會以圖表範圍猜測替代資料。</EmptyState> : <ActivityIntensitySummary intensity={intensity.data} />}<details className="source-zone-details"><summary>查看裝置原始區間</summary>{zoneGroups.length ? zoneGroups.map(([type, items]) => <section key={type}><h3>{zoneTypeLabel(type)}</h3>{items.map((item) => <div className="zone-row" key={`${type}-${item.zone_index}`}><span>Z{item.zone_index}</span><span>{item.time_s == null ? "—" : `${Math.round(item.time_s / 60)} 分鐘`}</span><span className="zone-progress"><i style={{ width: `${Math.min(100, (item.time_s ?? 0) / Math.max(...items.map((value) => value.time_s ?? 1)) * 100)}%` }} /></span></div>)}</section>) : <p>裝置沒有提供原始區間。</p>}</details></Card>}
    {tab === "route" && <Card><h2>本機路線</h2>{route.isPending ? <Skeleton height="220px" /> : route.isError ? <EmptyState title="沒有 GPS 路線" /> : <><RouteChart points={route.data.points} />{route.data.points.length > 0 && !mapAllowed && <section className="route-map-consent" aria-label="OpenStreetMap 外部連線同意"><h3>加入 OpenStreetMap 底圖</h3><p>只有在你選擇後才會連線。OpenStreetMap 會收到你的 IP、瀏覽器資訊、請求時間、應用程式來源及路線附近的圖磚座標。</p><div><Button variant="secondary" onClick={() => { setMapFailed(false); setMapSuppressed(false); setSessionMapConsent(true); }}>僅本次載入</Button><Button onClick={() => saveMapConsent.mutate(true)} disabled={!displayPreference.data || saveMapConsent.isPending}>{saveMapConsent.isPending ? "儲存中…" : "允許並記住"}</Button></div>{displayPreference.isError && <small>偏好設定目前無法載入；仍可選擇僅本次載入。</small>}</section>}{route.data.points.length > 0 && mapAllowed && !mapFailed && <section className="route-map-enhancement"><div className="route-map-heading"><h3>OpenStreetMap 路線底圖</h3><Button variant="ghost" onClick={stopExternalMap} disabled={saveMapConsent.isPending}>停用外部圖磚</Button></div><ActivityMapBoundary onReload={() => window.location.reload()}><Suspense fallback={<Skeleton height="360px" />}><LazyActivityMap points={route.data.points} onTileError={() => setMapFailed(true)} /></Suspense></ActivityMapBoundary></section>}{mapFailed && <div className="route-map-failure"><Status kind="caution" label="外部圖磚載入失敗" detail="已停止外部底圖並保留本機 SVG 路線。" /><div><Button variant="secondary" onClick={() => setMapFailed(false)}>重試外部圖磚</Button><Button variant="ghost" onClick={stopExternalMap}>停用外部圖磚</Button></div></div>}</>}</Card>}
    {navigationBlocker.isBlocked && <ConfirmDialog title="放棄未儲存的變更？" description="你在這筆活動的編輯尚未儲存。離開後，這些變更會遺失。" confirmLabel="放棄並離開" cancelLabel="繼續編輯" onConfirm={navigationBlocker.leave} onCancel={navigationBlocker.stay} />}
  </div>;
}
