import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { delay, http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { EquipmentPage } from "../equipment/EquipmentPage";
import { PlanningPage } from "../planning/PlanningPage";
import { ReportsPage } from "../reports/ReportsPage";
import { SettingsPage } from "../settings/SettingsPage";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { server } from "../../test/setup";

function renderPage(page: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter>
          {page}
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

test("planning renders planned workouts and candidate matches", async () => {
  server.use(
    http.get(/\/api\/v1\/planning\/calendar/, () => HttpResponse.json({
      from: "2026-07-06",
      to: "2026-07-12",
      days: [{ date: "2026-07-12", planned: [{ workout_id: 7, workout_type: "tempo", sport: "running", target_load: 70 }], completed: [], matches: [{ workout_id: 7, activity_id: 42, confidence: 0.84, confirmed: false }] }],
    })),
    http.get(/\/api\/v1\/planning\/plans/, () => HttpResponse.json({ items: [], page: 1, page_size: 50, total: 2, active_plan_id: null })),
    http.get(/\/api\/v1\/planning\/readiness/, () => HttpResponse.json({ as_of: "2026-07-12", band: "unknown", score: null, components: {}, drivers: ["insufficient_current_data"], state: "missing", reason: "insufficient_current_data" })),
  );
  renderPage(<PlanningPage />);
  expect(await screen.findByRole("heading", { name: "訓練計畫" })).toBeInTheDocument();
  expect(screen.getByText("節奏")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "確認配對" })).toBeInTheDocument();
});

test("equipment renders mileage progress and active item", async () => {
  server.use(http.get(/\/api\/v1\/equipment\/categories/, () => HttpResponse.json({ items: [{ id: 1, name: "Running shoes", selection_mode: "single", sports: ["running"], items: [{ id: 9, name: "Daily Trainer", brand: "Local", active: true, initial_distance_m: 300000, activity_distance_m: 200000, total_distance_m: 500000, activity_duration_s: 7200, total_duration_s: 10800, max_distance_m: 800000, default_sports: ["running"] }] }] })));
  renderPage(<EquipmentPage />);
  expect(await screen.findByRole("heading", { name: "裝備" })).toBeInTheDocument();
  expect(screen.getByText("Daily Trainer")).toBeInTheDocument();
  expect(screen.getByText(/累計 500\.0 km/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "停用" })).toBeInTheDocument();
});

test("equipment edits lifecycle fields and confirms retirement", async () => {
  const user = userEvent.setup();
  const patches: Array<Record<string, unknown>> = [];
  server.use(
    http.get(/\/api\/v1\/equipment\/categories/, () => HttpResponse.json({
      items: [{
        id: 1,
        name: "Running shoes",
        selection_mode: "single",
        sports: ["running"],
        items: [{
          id: 9,
          category_id: 1,
          category: "Running shoes",
          name: "Daily Trainer",
          brand: "Local",
          active: true,
          initial_distance_m: 0,
          activity_distance_m: 200_000,
          total_distance_m: 200_000,
          activity_duration_s: 7_200,
          total_duration_s: 7_200,
          max_distance_m: 800_000,
          max_duration_s: 360_000,
          purchased_at: "2026-06-01",
          retired_at: null,
          notes: "Blue pair",
          default_sports: ["running"],
        }],
      }],
    })),
    http.patch(/\/api\/v1\/equipment\/items\/9/, async ({ request }) => {
      const body = await request.json() as Record<string, unknown>;
      patches.push(body);
      return HttpResponse.json({
        id: 9,
        category_id: 1,
        category: "Running shoes",
        name: "Daily Trainer",
        brand: "Local",
        active: body.active !== false,
        initial_distance_m: 0,
        activity_distance_m: 200_000,
        total_distance_m: 200_000,
        activity_duration_s: 7_200,
        total_duration_s: 7_200,
        max_distance_m: body.max_distance_m ?? 800_000,
        max_duration_s: body.max_duration_s ?? 360_000,
        purchased_at: body.purchased_at ?? "2026-06-01",
        retired_at: body.active === false ? "2026-07-25" : null,
        notes: body.notes ?? "Blue pair",
        default_sports: body.active === false ? [] : (body.default_sports ?? ["running"]),
      });
    }),
  );

  renderPage(<EquipmentPage />);
  expect(await screen.findByText(/購買日 2026-06-01/)).toBeInTheDocument();
  expect(screen.getByText("Blue pair")).toBeInTheDocument();
  expect(screen.getByText("2 小時 0 分鐘 / 100 小時 0 分鐘")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "編輯" }));
  const editor = within(screen.getByRole("form", { name: "編輯項目 Daily Trainer" }));
  await user.clear(editor.getByRole("spinbutton", { name: "時間上限（小時）" }));
  await user.type(editor.getByRole("spinbutton", { name: "時間上限（小時）" }), "120");
  await user.clear(editor.getByLabelText("購買日期"));
  await user.type(editor.getByLabelText("購買日期"), "2026-06-02");
  await user.clear(editor.getByRole("textbox", { name: "備註" }));
  await user.type(editor.getByRole("textbox", { name: "備註" }), "Revised note");
  await user.click(editor.getByRole("button", { name: "儲存項目" }));
  await waitFor(() => expect(patches[0]).toMatchObject({
    max_duration_s: 432_000,
    purchased_at: "2026-06-02",
    notes: "Revised note",
    default_sports: ["running"],
  }));

  await user.click(screen.getByRole("button", { name: "停用" }));
  expect(screen.getByRole("dialog", { name: "停用裝備？" })).toBeInTheDocument();
  expect(patches).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "確認停用" }));
  await waitFor(() => expect(patches.at(-1)).toEqual({ active: false }));
});

test("retired equipment can be reactivated", async () => {
  const user = userEvent.setup();
  let patchBody: unknown;
  server.use(
    http.get(/\/api\/v1\/equipment\/categories/, () => HttpResponse.json({
      items: [{
        id: 1,
        name: "Running shoes",
        selection_mode: "single",
        sports: ["running"],
        items: [{
          id: 9,
          category_id: 1,
          category: "Running shoes",
          name: "Old Trainer",
          brand: null,
          active: false,
          activity_distance_m: 100_000,
          total_distance_m: 100_000,
          activity_duration_s: 3_600,
          total_duration_s: 3_600,
          retired_at: "2026-07-01",
          default_sports: [],
        }],
      }],
    })),
    http.patch(/\/api\/v1\/equipment\/items\/9/, async ({ request }) => {
      patchBody = await request.json();
      return HttpResponse.json({
        id: 9,
        category_id: 1,
        category: "Running shoes",
        name: "Old Trainer",
        active: true,
        activity_distance_m: 100_000,
        total_distance_m: 100_000,
        activity_duration_s: 3_600,
        total_duration_s: 3_600,
        retired_at: null,
        default_sports: [],
      });
    }),
  );

  renderPage(<EquipmentPage />);
  await user.click(await screen.findByRole("button", { name: "重新啟用" }));
  await waitFor(() => expect(patchBody).toEqual({ active: true, retired_at: null }));
});

test("reports renders descriptive trend, histogram, and groups", async () => {
  const user = userEvent.setup();
  server.use(
    http.get(/\/api\/v1\/reports\/metrics/, () => HttpResponse.json({ items: [{ name: "distance", unit: "m", aggregation: "sum", valid_groups: ["all"] }] })),
    http.post(/\/api\/v1\/reports\/trend/, () => HttpResponse.json({ metric: "distance", unit: "m", aggregation: "sum", group: "all", bucket: "week", points: [{ bucket: "2026-W28", value: 12000, count: 2 }], trend: {}, quality: {} })),
    http.post(/\/api\/v1\/reports\/histogram/, () => HttpResponse.json({ metric: "distance", unit: "m", aggregation: "sum", group: "all", bin_method: "freedman_diaconis", bucket_count: 1, buckets: [{ bucket: "0-10k", lower: 0, upper: 10000, count: 2 }], quality: {} })),
    http.post(/\/api\/v1\/reports\/group-comparison/, () => HttpResponse.json({ metric: "distance", unit: "m", aggregation: "sum", group_by: "sport_group", groups: [{ group: "running", count: 2, median: 6000 }], note: "descriptive_statistics_only", quality: {} })),
    http.get(/\/api\/v1\/reports\/weekly/, () => HttpResponse.json({ from: "2026-04-01", to: "2026-07-12", weeks: 16, algorithm_version: "daily:v2", coverage: { state: "current", ratio: 1, sample_count: 2, expected_count: 2 }, items: [{ week_end: "2026-07-12", distance_km: 12, moving_time_h: 1, activity_count: 2, trimp: 80, ramp_pct: 4, ramp_flag: false, zone_hours: {}, zone_coverage: 0.8 }] })),
    http.get(/\/api\/v1\/reports\/statistics/, () => HttpResponse.json({ from: "2025-07-12", to: "2026-07-12", frequency: "week", volume_metric: "distance", algorithm_version: "daily:v2", coverage: { state: "current", ratio: 1, sample_count: 2, expected_count: 2 }, mileage: [], records: [], sport_distribution: [], group_distribution: [{ key: "run", count: 2, distance_km: 12, moving_time_h: 1, share_pct: 100 }], climbs: [], streaks: { current: 1, longest: 2 }, calendar: [], seasons: [], achievements: [] })),
  );
  renderPage(<ReportsPage />);
  expect(await screen.findByRole("heading", { name: "報告" })).toBeInTheDocument();
  expect(await screen.findByText(/跑步/)).toBeInTheDocument();
  expect(screen.getAllByText("0-10k").length).toBeGreaterThan(0);
  const trendChart = screen.getByRole("group", { name: /報表趨勢圖表/ });
  trendChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("趨勢資料詳細資料")).toBeInTheDocument();
  const histogramChart = screen.getByRole("group", { name: /報表直方圖/ });
  histogramChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("直方圖區間詳細資料")).toBeInTheDocument();
});

test("reports exposes loading, missing, and typed error states", async () => {
  server.use(
    http.get(/\/api\/v1\/reports\/metrics/, async () => { await delay(20); return HttpResponse.json({ items: [{ name: "distance", unit: "km", aggregation: "sum", valid_groups: ["all"] }] }); }),
    http.post(/\/api\/v1\/reports\/trend/, () => HttpResponse.json({ metric: "distance", unit: "km", aggregation: "sum", group: "all", bucket: "week", points: [], trend: {}, quality: {} })),
    http.post(/\/api\/v1\/reports\/histogram/, () => HttpResponse.json({ metric: "distance", unit: "km", aggregation: "sum", group: "all", bin_method: "requested", bucket_count: 0, buckets: [], quality: {} })),
    http.post(/\/api\/v1\/reports\/group-comparison/, () => HttpResponse.json({ metric: "distance", unit: "km", aggregation: "sum", group_by: "sport_group", groups: [], note: "descriptive_statistics_only", quality: {} })),
    http.get(/\/api\/v1\/reports\/weekly/, async () => { await delay(20); return HttpResponse.json({ from: "2026-04-01", to: "2026-07-12", weeks: 16, algorithm_version: "daily:v2", coverage: { state: "missing", sample_count: 0, expected_count: 0, reason: "no_activities_in_window" }, missing_reason: "no_activities_in_window", items: [] }); }),
    http.get(/\/api\/v1\/reports\/statistics/, async () => { await delay(20); return HttpResponse.json({ error: { code: "internal_error", message: "boom", details: {}, request_id: "test" } }, { status: 500 }); }),
  );
  const view = renderPage(<ReportsPage />);
  expect(view.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  expect(await screen.findByText("週報資料不足")).toBeInTheDocument();
  expect(await screen.findByText("統計資料無法載入")).toBeInTheDocument();
});

test("reports applies every toolbar control and exposes rich chart/table details", async () => {
  const user = userEvent.setup();
  const trendPayloads: Array<Record<string, unknown>> = [];
  const histogramPayloads: Array<Record<string, unknown>> = [];
  const statisticsQueries: URL[] = [];
  server.use(
    http.get(/\/api\/v1\/reports\/metrics/, () => HttpResponse.json({
      items: [
        { name: "distance", unit: "km", aggregation: "sum", valid_groups: ["all"] },
        { name: "time", unit: "h", aggregation: "sum", valid_groups: ["all"] },
      ],
    })),
    http.post(/\/api\/v1\/reports\/trend/, async ({ request }) => {
      const body = await request.json() as Record<string, unknown>;
      trendPayloads.push(body);
      return HttpResponse.json({
        metric: body.metric,
        unit: body.metric === "time" ? "h" : "km",
        aggregation: "sum",
        group: "all",
        bucket: body.bucket,
        points: [
          { bucket: "2026-W27", value: 10, count: 2, median: 5, p10: 2, p90: 8 },
          { bucket: "2026-W28", value: 12, count: 3, median: null, p10: null, p90: null },
        ],
        trend: { slope: 0.5 },
        slope_unit: body.slope_unit,
        quality: {},
      });
    }),
    http.post(/\/api\/v1\/reports\/histogram/, async ({ request }) => {
      const body = await request.json() as Record<string, unknown>;
      histogramPayloads.push(body);
      return HttpResponse.json({
        metric: body.metric,
        unit: body.metric === "time" ? "h" : "km",
        aggregation: "sum",
        group: "all",
        bin_method: "requested",
        bucket_count: 2,
        buckets: [
          { bucket: "0-10", lower: 0, upper: 10, count: 0, minimum: null, maximum: null, value: null },
          { bucket: "10-20", lower: 10, upper: 20, count: 3, minimum: 11, maximum: 19, value: 15 },
        ],
        quality: {},
      });
    }),
    http.post(/\/api\/v1\/reports\/group-comparison/, async ({ request }) => {
      const body = await request.json() as Record<string, unknown>;
      return HttpResponse.json({
        metric: body.metric,
        unit: body.metric === "time" ? "h" : "km",
        aggregation: "sum",
        group_by: "sport_group",
        groups: [
          { group: "running", count: 4, minimum: 1, q1: 2, median: 3, mean: 3.2, q3: 4, maximum: 5 },
          { group: "cycling", count: 2, minimum: 2, q1: 3, median: 4, mean: null, q3: 5, maximum: 6 },
          { group: "other", count: 0, minimum: null, q1: null, median: null, mean: null, q3: null, maximum: null },
        ],
        note: "descriptive_statistics_only",
        quality: {},
      });
    }),
    http.get(/\/api\/v1\/reports\/weekly/, () => HttpResponse.json({
      from: "2026-04-01",
      to: "2026-07-12",
      weeks: 16,
      algorithm_version: "daily:v2",
      coverage: { state: "partial", ratio: null, sample_count: 1, expected_count: 2, reason: "activity_coverage_incomplete" },
      items: [{ week_end: "2026-07-12", distance_km: 12, moving_time_h: 1, activity_count: 2, trimp: 80, ramp_pct: null, ramp_flag: true, zone_hours: {}, zone_coverage: null }],
    })),
    http.get(/\/api\/v1\/reports\/statistics/, ({ request }) => {
      statisticsQueries.push(new URL(request.url));
      return HttpResponse.json({
        from: "2025-07-12",
        to: "2026-07-12",
        frequency: new URL(request.url).searchParams.get("frequency"),
        volume_metric: new URL(request.url).searchParams.get("volume_metric"),
        algorithm_version: "daily:v2",
        coverage: { state: "current", ratio: null, sample_count: 2, expected_count: 2 },
        mileage: [{
          period_end: "2026-07-12",
          distance_km: 12,
          moving_time_h: 3,
          count: 2,
          moving_average_distance_km: 10,
          moving_average_time_h: 2.5,
        }],
        records: [{
          distance_key: "5k",
          label: "5 km",
          meters: 5000,
          duration_s: 1500,
          achieved_on: "2026-07-10",
          activity_id: 1,
        }],
        sport_distribution: [{
          key: "running",
          count: 2,
          distance_km: 12,
          moving_time_h: 3,
          share_pct: 100,
        }],
        group_distribution: [{ key: "cycling", count: 2, distance_km: 12, moving_time_h: 3, share_pct: 100 }],
        climbs: [],
        streaks: { current: 1, longest: 2 },
        calendar: [{ date: "2026-07-10", value: 12, iso_week: 28, weekday: 4 }],
        seasons: [
          { year: 2025, day_of_year: 191, cumulative: 400 },
          { year: 2026, day_of_year: 191, cumulative: 500 },
        ],
        achievements: [{
          kind: "badge",
          key: "summer-5k",
          name: "夏季 5K",
          achieved_at: "2026-07-10",
          value: null,
          unit: null,
        }],
      });
    }),
  );
  const view = renderPage(<ReportsPage />);
  expect(await screen.findByText("群組分布（km）")).toBeInTheDocument();
  expect(screen.getByText(/僅提供描述統計/)).toBeInTheDocument();
  expect(screen.getAllByText("資料涵蓋率 0%")).toHaveLength(2);
  expect(screen.getByRole("heading", { name: "每週訓練負荷" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "訓練距離趨勢" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "訓練日曆" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "年度累積比較" })).toBeInTheDocument();
  // Scoped to the selected window, and says so: the same 5 km reads
  // differently here and on the performance page, which uses all history.
  expect(screen.getByText("期間內最佳成績")).toBeInTheDocument();
  expect(screen.getByText(/之間跑出的最好成績/)).toBeInTheDocument();
  expect(screen.getByText("成就與徽章")).toBeInTheDocument();
  const weeklyLoadChart = screen.getByRole("group", { name: /每週訓練負荷圖表/ });
  weeklyLoadChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("每週訓練負荷詳細資料")).toBeInTheDocument();
  const mileageChart = screen.getByRole("group", { name: /訓練距離趨勢圖表/ });
  mileageChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByText("訓練距離趨勢詳細資料")).toBeInTheDocument();

  const trendPoint = view.container.querySelector(".report-chart .chart-point") as SVGCircleElement;
  const histogramBar = view.container.querySelector(".histogram-chart .chart-bar") as SVGRectElement;
  await user.click(trendPoint);
  expect(screen.getByText("趨勢資料詳細資料")).toBeInTheDocument();
  expect(screen.getAllByText("P10").length).toBeGreaterThan(0);
  await user.click(histogramBar);
  expect(screen.getByText("直方圖區間詳細資料")).toBeInTheDocument();

  await user.selectOptions(screen.getByLabelText("指標"), "time");
  await user.selectOptions(screen.getByLabelText("趨勢分組"), "month");
  await user.selectOptions(screen.getByLabelText("斜率單位"), "per_day");
  const bins = screen.getByRole("spinbutton", { name: "直方圖區間數" });
  fireEvent.change(bins, { target: { value: "100" } });
  expect(bins).toHaveValue(50);
  fireEvent.change(bins, { target: { value: "1" } });
  expect(bins).toHaveValue(2);
  await user.click(screen.getByRole("checkbox", { name: "隱藏空區間" }));
  await user.selectOptions(screen.getByLabelText("期間"), "month");
  await user.selectOptions(screen.getByLabelText("訓練量"), "time");

  await waitFor(() => expect(trendPayloads).toContainEqual(expect.objectContaining({
    metric: "time",
    bucket: "month",
    slope_unit: "per_day",
  })));
  await waitFor(() => expect(histogramPayloads).toContainEqual(expect.objectContaining({
    metric: "time",
    bins: 2,
    hide_empty: false,
  })));
  await waitFor(() => expect(statisticsQueries.some((url) =>
    url.searchParams.get("frequency") === "month"
    && url.searchParams.get("volume_metric") === "time")).toBe(true));
  // Volume in hours now appears in both the mileage list and the new
  // period-over-period table, so assert on the table that carries the change.
  expect((await screen.findAllByText("3 小時")).length).toBeGreaterThan(0);
  expect(screen.getByText("各期間與前一期的比較")).toBeInTheDocument();
});

test("settings renders validated preferences and portability links", async () => {
  server.use(
    http.get(/\/api\/v1\/preferences\/display/, () => HttpResponse.json({ key: "display", value: { schema_version: 1, theme: "dark", density: "comfortable", units: "metric" }, reasons: [] })),
    http.get(/\/api\/v1\/preferences\/analysis/, () => HttpResponse.json({ key: "analysis", value: { schema_version: 1, vo2max_correction_factor: 1, marathon_mileage_weeks: 26, marathon_long_run_weeks: 10, marathon_mileage_weight: 2 / 3 }, reasons: [] })),
    http.get(/\/api\/v1\/saved-views/, () => HttpResponse.json({ items: [] })),
    http.get(/\/api\/v1\/meta/, () => HttpResponse.json({ app_version: "0.2.0", schema_version: 24, required_schema_version: 24, migration_required: false, timezone: "Asia/Taipei", latest_sync: null, algorithm_versions: { daily_bundle: "daily-bundle:v2" }, build: { build_id: "0.2.0-abc123def456" }, deployment: { artifact_type: "wheel" } })),
    http.get(/\/api\/v1\/health/, () => HttpResponse.json({ capabilities: { sync: { state: "current", last_success: "2026-07-25T10:00:00Z" }, backup: { state: "current", last_success: "2026-07-19T10:00:00Z" } } })),
  );
  renderPage(<SettingsPage />);
  expect(await screen.findByRole("heading", { name: "設定" })).toBeInTheDocument();
  expect(screen.getByText("本機優先")).toBeInTheDocument();
  expect(await screen.findByText("建置 0.2.0-abc123def456")).toBeInTheDocument();
  expect(screen.getByText(/備份：正常/)).toBeInTheDocument();
  // `download`, not just Content-Disposition: WebKit renders text/csv inline
  // whatever the header says, so Safari users got a page of comma-separated
  // text where every other browser gave them a file. The release browser
  // matrix only runs nightly, so the attribute is asserted here too.
  expect(screen.getByRole("link", { name: "活動 CSV" })).toHaveAttribute("download");
  expect(screen.getByRole("link", { name: "健康 CSV" })).toHaveAttribute("download");
});
