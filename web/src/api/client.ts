import { z } from "zod";

import type { components } from "./generated";

// Zod compiles validators with `new Function` when it can, and probes for that
// at start-up. This app's CSP forbids eval, so the probe can only fail — and
// Firefox reports the attempt as a console error. Interpret instead.
z.config({ jitless: true });

const healthSchema = z.object({
  status: z.enum(["ok", "degraded"]),
  process: z.string(),
  schema_version: z.number(),
  required_schema_version: z.number(),
  migration_required: z.boolean(),
  analysis_status: z.enum(["current", "stale", "missing", "migration_required", "unavailable"]),
  analysis_reasons: z.array(z.string()),
  latest_snapshot_date: z.string().nullable(),
  requested_date: z.string(),
  current_local_date: z.string(),
  db_readable: z.boolean(),
  frontend_build: z.boolean(),
  algorithm_version: z.string(),
});

export type HealthResponse = z.infer<typeof healthSchema>;

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(message: string, status: number, detail: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function mutationErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return `${fallback}（HTTP ${error.status}）：${error.message}`;
  if (error instanceof Error) return `${fallback}：${error.message}`;
  return fallback;
}

const apiBase = import.meta.env.VITE_API_BASE_URL ?? "";

function compatibleSignal(signal: AbortSignal | null | undefined): AbortSignal | undefined {
  if (!signal) return undefined;
  try {
    new Request("http://localhost", { signal });
    return signal;
  } catch {
    // Vitest can combine jsdom's AbortSignal with Node's fetch implementation.
    // The browser path keeps the native signal and stale queries remain cancellable.
    return undefined;
  }
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const { signal: inputSignal, ...requestInit } = init ?? {};
  const signal = compatibleSignal(inputSignal);
  const response = await fetch(`${apiBase}${path}`, {
    ...requestInit,
    ...(signal ? { signal } : {}),
    headers: {
      Accept: "application/json",
      ...init?.headers,
    },
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message = typeof body === "object" && body !== null && "message" in body && typeof body.message === "string"
      ? body.message
      : typeof body === "object" && body !== null && "error" in body && typeof body.error === "object" && body.error !== null && "message" in body.error && typeof body.error.message === "string"
        ? body.error.message
        : `API request failed (${response.status})`;
    throw new ApiError(message, response.status, body);
  }
  return body as T;
}

export async function getHealth(): Promise<HealthResponse> {
  return healthSchema.parse(await apiFetch<unknown>("/api/v1/health"));
}

export type ActivityListResponse = components["schemas"]["ActivityListResponse"];
export type EvidenceEntry = components["schemas"]["EvidenceResponse"];
export type EvidenceListResponse = components["schemas"]["EvidenceListResponse"];
export type KnowledgeSummary = components["schemas"]["KnowledgeSummaryResponse"];
export type KnowledgeTopics = components["schemas"]["TopicsResponse"];
export type KnowledgeConflicts = components["schemas"]["ConflictsResponse"];
export type KnowledgeVocabulary = components["schemas"]["VocabularyResponse"];
export type ActivityListItem = components["schemas"]["ActivityListItem"];
export type ActivityCalendarResponse = components["schemas"]["ActivityCalendarResponse"];
export type ActivityFilterOptionsResponse = components["schemas"]["ActivityFilterOptionsResponse"];
export type ActivityTypeCreate = components["schemas"]["ActivityTypeCreate"];
export type ActivityTypePatch = components["schemas"]["ActivityTypePatch"];
export type ActivityTypeResponse = components["schemas"]["ActivityTypeResponse"];
export type ActivityTypesResponse = components["schemas"]["ActivityTypesResponse"];
export type AthleteProfileResponse = components["schemas"]["AthleteProfileResponse"];
export type AthleteProfilePayload = components["schemas"]["AthleteProfilePayload"];
export type BackupSettingsResponse = components["schemas"]["BackupSettingsResponse"];
export type BackupSettingsPayload = components["schemas"]["BackupSettingsPayload"];
export type BodyMeasurement = components["schemas"]["BodyMeasurement"];
export type BodyMeasurementPayload = components["schemas"]["BodyMeasurementPayload"];
export type BodyMeasurementListResponse = components["schemas"]["BodyMeasurementListResponse"];
export type ManualActivityPayload = components["schemas"]["ManualActivityPayload"];
export type ManualActivityResponse = components["schemas"]["ManualActivityResponse"];
export type TagCreate = components["schemas"]["TagCreate"];
export type TagPatch = components["schemas"]["TagPatch"];
export type TagResponse = components["schemas"]["TagResponse"];
export type TagsResponse = components["schemas"]["TagsResponse"];
export type MetadataDeleteResponse = components["schemas"]["MetadataDeleteResponse"];
export type DashboardResponse = components["schemas"]["DashboardResponse"];
export type DashboardPanelResponse = components["schemas"]["DashboardPanelResponse"];
export type DashboardPanelId = DashboardPanelResponse["panel"]["id"];
export type DashboardLayoutResponse = components["schemas"]["DashboardLayoutResponse"];
export type DashboardPanelLayout = { id: string; visible: boolean; order: number; width: 1 | 2 | 3 };
export type ActivityAnnotationResource = components["schemas"]["ActivityAnnotationResource"];
export type TagReplacementResponse = components["schemas"]["TagReplacementResponse"];
export type EquipmentReplacementResponse = components["schemas"]["EquipmentReplacementResponse"];
export type LapsResponse = components["schemas"]["LapsResponse"];
export type ZonesResponse = components["schemas"]["ZonesResponse"];
export type ActivityIntensityResponse = components["schemas"]["ActivityIntensityResponse"];
export type RouteResponse = components["schemas"]["RouteResponse"];
export type StreamsResponse = components["schemas"]["StreamsResponse"];
export type PerformanceShapeResponse = components["schemas"]["PerformanceShapeResponse"];
export type PerformanceLoadResponse = components["schemas"]["PerformanceLoadResponse"];
export type PerformanceFitnessResponse = components["schemas"]["PerformanceFitnessResponse"];
export type RunningFormResponse = components["schemas"]["RunningFormResponse"];
export type ThresholdsResponse = components["schemas"]["ThresholdsResponse"];
export type CyclingResponse = components["schemas"]["CyclingResponse"];
export type PrognosisResponse = components["schemas"]["PrognosisResponse"];
export type PerformanceCurveResponse = components["schemas"]["PerformanceCurveResponse"];
export type RecoveryResponse = components["schemas"]["RecoveryResponse"];
export type RecoveryHistoryResponse = components["schemas"]["RecoveryHistoryResponse"];
export type RecoveryHistoryPoint = components["schemas"]["RecoveryHistoryPoint"];
export type IntradayResponse = components["schemas"]["IntradayResponse"];
export type AutoSplitsResponse = components["schemas"]["AutoSplitsResponse"];
export type RaceResource = components["schemas"]["RaceResource"];
export type RaceListResponse = components["schemas"]["RaceListResponse"];
export type RacePayload = components["schemas"]["RacePayload"];
export type HealthEventResource = components["schemas"]["HealthEventResource"];
export type HealthResponseContract = components["schemas"]["HealthResponse"];
export type MetaResponse = components["schemas"]["MetaResponse"];
export type PlanningCalendarResponse = components["schemas"]["PlanningCalendarResponse"];
export type PlanningPlansResponse = components["schemas"]["PlanningPlansResponse"];
export type PlanningDraftRequest = components["schemas"]["PlanningDraftRequest"];
export type PlanningPreviewResponse = components["schemas"]["PlanningPreviewResponse"];
export type PlanningPlanDetailResponse = components["schemas"]["PlanningPlanDetailResponse"];
export type PlanningPlanMutationResponse = components["schemas"]["PlanningPlanMutationResponse"];
export type PlanningMenuResponse = components["schemas"]["PlanningMenuResponse"];
export type RoutineMenuResponse = components["schemas"]["RoutineMenuResponse"];
export type RoutineWorkout = components["schemas"]["RoutineWorkout"];
export type RoutineSessionResponse = components["schemas"]["RoutineSessionResponse"];
export type RoutineHistoryResponse = components["schemas"]["RoutineHistoryResponse"];
export type RoutineSport = RoutineMenuResponse["sport"];
export type PlanningReadinessResponse = components["schemas"]["PlanningReadinessResponse"];
export type PlanningFeasibility = components["schemas"]["PlanningFeasibility"];
export type PlanningAdaptationResponse = components["schemas"]["PlanningAdaptationResponse"];
export type PlanningAdherenceResponse = components["schemas"]["PlanningAdherenceResponse"];
export type PlanningHistoryResponse = components["schemas"]["PlanningHistoryResponse"];
export type PlanningMatchResponse = components["schemas"]["PlanningMatchResponse"];
export type EquipmentCategoriesResponse = components["schemas"]["EquipmentCategoriesResponse"];
export type EquipmentCategoryResponse = components["schemas"]["EquipmentCategoryResponse"];
export type EquipmentCategoryCreate = components["schemas"]["EquipmentCategoryCreate"];
export type EquipmentCategoryPatch = components["schemas"]["EquipmentCategoryPatch"];
export type EquipmentResponse = components["schemas"]["EquipmentResponse"];
export type EquipmentItemCreate = components["schemas"]["EquipmentItemCreate"];
export type EquipmentItemPatch = components["schemas"]["EquipmentItemPatch"];
export type ReportMetricRegistryResponse = components["schemas"]["ReportMetricRegistryResponse"];
export type TrendResponse = components["schemas"]["TrendResponse"];
export type WeeklyVolumeResponse = components["schemas"]["WeeklyVolumeResponse"];
export type WeeklyVolumePoint = components["schemas"]["WeeklyVolumePoint"];
export type HistogramResponse = components["schemas"]["HistogramResponse"];
export type AnovaResponse = components["schemas"]["AnovaResponse"];
export type GroupComparisonResponse = components["schemas"]["GroupComparisonResponse"];
export type WeeklyReportResponse = components["schemas"]["WeeklyReportResponse"];
export type StatisticsResponse = components["schemas"]["StatisticsResponse"];
export type SavedViewsResponse = components["schemas"]["SavedViewsResponse"];
export type SavedViewResponse = components["schemas"]["SavedViewResponse"];
export type ActivitySavedViewConfig = components["schemas"]["ActivitySavedView"];
export type SavedViewDeleteResponse = components["schemas"]["SavedViewDeleteResponse"];
export type PreferenceResponse = components["schemas"]["PreferenceResponse"];
export type DisplayPreferences = components["schemas"]["DisplayPreferences"];
export type DisplayPreferenceResponse = components["schemas"]["DisplayPreferenceResponse"];
export type AnalysisPreferences = components["schemas"]["AnalysisPreferences"];
export type AnalysisPreferenceResponse = components["schemas"]["AnalysisPreferenceResponse"];
export type ImportResponse = components["schemas"]["ImportResponse"];
export type NavigationPreferences = { favorites: string[] };
export type SyncStatusResponse = components["schemas"]["SyncStatusResponse"];
export type SyncActionResponse = components["schemas"]["SyncActionResponse"];
export type SyncJobItemResponse = components["schemas"]["SyncJobItemResponse"];
export type SyncJobListResponse = components["schemas"]["SyncJobListResponse"];
export type SyncJobResponse = components["schemas"]["SyncJobResponse"];
export type SyncJobStatus = SyncJobResponse["status"];
export type SyncJobSubmitRequest = components["schemas"]["SyncJobSubmitRequest"];
export type SyncJobSummaryResponse = components["schemas"]["SyncJobSummaryResponse"];
export type SyncOperation = SyncJobSubmitRequest["operation"];
export type AnalysisRebuildResponse = components["schemas"]["AnalysisRebuildResponse"];
export type AnalysisFreshnessResponse = components["schemas"]["AnalysisFreshnessResponse"];

export async function searchActivities(search: string, signal?: AbortSignal): Promise<ActivityListResponse> {
  const params = new URLSearchParams({ search, page: "1", page_size: "8", sort: "date_desc" });
  return apiFetch<ActivityListResponse>(`/api/v1/activities?${params.toString()}`, { signal });
}

export type ActivityQuery = {
  from?: string;
  to?: string;
  sports?: string[];
  activity_types?: string[];
  tags?: string[];
  equipment?: string[];
  tag?: string;
  search?: string;
  distance_min_m?: number;
  distance_max_m?: number;
  load_min?: number;
  load_max?: number;
  include_excluded?: boolean;
  sort?: "date_desc" | "date_asc" | "distance_desc" | "distance_asc" | "load_desc" | "load_asc";
  page: number;
  page_size: number;
};

export async function listActivities(params: ActivityQuery, signal?: AbortSignal): Promise<ActivityListResponse> {
  const query = new URLSearchParams();
  for (const sport of params.sports ?? []) query.append("sports", sport);
  for (const activityType of params.activity_types ?? []) query.append("activity_types", activityType);
  for (const tag of params.tags ?? []) query.append("tags", tag);
  for (const equipment of params.equipment ?? []) query.append("equipment", equipment);
  for (const [key, value] of Object.entries(params)) {
    if (["sports", "activity_types", "tags", "equipment"].includes(key) || value === undefined) continue;
    query.set(key, String(value));
  }
  return apiFetch<ActivityListResponse>(`/api/v1/activities?${query.toString()}`, { signal });
}

export async function getActivityFilterOptions(signal?: AbortSignal): Promise<ActivityFilterOptionsResponse> {
  return apiFetch<ActivityFilterOptionsResponse>("/api/v1/activities/filter-options", { signal });
}

export interface EvidenceQuery {
  q?: string;
  topic?: string;
  sport?: string;
  strength?: string;
  applied?: boolean;
}

export type InjuryStatus = components["schemas"]["InjuryStatusResponse"];
export type InjuryReport = components["schemas"]["InjuryReportRequest"];

export async function getInjuryStatus(planId?: number | null, signal?: AbortSignal): Promise<InjuryStatus> {
  const query = planId == null ? "" : `?plan_id=${planId}`;
  return apiFetch<InjuryStatus>(`/api/v1/planning/injury${query}`, { signal });
}

export async function reportInjury(payload: InjuryReport): Promise<InjuryStatus> {
  return apiFetch<InjuryStatus>("/api/v1/planning/injury", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function acceptPlanningAdaptation(planId: number, days = 14) {
  return apiFetch<components["schemas"]["PlanningAdaptationAcceptResponse"]>(
    `/api/v1/planning/plans/${planId}/adaptation/accept?days=${days}`,
    { method: "POST" },
  );
}

export async function clearPlanningAdaptation(planId: number) {
  return apiFetch<components["schemas"]["PlanningAdaptationClearResponse"]>(
    `/api/v1/planning/plans/${planId}/adaptation`,
    { method: "DELETE" },
  );
}

export async function getKnowledgeSummary(signal?: AbortSignal): Promise<KnowledgeSummary> {
  return apiFetch<KnowledgeSummary>("/api/v1/knowledge/summary", { signal });
}

export async function getKnowledgeVocabulary(signal?: AbortSignal): Promise<KnowledgeVocabulary> {
  return apiFetch<KnowledgeVocabulary>("/api/v1/knowledge/vocabulary", { signal });
}

export async function getKnowledgeTopics(signal?: AbortSignal): Promise<KnowledgeTopics> {
  return apiFetch<KnowledgeTopics>("/api/v1/knowledge/topics", { signal });
}

export async function getKnowledgeConflicts(signal?: AbortSignal): Promise<KnowledgeConflicts> {
  return apiFetch<KnowledgeConflicts>("/api/v1/knowledge/conflicts", { signal });
}

export async function getKnowledgeEntries(params: EvidenceQuery, signal?: AbortSignal): Promise<EvidenceListResponse> {
  const query = new URLSearchParams();
  if (params.q) query.set("q", params.q);
  if (params.topic) query.set("topic", params.topic);
  if (params.sport) query.set("sport", params.sport);
  if (params.strength) query.set("strength", params.strength);
  if (params.applied !== undefined) query.set("applied", String(params.applied));
  const suffix = query.toString();
  return apiFetch<EvidenceListResponse>(`/api/v1/knowledge/entries${suffix ? `?${suffix}` : ""}`, { signal });
}

export async function getActivityTypes(includeArchived = false, signal?: AbortSignal): Promise<ActivityTypesResponse> {
  const query = includeArchived ? "?include_archived=true" : "";
  return apiFetch<ActivityTypesResponse>(`/api/v1/activity-types${query}`, { signal });
}

export async function createActivityType(payload: ActivityTypeCreate): Promise<ActivityTypeResponse> {
  return apiFetch<ActivityTypeResponse>("/api/v1/activity-types", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function patchActivityType(activityTypeId: number, payload: ActivityTypePatch): Promise<ActivityTypeResponse> {
  return apiFetch<ActivityTypeResponse>(`/api/v1/activity-types/${activityTypeId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteActivityType(activityTypeId: number): Promise<MetadataDeleteResponse> {
  return apiFetch<MetadataDeleteResponse>(`/api/v1/activity-types/${activityTypeId}`, { method: "DELETE" });
}

export async function getTags(includeArchived = false, signal?: AbortSignal): Promise<TagsResponse> {
  const query = includeArchived ? "?include_archived=true" : "";
  return apiFetch<TagsResponse>(`/api/v1/tags${query}`, { signal });
}

export async function createTag(payload: TagCreate): Promise<TagResponse> {
  return apiFetch<TagResponse>("/api/v1/tags", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function patchTag(tagId: number, payload: TagPatch): Promise<TagResponse> {
  return apiFetch<TagResponse>(`/api/v1/tags/${tagId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteTag(tagId: number): Promise<MetadataDeleteResponse> {
  return apiFetch<MetadataDeleteResponse>(`/api/v1/tags/${tagId}`, { method: "DELETE" });
}

export async function getActivityCalendar(from: string, to: string, signal?: AbortSignal): Promise<ActivityCalendarResponse> {
  const query = new URLSearchParams({ from, to });
  return apiFetch<ActivityCalendarResponse>(`/api/v1/activities/calendar?${query.toString()}`, { signal });
}

export async function getDashboard(from?: string, to?: string, signal?: AbortSignal): Promise<DashboardResponse> {
  const query = new URLSearchParams();
  if (from) query.set("from", from);
  if (to) query.set("to", to);
  return apiFetch<DashboardResponse>(`/api/v1/dashboard${query.toString() ? `?${query.toString()}` : ""}`, { signal });
}

export async function getDashboardPanel(
  panelId: DashboardPanelId,
  from?: string,
  to?: string,
  signal?: AbortSignal,
): Promise<DashboardPanelResponse> {
  const query = new URLSearchParams();
  if (from) query.set("from", from);
  if (to) query.set("to", to);
  return apiFetch<DashboardPanelResponse>(
    `/api/v1/dashboard/panels/${panelId}${query.toString() ? `?${query.toString()}` : ""}`,
    { signal },
  );
}

export async function getDashboardLayout(signal?: AbortSignal): Promise<DashboardLayoutResponse> {
  return apiFetch<DashboardLayoutResponse>("/api/v1/dashboard/layout", { signal });
}

export async function getActivity(activityId: number, signal?: AbortSignal): Promise<ActivityListItem> {
  return apiFetch<ActivityListItem>(`/api/v1/activities/${activityId}`, { signal });
}

export async function getActivityLaps(activityId: number, raw = false, signal?: AbortSignal): Promise<LapsResponse> {
  const query = raw ? "?raw=true" : "";
  return apiFetch<LapsResponse>(`/api/v1/activities/${activityId}/laps${query}`, { signal });
}

export async function getActivitySplits(
  activityId: number,
  km = 1,
  signal?: AbortSignal,
): Promise<AutoSplitsResponse> {
  return apiFetch<AutoSplitsResponse>(
    `/api/v1/activities/${activityId}/splits?km=${km}`,
    { signal },
  );
}

export async function getActivityZones(activityId: number, zoneType?: string, signal?: AbortSignal): Promise<ZonesResponse> {
  const query = zoneType ? `?zone_type=${encodeURIComponent(zoneType)}` : "";
  return apiFetch<ZonesResponse>(`/api/v1/activities/${activityId}/zones${query}`, { signal });
}

export async function getActivityIntensity(
  activityId: number,
  signal?: AbortSignal,
): Promise<ActivityIntensityResponse> {
  return apiFetch<ActivityIntensityResponse>(
    `/api/v1/activities/${activityId}/intensity?max_points=2000`,
    { signal },
  );
}

export async function getActivityRoute(activityId: number, signal?: AbortSignal): Promise<RouteResponse> {
  return apiFetch<RouteResponse>(`/api/v1/activities/${activityId}/route?max_points=2000`, { signal });
}

export async function getActivityStreams(activityId: number, series: string[], signal?: AbortSignal): Promise<StreamsResponse> {
  const query = new URLSearchParams({ series: series.join(","), max_points: "2000" });
  return apiFetch<StreamsResponse>(`/api/v1/activities/${activityId}/streams?${query.toString()}`, { signal });
}

export async function patchActivityAnnotation(activityId: number, payload: components["schemas"]["ActivityAnnotationPatch"]): Promise<ActivityAnnotationResource> {
  return apiFetch<ActivityAnnotationResource>(`/api/v1/activities/${activityId}/annotation`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function replaceActivityTags(activityId: number, tagIds: number[]): Promise<TagReplacementResponse> {
  return apiFetch<TagReplacementResponse>(`/api/v1/activities/${activityId}/tags`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tag_ids: tagIds }),
  });
}

export async function replaceActivityEquipment(activityId: number, equipmentIds: number[]): Promise<EquipmentReplacementResponse> {
  return apiFetch<EquipmentReplacementResponse>(`/api/v1/activities/${activityId}/equipment`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ equipment_ids: equipmentIds }),
  });
}

export async function getPerformanceShape(days = 90, signal?: AbortSignal, asOf?: string): Promise<PerformanceShapeResponse> {
  const query = new URLSearchParams({ days: String(days) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<PerformanceShapeResponse>(`/api/v1/performance/shape?${query.toString()}`, { signal });
}

export async function getPerformanceLoad(days = 90, signal?: AbortSignal, asOf?: string): Promise<PerformanceLoadResponse> {
  const query = new URLSearchParams({ days: String(days) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<PerformanceLoadResponse>(`/api/v1/performance/load?${query.toString()}`, { signal });
}

export async function getPerformanceFitness(days = 90, signal?: AbortSignal, asOf?: string): Promise<PerformanceFitnessResponse> {
  const query = new URLSearchParams({ days: String(days) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<PerformanceFitnessResponse>(`/api/v1/performance/fitness?${query.toString()}`, { signal });
}

export async function getPerformanceRunningForm(days = 90, signal?: AbortSignal, asOf?: string): Promise<RunningFormResponse> {
  const query = new URLSearchParams({ days: String(days) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<RunningFormResponse>(`/api/v1/performance/running-form?${query.toString()}`, { signal });
}

export async function getPerformanceThresholds(days = 365, signal?: AbortSignal, asOf?: string): Promise<ThresholdsResponse> {
  const query = new URLSearchParams({ days: String(days) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<ThresholdsResponse>(`/api/v1/performance/thresholds?${query.toString()}`, { signal });
}

export async function getPerformanceCycling(days = 180, signal?: AbortSignal, asOf?: string): Promise<CyclingResponse> {
  const query = new URLSearchParams({ days: String(days) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<CyclingResponse>(`/api/v1/performance/cycling?${query.toString()}`, { signal });
}

export async function getPrognosis(signal?: AbortSignal, asOf?: string): Promise<PrognosisResponse> {
  const query = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  return apiFetch<PrognosisResponse>(`/api/v1/performance/prognosis${query}`, { signal });
}

export async function getPerformanceCurve(metric: "pace" | "power" | "hr", days = 90, signal?: AbortSignal, asOf?: string): Promise<PerformanceCurveResponse> {
  const query = new URLSearchParams({ metric, days: String(days) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<PerformanceCurveResponse>(`/api/v1/performance/curves?${query.toString()}`, { signal });
}

export async function getRecovery(date?: string, signal?: AbortSignal): Promise<RecoveryResponse> {
  return apiFetch<RecoveryResponse>(date ? `/api/v1/recovery?date=${date}` : "/api/v1/recovery", { signal });
}

export async function getRecoveryHistory(from: string, to: string, signal?: AbortSignal): Promise<RecoveryHistoryResponse> {
  return apiFetch<RecoveryHistoryResponse>(`/api/v1/recovery/history?from=${from}&to=${to}`, { signal });
}
export async function getIntraday(day: string | null, signal?: AbortSignal): Promise<IntradayResponse> {
  // Omitting the date lets the backend answer with the newest day it has,
  // which is not always today: the daily sync runs at 05:30, so between
  // midnight and then "today" has nothing in it yet.
  const query = day ? `?date=${encodeURIComponent(day)}` : "";
  return apiFetch<IntradayResponse>(`/api/v1/wellness/intraday${query}`, { signal });
}

export async function getRaces(signal?: AbortSignal): Promise<RaceListResponse> {
  return apiFetch<RaceListResponse>("/api/v1/races", { signal });
}

export async function createRace(payload: RacePayload): Promise<RaceResource> {
  return apiFetch<RaceResource>("/api/v1/races", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteRace(raceId: number): Promise<{ id: number; deleted: boolean }> {
  return apiFetch(`/api/v1/races/${raceId}`, { method: "DELETE" });
}

export async function putRecoveryNote(date: string, payload: components["schemas"]["DailyNotePayload"]): Promise<components["schemas"]["DailyNoteResponse"]> {
  return apiFetch<components["schemas"]["DailyNoteResponse"]>(`/api/v1/recovery/notes/${date}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function createHealthEvent(payload: components["schemas"]["HealthEventPayload"]): Promise<components["schemas"]["HealthEventResource"]> {
  return apiFetch<components["schemas"]["HealthEventResource"]>("/api/v1/recovery/events", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function patchHealthEvent(eventId: number, payload: components["schemas"]["HealthEventPatch"]): Promise<components["schemas"]["HealthEventResource"]> {
  return apiFetch<components["schemas"]["HealthEventResource"]>(`/api/v1/recovery/events/${eventId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function deleteHealthEvent(eventId: number): Promise<void> {
  await apiFetch<unknown>(`/api/v1/recovery/events/${eventId}`, { method: "DELETE" });
}

export async function getPlanningPlans(signal?: AbortSignal): Promise<PlanningPlansResponse> {
  return apiFetch<PlanningPlansResponse>("/api/v1/planning/plans", { signal });
}

export async function getPlanningPlan(planId: number, signal?: AbortSignal): Promise<PlanningPlanDetailResponse> {
  return apiFetch<PlanningPlanDetailResponse>(`/api/v1/planning/plans/${planId}`, { signal });
}

export async function previewPlanningPlan(payload: PlanningDraftRequest, asOf?: string): Promise<PlanningPreviewResponse> {
  const query = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  return apiFetch<PlanningPreviewResponse>(`/api/v1/planning/plans/preview${query}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function savePlanningDraft(payload: PlanningDraftRequest): Promise<PlanningPlanMutationResponse> {
  return apiFetch<PlanningPlanMutationResponse>("/api/v1/planning/plans", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function activatePlanningPlan(planId: number): Promise<PlanningPlanMutationResponse> {
  return apiFetch<PlanningPlanMutationResponse>(`/api/v1/planning/plans/${planId}/activate`, { method: "POST" });
}

export async function archivePlanningPlan(planId: number): Promise<PlanningPlanMutationResponse> {
  return apiFetch<PlanningPlanMutationResponse>(`/api/v1/planning/plans/${planId}/archive`, { method: "POST" });
}

export async function deletePlanningDraft(planId: number): Promise<PlanningPlanMutationResponse> {
  return apiFetch<PlanningPlanMutationResponse>(`/api/v1/planning/plans/${planId}`, { method: "DELETE" });
}

function planningInsightQuery(asOf?: string, days?: number): string {
  const query = new URLSearchParams();
  if (asOf) query.set("as_of", asOf);
  if (days !== undefined) query.set("days", String(days));
  return query.size ? `?${query.toString()}` : "";
}

export async function getPlanningMenu(planId: number, asOf?: string, days = 14, signal?: AbortSignal): Promise<PlanningMenuResponse> {
  return apiFetch<PlanningMenuResponse>(`/api/v1/planning/plans/${planId}/menu${planningInsightQuery(asOf, days)}`, { signal });
}

export async function getPlanningRoutine(asOf?: string, days = 14, sport?: RoutineSport, signal?: AbortSignal): Promise<RoutineMenuResponse> {
  const query = new URLSearchParams();
  if (asOf) query.set("as_of", asOf);
  query.set("days", String(days));
  if (sport) query.set("sport", sport);
  return apiFetch<RoutineMenuResponse>(`/api/v1/planning/routine?${query.toString()}`, { signal });
}

export async function getRoutineHistory(before?: string, limit = 30, signal?: AbortSignal): Promise<RoutineHistoryResponse> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (before) query.set("before", before);
  return apiFetch<RoutineHistoryResponse>(`/api/v1/planning/routine/history?${query.toString()}`, { signal });
}

export async function adoptRoutineSession(date: string, days = 14): Promise<RoutineSessionResponse> {
  return apiFetch<RoutineSessionResponse>("/api/v1/planning/routine/adopt", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ date, days }) });
}

export async function dropRoutineSession(routineId: number): Promise<{ routine_workout_id: number; deleted: boolean }> {
  return apiFetch(`/api/v1/planning/routine/${routineId}`, { method: "DELETE" });
}

export async function matchRoutineSession(routineId: number, activityId: number | null, confirmed: boolean): Promise<RoutineSessionResponse> {
  return apiFetch<RoutineSessionResponse>(`/api/v1/planning/routine/${routineId}/match`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ activity_id: activityId, confirmed }) });
}

export async function getPlanningReadiness(asOf?: string, signal?: AbortSignal): Promise<PlanningReadinessResponse> {
  return apiFetch<PlanningReadinessResponse>(`/api/v1/planning/readiness${planningInsightQuery(asOf)}`, { signal });
}

export async function getPlanningFeasibility(planId: number, asOf?: string, signal?: AbortSignal): Promise<PlanningFeasibility> {
  return apiFetch<PlanningFeasibility>(`/api/v1/planning/plans/${planId}/feasibility${planningInsightQuery(asOf)}`, { signal });
}

export async function getPlanningAdaptation(planId: number, asOf?: string, days = 14, signal?: AbortSignal): Promise<PlanningAdaptationResponse> {
  return apiFetch<PlanningAdaptationResponse>(`/api/v1/planning/plans/${planId}/adaptation${planningInsightQuery(asOf, days)}`, { signal });
}

export async function getPlanningAdherence(planId: number, asOf?: string, signal?: AbortSignal): Promise<PlanningAdherenceResponse> {
  return apiFetch<PlanningAdherenceResponse>(`/api/v1/planning/plans/${planId}/adherence${planningInsightQuery(asOf)}`, { signal });
}

export async function getPlanningHistory(planId: number, signal?: AbortSignal): Promise<PlanningHistoryResponse> {
  return apiFetch<PlanningHistoryResponse>(`/api/v1/planning/plans/${planId}/history`, { signal });
}

export async function getPlanningCalendar(from: string, to: string, signal?: AbortSignal, planId?: number): Promise<PlanningCalendarResponse> {
  const query = new URLSearchParams({ from, to });
  if (planId !== undefined) query.set("plan_id", String(planId));
  return apiFetch<PlanningCalendarResponse>(`/api/v1/planning/calendar?${query.toString()}`, { signal });
}

export async function confirmPlanningMatch(workoutId: number, activityId: number | null, confirmed: boolean): Promise<PlanningMatchResponse> {
  return apiFetch<PlanningMatchResponse>(`/api/v1/planning/matches/${workoutId}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ activity_id: activityId, confirmed }) });
}

export async function getEquipmentCategories(signal?: AbortSignal): Promise<EquipmentCategoriesResponse> {
  return apiFetch<EquipmentCategoriesResponse>("/api/v1/equipment/categories", { signal });
}

export async function createEquipmentCategory(payload: EquipmentCategoryCreate): Promise<components["schemas"]["EquipmentCategoryResponse"]> {
  return apiFetch<components["schemas"]["EquipmentCategoryResponse"]>("/api/v1/equipment/categories", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function patchEquipmentCategory(categoryId: number, payload: EquipmentCategoryPatch): Promise<components["schemas"]["EquipmentCategoryResponse"]> {
  return apiFetch<components["schemas"]["EquipmentCategoryResponse"]>(`/api/v1/equipment/categories/${categoryId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function createEquipmentItem(payload: EquipmentItemCreate): Promise<EquipmentResponse> {
  return apiFetch<EquipmentResponse>("/api/v1/equipment/items", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function patchEquipment(itemId: number, payload: EquipmentItemPatch): Promise<EquipmentResponse> {
  return apiFetch<EquipmentResponse>(`/api/v1/equipment/items/${itemId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function getReportMetrics(signal?: AbortSignal): Promise<ReportMetricRegistryResponse> {
  return apiFetch<ReportMetricRegistryResponse>("/api/v1/reports/metrics", { signal });
}

export async function getWeeklyVolume(weeks = 12, asOf?: string, signal?: AbortSignal): Promise<WeeklyVolumeResponse> {
  const query = new URLSearchParams({ weeks: String(weeks) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<WeeklyVolumeResponse>(`/api/v1/reports/weekly-volume?${query.toString()}`, { signal });
}

export async function getTrend(payload: Record<string, unknown>, signal?: AbortSignal): Promise<TrendResponse> {
  return apiFetch<TrendResponse>("/api/v1/reports/trend", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal });
}

export async function getHistogram(payload: Record<string, unknown>, signal?: AbortSignal): Promise<HistogramResponse> {
  return apiFetch<HistogramResponse>("/api/v1/reports/histogram", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal });
}

export async function getAnova(payload: Record<string, unknown>, signal?: AbortSignal): Promise<AnovaResponse> {
  return apiFetch<AnovaResponse>("/api/v1/reports/anova", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal });
}

export async function getGroupComparison(payload: Record<string, unknown>, signal?: AbortSignal): Promise<GroupComparisonResponse> {
  return apiFetch<GroupComparisonResponse>("/api/v1/reports/group-comparison", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal });
}

export async function getWeeklyReport(weeks = 16, signal?: AbortSignal, asOf?: string): Promise<WeeklyReportResponse> {
  const query = new URLSearchParams({ weeks: String(weeks) });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<WeeklyReportResponse>(`/api/v1/reports/weekly?${query.toString()}`, { signal });
}

export async function getStatistics(
  from: string,
  to: string,
  frequency: "week" | "month" | "year",
  volumeMetric: "distance" | "time",
  signal?: AbortSignal,
): Promise<StatisticsResponse> {
  const query = new URLSearchParams({ from, to, frequency, volume_metric: volumeMetric });
  return apiFetch<StatisticsResponse>(`/api/v1/reports/statistics?${query.toString()}`, { signal });
}

export async function getPreference(key: string, signal?: AbortSignal): Promise<PreferenceResponse> {
  return apiFetch<PreferenceResponse>(`/api/v1/preferences/${key}`, { signal });
}

export async function putPreference(key: string, value: Record<string, unknown>): Promise<PreferenceResponse> {
  return apiFetch<PreferenceResponse>(`/api/v1/preferences/${key}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value) });
}

export async function getDisplayPreference(signal?: AbortSignal): Promise<DisplayPreferenceResponse> {
  return apiFetch<DisplayPreferenceResponse>("/api/v1/preferences/display", { signal });
}

export async function putDisplayPreference(value: DisplayPreferences): Promise<DisplayPreferenceResponse> {
  return apiFetch<DisplayPreferenceResponse>("/api/v1/preferences/display", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  });
}

export async function getAnalysisPreference(signal?: AbortSignal): Promise<AnalysisPreferenceResponse> {
  return apiFetch<AnalysisPreferenceResponse>("/api/v1/preferences/analysis", { signal });
}

export async function putAnalysisPreference(value: AnalysisPreferences): Promise<AnalysisPreferenceResponse> {
  return apiFetch<AnalysisPreferenceResponse>("/api/v1/preferences/analysis", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  });
}

export async function getSavedViews(signal?: AbortSignal): Promise<SavedViewsResponse> {
  return apiFetch<SavedViewsResponse>("/api/v1/saved-views", { signal });
}

export async function createSavedView(payload: { view_type: "activities" | "report"; name: string; config: ActivitySavedViewConfig | Record<string, unknown>; is_default?: boolean }): Promise<SavedViewResponse> {
  return apiFetch<SavedViewResponse>("/api/v1/saved-views", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
}

export async function updateSavedView(viewId: number, config: ActivitySavedViewConfig | Record<string, unknown>): Promise<SavedViewResponse> {
  return apiFetch<SavedViewResponse>(`/api/v1/saved-views/${viewId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ config }),
  });
}

export async function renameSavedView(viewId: number, name: string): Promise<SavedViewResponse> {
  return apiFetch<SavedViewResponse>(`/api/v1/saved-views/${viewId}/rename`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
}

export async function duplicateSavedView(viewId: number, name: string, isDefault = false): Promise<SavedViewResponse> {
  return apiFetch<SavedViewResponse>(`/api/v1/saved-views/${viewId}/duplicate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, is_default: isDefault }),
  });
}

export async function setDefaultSavedView(viewId: number): Promise<SavedViewResponse> {
  return apiFetch<SavedViewResponse>(`/api/v1/saved-views/${viewId}/default`, { method: "POST" });
}

export async function deleteSavedView(viewId: number): Promise<SavedViewDeleteResponse> {
  return apiFetch<SavedViewDeleteResponse>(`/api/v1/saved-views/${viewId}`, { method: "DELETE" });
}

export async function putDashboardLayout(panels: DashboardPanelLayout[]): Promise<DashboardLayoutResponse> {
  return apiFetch<DashboardLayoutResponse>("/api/v1/dashboard/layout", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ panels }),
  });
}

export async function getNavigationPreferences(): Promise<PreferenceResponse & { value: NavigationPreferences }> {
  return apiFetch<PreferenceResponse & { value: NavigationPreferences }>("/api/v1/preferences/navigation");
}

export async function putNavigationPreferences(value: NavigationPreferences): Promise<PreferenceResponse & { value: NavigationPreferences }> {
  return apiFetch<PreferenceResponse & { value: NavigationPreferences }>("/api/v1/preferences/navigation", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  });
}

export async function getSyncStatus(): Promise<SyncStatusResponse> {
  return apiFetch<SyncStatusResponse>("/api/v1/sync/status");
}

export async function listSyncJobs(
  limit = 50,
  status?: SyncJobStatus,
  signal?: AbortSignal,
): Promise<SyncJobListResponse> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (status) query.set("status", status);
  return apiFetch<SyncJobListResponse>(`/api/v1/sync/jobs?${query.toString()}`, { signal });
}

export async function getSyncJob(jobId: number, signal?: AbortSignal): Promise<SyncJobResponse> {
  return apiFetch<SyncJobResponse>(`/api/v1/sync/jobs/${jobId}`, { signal });
}

export async function submitSyncJob(payload: SyncJobSubmitRequest): Promise<SyncJobResponse> {
  return apiFetch<SyncJobResponse>("/api/v1/sync/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function cancelSyncJob(jobId: number): Promise<SyncJobResponse> {
  return apiFetch<SyncJobResponse>(`/api/v1/sync/jobs/${jobId}/cancel`, { method: "POST" });
}

export async function resumeSyncJob(jobId: number): Promise<SyncJobResponse> {
  return apiFetch<SyncJobResponse>(`/api/v1/sync/jobs/${jobId}/resume`, { method: "POST" });
}

export async function getMeta(signal?: AbortSignal): Promise<MetaResponse> {
  return apiFetch<MetaResponse>("/api/v1/meta", { signal });
}

export async function getSystemHealth(signal?: AbortSignal): Promise<HealthResponseContract> {
  return apiFetch<HealthResponseContract>("/api/v1/health", { signal });
}

export async function rebuildAnalysis(
  dryRun: boolean,
  asOf?: string,
  force = false,
): Promise<AnalysisRebuildResponse> {
  const query = new URLSearchParams({
    dry_run: dryRun ? "true" : "false",
    force: force ? "true" : "false",
  });
  if (asOf) query.set("as_of", asOf);
  return apiFetch<AnalysisRebuildResponse>(`/api/v1/analysis/rebuild?${query.toString()}`, { method: "POST" });
}

export async function uploadImport(
  fileFormat: "fit" | "gpx" | "tcx",
  file: Blob,
  filename: string,
): Promise<ImportResponse> {
  const query = new URLSearchParams({ filename });
  return apiFetch<ImportResponse>(`/api/v1/import/${fileFormat}?${query.toString()}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
}


export async function getAthleteProfile(signal?: AbortSignal): Promise<AthleteProfileResponse> {
  return apiFetch<AthleteProfileResponse>("/api/v1/settings/athlete", { signal });
}

export async function putAthleteProfile(
  payload: AthleteProfilePayload,
): Promise<AthleteProfileResponse> {
  return apiFetch<AthleteProfileResponse>("/api/v1/settings/athlete", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function getBackupSettings(signal?: AbortSignal): Promise<BackupSettingsResponse> {
  return apiFetch<BackupSettingsResponse>("/api/v1/settings/backup", { signal });
}

export async function putBackupSettings(
  payload: BackupSettingsPayload,
): Promise<BackupSettingsResponse> {
  return apiFetch<BackupSettingsResponse>("/api/v1/settings/backup", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

/** The filename the server chose, so the download is named by its timestamp. */
function filenameFromDisposition(header: string | null, fallback: string): string {
  const match = header ? /filename="([^"]+)"/.exec(header) : null;
  return match ? match[1] : fallback;
}

/**
 * Download one file containing a complete backup set.
 *
 * apiFetch is not used here: the response is a gzip stream, not JSON, and
 * parsing it as JSON would both fail and buffer it twice.
 */
export async function downloadBackupArchive(): Promise<string> {
  const response = await fetch(`${apiBase}/api/v1/backup/export`, { method: "POST" });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const message =
      typeof body === "object" && body !== null && "error" in body
        && typeof body.error === "object" && body.error !== null && "message" in body.error
        && typeof body.error.message === "string"
        ? body.error.message
        : `匯出失敗（${response.status}）`;
    throw new ApiError(message, response.status, body);
  }
  const blob = await response.blob();
  const name = filenameFromDisposition(
    response.headers.get("Content-Disposition"),
    "opentrainer-backup.tar.gz",
  );
  const url = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = name;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    // Revoking immediately can cancel the download in some browsers; one turn
    // of the event loop is enough for the click to have been dispatched.
    setTimeout(() => { URL.revokeObjectURL(url); }, 0);
  }
  return name;
}

export async function getBodyMeasurements(
  from: string,
  to: string,
  signal?: AbortSignal,
): Promise<BodyMeasurementListResponse> {
  const query = new URLSearchParams({ from, to });
  return apiFetch<BodyMeasurementListResponse>(
    `/api/v1/body/measurements?${query.toString()}`,
    { signal },
  );
}

export async function putBodyMeasurement(
  measuredOn: string,
  payload: BodyMeasurementPayload,
): Promise<BodyMeasurement> {
  return apiFetch<BodyMeasurement>(`/api/v1/body/measurements/${measuredOn}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteBodyMeasurement(measuredOn: string): Promise<void> {
  await apiFetch<void>(`/api/v1/body/measurements/${measuredOn}`, { method: "DELETE" });
}

export async function createManualActivity(
  payload: ManualActivityPayload,
): Promise<ManualActivityResponse> {
  return apiFetch<ManualActivityResponse>("/api/v1/activities", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
