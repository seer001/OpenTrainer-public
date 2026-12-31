import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { delay, http, HttpResponse } from "msw";
import { BrowserRouter } from "react-router-dom";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { PerformancePage } from "./PerformancePage";
import { RecoveryPage } from "../recovery/RecoveryPage";
import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";

function renderPage(page: "performance" | "recovery", focusDomain?: "load" | "fitness" | "running-form" | "thresholds" | "cycling") { const client = new QueryClient({ defaultOptions: { queries: { retry: false } } }); return render(<ThemeProvider><QueryClientProvider client={client}><BrowserRouter>{page === "performance" ? <PerformancePage focusDomain={focusDomain} /> : <RecoveryPage />}</BrowserRouter></QueryClientProvider></ThemeProvider>); }

test("shows performance shape, curves, prognosis, and quality", async () => {
  const user = userEvent.setup();
  server.use(
    http.get(/\/api\/v1\/performance\/shape/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, source: "daily_analysis", algorithm_version: "daily:v2", latest: { ctl: 40, atl: 50, ac_ratio: 1.2, effective_vo2max_shape: 48, marathon_shape: 2 }, points: [{ date: "2026-07-12", ctl: 40 }] })),
    http.get(/\/api\/v1\/performance\/prognosis/, () => HttpResponse.json({ as_of: "2026-07-12", items: [], shape_adjustment: { applied: false }, quality: { level: "insufficient" } })),
    http.get(/\/api\/v1\/performance\/curves/, () => HttpResponse.json({ metric: "pace", unit: "s/km", days: 90, better_direction: "lower", points: [], quality: { level: "insufficient" } })),
    http.get(/\/api\/v1\/performance\/load/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "daily:v2", coverage: { state: "current", ratio: 1, sample_count: 2, expected_count: 2 }, latest: { ctl: 40, atl: 50, tsb: -10, ac_ratio: 1.2, workload_band: "balanced", easy_trimp: 42 }, points: [{ date: "2026-07-11", trimp: 60, ctl: 39, atl: 48, tsb: -9, ac_ratio: 1.1, monotony: 0.4, strain: 120 }, { date: "2026-07-12", trimp: 80, ctl: 40, atl: 50, tsb: -10, ac_ratio: 1.2, monotony: 0.5, strain: 150 }], sport_ctl: [{ date: "2026-07-12", group: "run", ctl: 35 }], relative_trimp: [{ activity_id: 1, trimp: 80, hours: 1, relative_trimp: 80 }] })),
    http.get(/\/api\/v1\/performance\/fitness/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "daily:v2", coverage: { state: "current", ratio: 1, sample_count: 2, expected_count: 2 }, effective_vo2: { estimate: 49, shape: 48, sample_count: 2, correction_factor: 0.98, freshness: "current", algorithm_version: "vo2:v2" }, marathon_shape: { shape_pct: 65, mileage_component: 60, long_run_component: 70, weekly_mileage_km: 42, long_run_completion: 0.8, target_distance_km: 42.195, mileage_weight: 0.6, mileage_window_weeks: 6, long_run_window_weeks: 12, long_run_count: 4, freshness: "current", algorithm_version: "marathon:v2" }, vdot: 50, daniels_paces: [{ zone: "E", seconds_per_km: 300 }], effective_vo2_points: [{ activity_id: 1, date: "2026-07-12", vo2max: 49 }], native_vo2_points: [{ date: "2026-07-12", running: 51, cycling: 48 }], pb_progression: [{ distance_key: "5k", date: "2026-07-12", duration_s: 1500, is_new_pb: true }] })),
    http.get(/\/api\/v1\/performance\/running-form/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "running-form:v1-roll10", coverage: { state: "current", ratio: 1, sample_count: 1, expected_count: 1 }, metric_coverage: [{ metric: "cadence", unit: "spm", state: "current", ratio: 1, sample_count: 1, expected_count: 1 }], provenance: { source_owner: "Garmin activity summary", formula_owner: "opentrainer.analysis.metrics.running_form_trends", method: "last_10_valid_observations_arithmetic_mean", sources: ["activities"], source_date: "2026-07-12" }, points: [{ activity_id: 1, date: "2026-07-12", sport: "running", metric: "cadence", value: 178, rolling_10: 177, unit: "spm" }] })),
    http.get(/\/api\/v1\/performance\/thresholds/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "thresholds:v1-source-precedence", coverage: { state: "current", ratio: 1, sample_count: 1, expected_count: 1 }, metric_coverage: [], provenance: [{ source_owner: "Garmin lactate threshold", formula_owner: "opentrainer.parsers.lactate_threshold", method: "garmin", sources: ["lt_estimates"], source_date: "2026-07-12" }], latest: { running_lthr_bpm: 170, running_lt_pace_s_per_km: 260, running_lt_power_w: 310, dfa_hrvt1_bpm: 150, dfa_hrvt2_bpm: 168 }, points: [{ date: "2026-07-12", method: "garmin", sport: "running", lthr_bpm: 170, quality: "ok" }] })),
    http.get(/\/api\/v1\/performance\/cycling/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "cycling:v1-ftp-precedence", coverage: { state: "current", ratio: 1, sample_count: 1, expected_count: 1 }, component_coverage: [{ metric: "tss_if", unit: "TSS", state: "current", ratio: 1, sample_count: 1, expected_count: 1 }], provenance: [{ source_owner: "Garmin activity summary", formula_owner: "opentrainer.analysis.metrics.tss_weekly", method: "weekly_tss_and_mean_if", sources: ["activities"], source_date: "2026-07-12" }], rides_total: 1, moving_time_h: 2, distance_km: 50, latest_ftp_w: 250, ftp_provenance: { method: "hr_deflection", source_date: "2026-07-12" }, ftp_points: [], weekly_load: [{ week_end: "2026-07-12", tss: 80, if_mean: 0.8, rides: 1, tss_coverage: 1 }], zones: [{ week_end: "2026-07-12", zone_index: 2, hours: 1 }], volume: [{ week_end: "2026-07-12", distance_km: 50, moving_time_h: 2, ride_count: 1, moving_average_distance_km: 50, moving_average_time_h: 2 }] })),
  );
  server.use(http.get(/\/api\/v1\/performance\/curves(?:\?|$)/, () => HttpResponse.json({ metric: "pace", unit: "s/km", days: 90, better_direction: "lower", points: [{ duration_s: 300, best_value: 300, value: 300, coverage: 1, activity_id: 1, date: "2026-07-12", distance_m: 5000 }], quality: { level: "current" } })));
  renderPage("performance"); expect(await screen.findByRole("heading", { name: "表現趨勢" })).toBeInTheDocument(); expect(screen.getByText("預測資料不足")).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "跑步姿勢與效率" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "乳酸閾值與 DFA HRVT" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "單車表現" })).toBeInTheDocument();
  expect(screen.getAllByText("178 spm").length).toBeGreaterThan(0);
  expect(screen.getByText("250 W")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "步頻趨勢" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "心率閾值趨勢" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "每週 TSS" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "每週騎乘時間" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "每日 TRIMP" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "VO₂max 比較" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "個人最佳進展" })).toBeInTheDocument();
  const cadenceChart = screen.getByRole("group", { name: /步頻趨勢圖表/ });
  cadenceChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("步頻趨勢詳細資料")).toBeInTheDocument();
  const trimpChart = screen.getByRole("group", { name: /每日 TRIMP圖表/ });
  trimpChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("每日 TRIMP詳細資料")).toBeInTheDocument();
  expect(screen.getAllByText("持續時間", { exact: true }).length).toBeGreaterThan(0);
  screen.getByRole("group", { name: /CTL ATL TSB 圖表/ }).focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("CTL 詳細資料")).toBeInTheDocument();
  await user.selectOptions(screen.getByRole("combobox", { name: "分析期間" }), "180");
  expect(await screen.findByRole("heading", { name: "180 天最佳表現曲線" })).toBeInTheDocument();
});

test("shows independent loading, missing, and typed error states", async () => {
  server.use(
    http.get(/\/api\/v1\/performance\/shape/, async () => { await delay(20); return HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, source: "daily_analysis", algorithm_version: "daily:v2", latest: { ctl: 40 }, points: [] }); }),
    http.get(/\/api\/v1\/performance\/prognosis/, async () => { await delay(20); return HttpResponse.json({ as_of: "2026-07-12", items: [], shape_adjustment: {}, quality: { reason: "no_run_bests" } }); }),
    http.get(/\/api\/v1\/performance\/curves/, async () => { await delay(20); return HttpResponse.json({ metric: "pace", unit: "s/km", days: 90, better_direction: "lower", points: [], quality: {} }); }),
    http.get(/\/api\/v1\/performance\/load/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "daily:v2", coverage: { state: "missing", sample_count: 0, expected_count: 0, reason: "no_heart_rate_activities" }, missing_reason: "no_heart_rate_activities", latest: null, points: [], sport_ctl: [], relative_trimp: [] })),
    http.get(/\/api\/v1\/performance\/fitness/, () => HttpResponse.json({ error: { code: "internal_error", message: "boom", details: {}, request_id: "test" } }, { status: 500 })),
    http.get(/\/api\/v1\/performance\/running-form/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "running-form:v1-roll10", coverage: { state: "missing", ratio: 0, sample_count: 0, expected_count: 2, reason: "running_dynamics_not_provided" }, metric_coverage: [], missing_reason: "running_dynamics_not_provided", provenance: { source_owner: "Garmin activity summary", formula_owner: "opentrainer.analysis.metrics.running_form_trends", method: "last_10_valid_observations_arithmetic_mean", sources: ["activities"] }, points: [] })),
    http.get(/\/api\/v1\/performance\/thresholds/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "thresholds:v1-source-precedence", coverage: { state: "partial", ratio: 0.5, sample_count: 1, expected_count: 2, reason: "threshold_coverage_incomplete" }, metric_coverage: [], provenance: [], latest: {}, points: [{ date: "2026-07-12", method: "garmin", sport: "running", lthr_bpm: 170 }] })),
    http.get(/\/api\/v1\/performance\/cycling/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "cycling:v1-ftp-precedence", coverage: { state: "partial", ratio: 0, sample_count: 0, expected_count: 1, reason: "cycling_tss_coverage_incomplete" }, component_coverage: [{ metric: "tss_if", unit: "TSS", state: "missing", ratio: 0, sample_count: 0, expected_count: 1, reason: "cycling_tss_not_provided" }], provenance: [], rides_total: 1, moving_time_h: 2, distance_km: 0, latest_ftp_w: null, ftp_provenance: { method: "none" }, ftp_points: [], weekly_load: [{ week_end: "2026-07-12", tss: 0, if_mean: null, rides: 1, tss_coverage: 0 }], zones: [], volume: [{ week_end: "2026-07-12", distance_km: 0, moving_time_h: 2, ride_count: 1, moving_average_distance_km: 0, moving_average_time_h: 2 }] })),
  );
  const view = renderPage("performance");
  expect(view.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  expect(await screen.findByText("負荷資料不足")).toBeInTheDocument();
  expect(await screen.findByText("體能分析無法載入")).toBeInTheDocument();
  expect(await screen.findByText("跑步姿勢資料不足")).toBeInTheDocument();
  expect(screen.getByText("閾值資料涵蓋不完整")).toBeInTheDocument();
  expect(screen.getAllByText("自行車 TSS 資料涵蓋不完整").length).toBeGreaterThan(0);
});

test("renders a focused running-form route without unrelated domain queries", async () => {
  server.use(
    http.get(/\/api\/v1\/performance\/shape/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, source: "daily_analysis", algorithm_version: "daily:v2", latest: { ctl: 40 }, points: [] })),
    http.get(/\/api\/v1\/performance\/running-form/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "running-form:v1-roll10", coverage: { state: "missing", ratio: 0, sample_count: 0, expected_count: 1, reason: "running_dynamics_not_provided" }, metric_coverage: [], missing_reason: "running_dynamics_not_provided", provenance: { source_owner: "Garmin activity summary", formula_owner: "opentrainer.analysis.metrics.running_form_trends", method: "last_10_valid_observations_arithmetic_mean", sources: ["activities"] }, points: [] })),
  );

  renderPage("performance", "running-form");

  expect(await screen.findByRole("heading", { level: 1, name: "跑步姿勢與效率" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 2, name: "跑步姿勢與效率" })).toBeInTheDocument();
  expect(await screen.findByText("跑步姿勢資料不足")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Shape" })).not.toBeInTheDocument();
});

test("focused fitness route includes its race prognosis state", async () => {
  server.use(
    http.get(/\/api\/v1\/performance\/shape/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, source: "daily_analysis", algorithm_version: "daily:v2", latest: { ctl: 40 }, points: [] })),
    http.get(/\/api\/v1\/performance\/fitness/, () => HttpResponse.json({ from: "2026-04-14", to: "2026-07-12", as_of: "2026-07-12", days: 90, algorithm_version: "daily:v2", coverage: { state: "missing", sample_count: 0, expected_count: 0, reason: "no_eligible_runs" }, missing_reason: "no_eligible_runs", effective_vo2: { estimate: null, shape: null, sample_count: 0, correction_factor: 1, freshness: "missing", algorithm_version: "vo2:v2" }, marathon_shape: { shape_pct: 0, mileage_component: 0, long_run_component: 0, weekly_mileage_km: 0, long_run_completion: 0, target_distance_km: 42.195, mileage_weight: 0.6, mileage_window_weeks: 6, long_run_window_weeks: 12, long_run_count: 0, freshness: "missing", algorithm_version: "marathon:v2" }, vdot: null, daniels_paces: [], effective_vo2_points: [], native_vo2_points: [], pb_progression: [] })),
    http.get(/\/api\/v1\/performance\/prognosis/, () => HttpResponse.json({ as_of: "2026-07-12", items: [], shape_adjustment: { applied: false }, quality: { reason: "no_run_bests" } })),
  );

  renderPage("performance", "fitness");

  expect(await screen.findByRole("heading", { level: 1, name: "體能與成績預測" })).toBeInTheDocument();
  expect(await screen.findByText("體能資料不足")).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 2, name: "成績預測" })).toBeInTheDocument();
  expect(await screen.findByText("預測資料不足")).toBeInTheDocument();
});

test("does not mislabel a server failure as rebuild-required", async () => {
  server.use(
    http.get(/\/api\/v1\/performance\/shape/, () => HttpResponse.json({ error: { code: "internal_error", message: "boom", details: {} } }, { status: 500 })),
    http.get(/\/api\/v1\/performance\/prognosis/, () => HttpResponse.json({ as_of: "2026-07-13", items: [], shape_adjustment: {}, quality: {} })),
    http.get(/\/api\/v1\/performance\/curves/, () => HttpResponse.json({ metric: "pace", unit: "s/km", days: 90, better_direction: "lower", points: [], quality: {} })),
  );

  renderPage("performance");

  expect(await screen.findByText("API 暫時無法完成請求")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "先執行分析試跑" })).not.toBeInTheDocument();
});

test("offers the guarded rebuild flow only for a typed stale snapshot", async () => {
  server.use(
    http.get(/\/api\/v1\/performance\/shape/, () => HttpResponse.json({ error: { code: "analysis_snapshot_stale", message: "stale", details: { reasons: ["source_data_changed"] } } }, { status: 409 })),
    http.get(/\/api\/v1\/performance\/prognosis/, () => HttpResponse.json({ as_of: "2026-07-13", items: [], shape_adjustment: {}, quality: {} })),
    http.get(/\/api\/v1\/performance\/curves/, () => HttpResponse.json({ metric: "pace", unit: "s/km", days: 90, better_direction: "lower", points: [], quality: {} })),
  );

  renderPage("performance");

  expect(await screen.findByText("分析快照已過期")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "先執行分析試跑" })).toBeInTheDocument();
});

test("shows unknown/insufficient recovery without a fake score", async () => {
  server.use(http.get(/\/api\/v1\/recovery(?:\?|$)/, () => HttpResponse.json({ date: "2026-07-12", status: { score: null, light: "unknown", components: {}, freshness: {}, missing_reasons: ["rhr:missing"] }, note: null, health_events: [] })), http.get(/\/api\/v1\/recovery\/history/, () => HttpResponse.json({ from: "2026-06-13", to: "2026-07-12", points: [], source: "daily_analysis" })));
  renderPage("recovery"); expect(await screen.findByRole("heading", { name: "恢復" })).toBeInTheDocument(); expect(screen.getByText("—")).toBeInTheDocument(); expect(screen.getByText("恢復資料不足")).toBeInTheDocument();
});

test("exposes recovery loading and partial freshness without imputing data", async () => {
  server.use(
    http.get(/\/api\/v1\/recovery(?:\?|$)/, async () => {
      await new Promise(() => undefined);
      return HttpResponse.json({});
    }),
    http.get(/\/api\/v1\/recovery\/history/, async () => {
      await new Promise(() => undefined);
      return HttpResponse.json({});
    }),
  );
  const pending = renderPage("recovery");
  expect(pending.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  pending.unmount();

  server.resetHandlers();
  server.use(
    http.get(/\/api\/v1\/recovery(?:\?|$)/, () => HttpResponse.json({
      date: "2026-07-12",
      status: {
        score: 70,
        light: "yellow",
        components: { rhr: 75, hrv: 60, sleep: null },
        freshness: { rhr: "current", hrv: "stale", sleep: "missing" },
        missing_reasons: ["sleep:missing"],
      },
      note: null,
      health_events: [],
    })),
    http.get(/\/api\/v1\/recovery\/history/, () => HttpResponse.json({
      from: "2026-06-13",
      to: "2026-07-12",
      points: [{ date: "2026-07-12", resting_hr_bpm: 50 }],
      source: "daily_analysis",
    })),
  );
  renderPage("recovery");
  expect(await screen.findByText("已過期")).toBeInTheDocument();
  expect(screen.getByText("缺少資料")).toBeInTheDocument();
  expect(screen.getByText(/缺少睡眠資料/)).toBeInTheDocument();
});

test("distinguishes typed stale recovery from an unexpected server failure", async () => {
  const history = {
    from: "2026-06-13",
    to: "2026-07-12",
    points: [],
    source: "daily_analysis",
  };
  server.use(
    http.get(/\/api\/v1\/recovery(?:\?|$)/, () => HttpResponse.json({
      error: {
        code: "analysis_snapshot_stale",
        message: "stale",
        details: { reasons: ["source_data_changed"] },
        request_id: "recovery-state-test",
      },
    }, { status: 409 })),
    http.get(/\/api\/v1\/recovery\/history/, () => HttpResponse.json(history)),
  );
  const typed = renderPage("recovery");
  expect(await screen.findByText("分析快照已過期")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "先執行分析試跑" })).toBeInTheDocument();
  typed.unmount();

  server.resetHandlers();
  server.use(
    http.get(
      /\/api\/v1\/recovery(?:\?|$)/,
      () => HttpResponse.text("not-json", { status: 500 }),
    ),
    http.get(/\/api\/v1\/recovery\/history/, () => HttpResponse.json(history)),
  );
  renderPage("recovery");
  expect(await screen.findByText("API 暫時無法完成請求")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "先執行分析試跑" })).not.toBeInTheDocument();
});

test("maps recovery light and allows clearing an existing note", async () => {
  const user = userEvent.setup();
  let savedBody: unknown;
  server.use(
    http.get(/\/api\/v1\/recovery(?:\?|$)/, () => HttpResponse.json({
      date: "2026-07-12",
      status: { score: 82, light: "red", components: { rhr: 50 }, freshness: { rhr: "current" }, missing_reasons: [] },
      note: { date: "2026-07-12", mental_state: 3, fatigue: 2, stress: 4, soreness: 1, note: "old note", updated_at: "2026-07-12T01:00:00Z" },
      health_events: [],
    })),
    http.get(/\/api\/v1\/recovery\/history(?:\?|$)/, () => HttpResponse.json({ from: "2026-06-13", to: "2026-07-12", points: [], source: "daily_analysis" })),
    http.put(/\/api\/v1\/recovery\/notes\//, async ({ request }) => {
      savedBody = await request.json();
      return HttpResponse.json({ date: "2026-07-12", note: "", updated_at: "2026-07-12T02:00:00Z" });
    }),
  );

  renderPage("recovery");
  expect(await screen.findByRole("heading", { name: "恢復" })).toBeInTheDocument();
  expect(screen.getAllByText("警示").length).toBeGreaterThanOrEqual(2);
  const note = screen.getByRole("textbox", { name: "每日恢復紀錄" });
  expect(note).toHaveValue("old note");
  expect(screen.getByRole("spinbutton", { name: "心理狀態" })).toHaveValue(3);
  expect(screen.getByRole("spinbutton", { name: "疲勞" })).toHaveValue(2);
  await user.clear(note);
  await user.click(screen.getByRole("button", { name: "儲存紀錄" }));
  expect(await screen.findByText("每日紀錄已儲存")).toBeInTheDocument();
  expect(screen.getByText("分析快照已過期")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "先執行分析試跑" })).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "每日恢復紀錄" })).toBeInTheDocument();
  expect(note).toHaveValue("");
  expect(savedBody).toEqual({ mental_state: 3, fatigue: 2, stress: 4, soreness: 1, note: "" });
});

test("renders complete recovery trends with gaps and confirms event deletion", async () => {
  const user = userEvent.setup();
  let deleted = false;
  server.use(
    http.get(/\/api\/v1\/recovery(?:\?|$)/, () => HttpResponse.json({
      date: "2026-07-12",
      status: { score: 82, light: "green", components: { rhr: 80, hrv: 75 }, freshness: { rhr: "current", hrv: "current" }, missing_reasons: [] },
      note: null,
      health_events: [{ id: 7, event_type: "injury", start_date: "2026-07-11", end_date: null, severity: 2, body_part: "calf", title: "小腿緊繃", notes: null, created_at: "2026-07-11T00:00:00Z", updated_at: "2026-07-11T00:00:00Z" }],
    })),
    http.get(/\/api\/v1\/recovery\/history(?:\?|$)/, () => HttpResponse.json({
      from: "2026-07-10",
      to: "2026-07-12",
      source: "daily_analysis+wellness+hrv_nightly+weight_log",
      points: [
        { date: "2026-07-10", score: 80, light: "green", resting_hr_bpm: 50, hrv_last_night_ms: 55, hrv_weekly_avg_ms: 52, sleep_duration_h: 8, sleep_debt_h: 0, weight_kg: 70.2, body_fat_pct: 18.1, algorithm_version: "daily:v2" },
        { date: "2026-07-11", score: null, light: "unknown", resting_hr_bpm: null, hrv_last_night_ms: null, hrv_weekly_avg_ms: null, sleep_duration_h: null, sleep_debt_h: null, weight_kg: null, body_fat_pct: null, algorithm_version: null },
        { date: "2026-07-12", score: 82, light: "green", resting_hr_bpm: 52, hrv_last_night_ms: 58, hrv_weekly_avg_ms: 53, sleep_duration_h: 7.5, sleep_debt_h: 0.5, weight_kg: 70, body_fat_pct: 18, algorithm_version: "daily:v2" },
      ],
    })),
    http.delete(/\/api\/v1\/recovery\/events\/7/, () => {
      deleted = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );

  const view = renderPage("recovery");
  expect(await screen.findByRole("heading", { name: "30 天生理趨勢" })).toBeInTheDocument();
  for (const name of ["靜息心率", "HRV", "睡眠時間", "睡眠債", "體重", "體脂率"]) {
    expect(screen.getByRole("heading", { name })).toBeInTheDocument();
  }
  const rhrPath = view.container.querySelector<SVGPathElement>("[data-series='resting_hr_bpm']");
  expect(rhrPath?.getAttribute("d")?.match(/M/g)).toHaveLength(2);
  expect(rhrPath?.getAttribute("d")).not.toContain("L");
  expect(screen.getByText(/資料缺口保留為斷線/)).toBeInTheDocument();

  const rhrChart = screen.getByRole("group", { name: /靜息心率趨勢圖/ });
  rhrChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("靜息心率詳細資料")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "刪除" }));
  expect(screen.getByRole("dialog", { name: "刪除健康事件？" })).toBeInTheDocument();
  expect(deleted).toBe(false);
  await user.click(screen.getByRole("button", { name: "確認刪除" }));
  expect(await screen.findByText("健康事件已刪除")).toBeInTheDocument();
  expect(deleted).toBe(true);
});
