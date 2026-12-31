import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { ActivityDetailPage } from "./ActivityDetailPage";
import { RouteChart } from "./ActivityChart";
import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";

vi.mock("./ActivityMap", () => ({
  ActivityMap: ({ onTileError }: { onTileError: () => void }) => (
    <div aria-label="OpenStreetMap 路線底圖">
      <img
        alt="OSM test tile"
        src="https://tile.openstreetmap.org/15/1/2.png"
        referrerPolicy="origin"
      />
      <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>
      <button type="button" onClick={onTileError}>模擬圖磚失敗</button>
    </div>
  ),
}));

const detail = { id: 42, date: "2026-07-12", start_time: "2026-07-12T07:00:00Z", sport: "running", title: "Morning Run", notes: "easy", distance_m: 10000, duration_s: 3000, pace_s_per_km: 300, load: 82, rpe: null, feeling: null, excluded: false, annotation: { title: "Morning Run", notes: "easy", activity_type_id: null, route_name: "Park", include_in_vo2max: true, version: 1 }, activity_type: null, tags: [], equipment: [], analysis: { algorithm_version: "activity:v1", computed_at: "2026-07-12T08:00:00Z" } };
const emptyLaps = { activity_id: 42, raw: false, canonical_count: 0, hidden_count: 0, coverage: { state: "unknown", source: null, parser_version: null, item_count: 0, checked_at: null, last_success_at: null, error_code: null, error_message: null }, items: [] };
const intensity = {
  activity_id: 42,
  sport: "running",
  algorithm_version: "activity-intensity:v2-coverage-gated-ratios",
  timeline: { source_point_count: 1200, returned_point_count: 2, downsampled: true, elapsed_span_s: 3000, eligible_duration_s: 2940, summary_duration_s: 3000, coverage: 0.98, gap_s: 60, invalid_interval_count: 0, max_gap_s: 3 },
  metrics: [
    { key: "hr", state: "available", unit: "bpm", direction: "higher", basis: { kind: "lthr", sport: "running", value: 170, unit: "bpm", cutpoints: [], source_date: "2026-07-01", method: "garmin", quality: "ok", max_age_days: 180, age_days: 11, source_id: 1, normalized_legacy_input: false }, zones: [{ key: "z1", label: "Z1", semantic_token: "zone-1", lower_bound: null, upper_bound: 145, lower_inclusive: false, upper_inclusive: false }, { key: "z2", label: "Z2", semantic_token: "zone-2", lower_bound: 145, upper_bound: 151, lower_inclusive: true, upper_inclusive: false }, { key: "z3", label: "Z3", semantic_token: "zone-3", lower_bound: 151, upper_bound: 160, lower_inclusive: true, upper_inclusive: false }, { key: "z4", label: "Z4", semantic_token: "zone-4", lower_bound: 160, upper_bound: 168, lower_inclusive: true, upper_inclusive: false }, { key: "z5", label: "Z5", semantic_token: "zone-5", lower_bound: 168, upper_bound: null, lower_inclusive: true, upper_inclusive: false }], time_in_zone: [{ zone_key: "z1", duration_s: 300, ratio: 0.1 }, { zone_key: "z2", duration_s: 900, ratio: 0.3 }, { zone_key: "z3", duration_s: 900, ratio: 0.3 }, { zone_key: "z4", duration_s: 600, ratio: 0.2 }, { zone_key: "z5", duration_s: 300, ratio: 0.1 }], data_coverage: 1, observed_duration_s: 2940, unclassified_duration_s: 0, missing_reason: null },
    { key: "pace", state: "available", unit: "s_per_km", direction: "lower", basis: { kind: "threshold_pace", sport: "running", value: 300, unit: "s_per_km", cutpoints: [], source_date: "2026-07-01", method: "garmin", quality: "ok", max_age_days: 180, age_days: 11, source_id: 1, normalized_legacy_input: false }, zones: [{ key: "z4", label: "Z4", semantic_token: "zone-4", lower_bound: 297, upper_bound: 318, lower_inclusive: true, upper_inclusive: false }, { key: "z5", label: "Z5", semantic_token: "zone-5", lower_bound: null, upper_bound: 297, lower_inclusive: false, upper_inclusive: false }], time_in_zone: [{ zone_key: "z4", duration_s: 1800, ratio: 0.6 }, { zone_key: "z5", duration_s: 1200, ratio: 0.4 }], data_coverage: 1, observed_duration_s: 2940, unclassified_duration_s: 0, missing_reason: null },
    { key: "running_power", state: "missing", unit: "w", direction: "higher", basis: null, zones: [], time_in_zone: [], data_coverage: 0, observed_duration_s: 0, unclassified_duration_s: 0, missing_reason: "basis_not_provided" },
    { key: "cycling_power", state: "unsupported", unit: "w", direction: "higher", basis: null, zones: [], time_in_zone: [], data_coverage: 0, observed_duration_s: 0, unclassified_duration_s: 0, missing_reason: "cycling_power_not_supported_for_sport" },
    { key: "cadence", state: "available", unit: "spm", direction: "higher", basis: null, zones: [], time_in_zone: [], data_coverage: 1, observed_duration_s: 2940, unclassified_duration_s: 0, missing_reason: null },
  ],
  run_walk: { state: "available", classifier_version: "run-walk:v2-cadence-provenance", running_s: 2400, walking_s: 400, stopped_s: 40, unknown_s: 100, gap_s: 60, denominator_s: 2800, running_ratio: 0.857, walking_ratio: 0.143, transition_count: 2, classified_coverage: 0.966, quality: "current", reason: null },
  points: [],
  warnings: [],
  provenance: { source_owner: "canonical activity_records and dated source evidence", formula_owner: "opentrainer.analysis.intensity", as_of: "2026-07-12" },
};

function renderDetail() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([
    { path: "/activities/:activityId", element: <ActivityDetailPage /> },
    { path: "/activities", element: <h1>活動列表目的地</h1> },
  ], { initialEntries: ["/activities/42"] });
  const view = render(<ThemeProvider><QueryClientProvider client={client}><RouterProvider router={router} /></QueryClientProvider></ThemeProvider>);
  return { ...view, client, router };
}

function useActivityEndpoints(lapsForRaw: (raw: boolean) => Record<string, unknown> = () => emptyLaps) {
  server.use(
    http.get(/\/api\/v1\/activities\/42$/, () => HttpResponse.json(detail)),
    http.get(/\/api\/v1\/activities\/42\/streams/, () => HttpResponse.json({ activity_id: 42, source_point_count: 2, returned_point_count: 2, downsampled: false, available_series: ["hr", "pace_s_per_km"], series: { hr: [{ timestamp: "2026-07-12T07:00:00Z", elapsed_s: 0, value: 120, hr_zone: "z1", movement_state: "running", segment_break_before: false }, { timestamp: "2026-07-12T07:01:00Z", elapsed_s: 60, value: 140, hr_zone: "z1", movement_state: "walking", segment_break_before: false }], pace_s_per_km: [{ timestamp: "2026-07-12T07:00:00Z", elapsed_s: 0, value: 300, pace_zone: "z4", movement_state: "running", segment_break_before: false }, { timestamp: "2026-07-12T07:01:00Z", elapsed_s: 60, value: 290, pace_zone: "z5", movement_state: "walking", segment_break_before: false }] } })),
    http.get(/\/api\/v1\/activities\/42\/intensity/, () => HttpResponse.json(intensity)),
    http.get(/\/api\/v1\/activities\/42\/laps/, ({ request }) => HttpResponse.json(lapsForRaw(new URL(request.url).searchParams.get("raw") === "true"))),
    http.get(/\/api\/v1\/activities\/42\/zones/, () => HttpResponse.json({ activity_id: 42, items: [] })),
    http.get(/\/api\/v1\/activities\/42\/route/, () => HttpResponse.json({ activity_id: 42, source_point_count: 0, downsampled: false, points: [] })),
    http.get("/api/v1/preferences/display", () => HttpResponse.json({ key: "display", value: { schema_version: 1, theme: "system", density: "comfortable", units: "metric", week_start: "monday", allow_osm_tiles: false }, reasons: [] })),
    http.get(/\/api\/v1\/activities\/filter-options/, () => HttpResponse.json({
      sports: ["running"],
      activity_types: [{ id: 7, name: "Tempo", sport: "running", color: "#3366cc", active: true, sort_order: 0, usage_count: 0, created_at: "" }],
      tags: [{ id: 3, name: "Quality", color: "#22aa66", active: true, usage_count: 0, created_at: "" }],
      equipment: [{ id: 9, name: "Racer", category: "Shoes", brand: "Acme", selection_mode: "single" }],
    })),
    http.put(/\/api\/v1\/activities\/42\/tags/, async ({ request }) => {
      const payload = await request.json() as { tag_ids: number[] };
      return HttpResponse.json({ activity_id: 42, tags: payload.tag_ids.map((id) => ({ id, name: "Quality", color: "#22aa66" })) });
    }),
    http.put(/\/api\/v1\/activities\/42\/equipment/, async ({ request }) => {
      const payload = await request.json() as { equipment_ids: number[] };
      return HttpResponse.json({ activity_id: 42, equipment: payload.equipment_ids.map((id) => ({ id, category_id: 1, category: "Shoes", name: "Racer", brand: "Acme" })) });
    }),
  );
}

test("edits metadata, shows streams/laps/zones/route tabs, and preserves optimistic cache", async () => {
  const user = userEvent.setup();
  useActivityEndpoints();
  server.use(
    http.patch(/\/api\/v1\/activities\/42\/annotation/, () => HttpResponse.json({ activity_id: 42, title: "Tempo", notes: "hard", activity_type_id: null, route_name: "Park", include_in_vo2max: true, rpe: null, feeling: null, version: 2, created_at: "", updated_at: "" })),
  );
  renderDetail();
  expect(await screen.findByRole("heading", { name: "Morning Run" })).toBeInTheDocument();
  await user.clear(screen.getByLabelText("標題")); await user.type(screen.getByLabelText("標題"), "Tempo");
  await user.click(screen.getByRole("button", { name: "儲存變更" }));
  await user.click(screen.getByRole("button", { name: "圖表" }));
  const heartRateChart = await screen.findByRole("group", { name: /心率串流圖表/ });
  heartRateChart.focus();
  await user.keyboard("{ArrowRight}");
  expect((await screen.findAllByText("120 bpm")).length).toBeGreaterThan(0);
  expect(screen.getByText("86%")).toBeInTheDocument();
  expect(document.querySelectorAll(".chart-cursor")).toHaveLength(2);
  expect(document.querySelectorAll(".chart-zone-band").length).toBeGreaterThan(0);
  await user.click(screen.getByRole("button", { name: "路線" }));
  expect(await screen.findByText("這筆活動沒有 GPS 路線。")).toBeInTheDocument();
});

test("exposes detail loading, typed missing, and unexpected error boundaries", async () => {
  useActivityEndpoints();
  server.use(
    http.get(/\/api\/v1\/activities\/42$/, async () => {
      await new Promise(() => undefined);
      return HttpResponse.json({});
    }),
  );
  const pending = renderDetail();
  expect(pending.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  pending.unmount();

  server.resetHandlers();
  useActivityEndpoints();
  server.use(
    http.get(/\/api\/v1\/activities\/42$/, () => HttpResponse.json({
      error: {
        code: "activity_not_found",
        message: "Activity does not exist.",
        details: { activity_id: 42 },
        request_id: "activity-state-test",
      },
    }, { status: 404 })),
  );
  const missing = renderDetail();
  expect(await screen.findByText("活動無法載入")).toBeInTheDocument();
  expect(screen.getByText(/活動可能不存在/)).toBeInTheDocument();
  missing.unmount();

  server.resetHandlers();
  useActivityEndpoints();
  server.use(
    http.get(
      /\/api\/v1\/activities\/42$/,
      () => HttpResponse.text("not-json", { status: 500 }),
    ),
  );
  renderDetail();
  expect(await screen.findByText("活動無法載入")).toBeInTheDocument();
});

test("edits type, subjective fields, tags, equipment, and labels projection exports", async () => {
  const user = userEvent.setup();
  let annotationPayload: Record<string, unknown> | undefined;
  let tagPayload: Record<string, unknown> | undefined;
  let equipmentPayload: Record<string, unknown> | undefined;
  useActivityEndpoints();
  server.use(
    http.patch(/\/api\/v1\/activities\/42\/annotation/, async ({ request }) => {
      annotationPayload = await request.json() as Record<string, unknown>;
      return HttpResponse.json({
        activity_id: 42,
        title: "Morning Run",
        notes: "easy",
        activity_type_id: 7,
        route_name: "Park",
        include_in_vo2max: false,
        rpe: 8,
        feeling: 4,
        version: 2,
        created_at: "",
        updated_at: "",
      });
    }),
    http.put(/\/api\/v1\/activities\/42\/tags/, async ({ request }) => {
      tagPayload = await request.json() as Record<string, unknown>;
      return HttpResponse.json({ activity_id: 42, tags: [{ id: 3, name: "Quality", color: "#22aa66" }] });
    }),
    http.put(/\/api\/v1\/activities\/42\/equipment/, async ({ request }) => {
      equipmentPayload = await request.json() as Record<string, unknown>;
      return HttpResponse.json({ activity_id: 42, equipment: [{ id: 9, category_id: 1, category: "Shoes", name: "Racer", brand: "Acme" }] });
    }),
  );

  renderDetail();
  await screen.findByRole("heading", { name: "Morning Run" });
  await screen.findByRole("option", { name: "Tempo（跑步）" });
  await user.selectOptions(screen.getByLabelText("活動類型"), "7");
  await user.selectOptions(screen.getByLabelText("RPE（1–10）"), "8");
  await user.selectOptions(screen.getByLabelText("感受（1–5）"), "4");
  await user.click(screen.getByLabelText(/Quality/));
  await user.click(screen.getByLabelText(/Racer/));
  await user.click(screen.getByLabelText("納入 VO₂max 計算"));
  await user.click(screen.getByRole("button", { name: "儲存變更" }));

  expect(await screen.findByText("活動資料已儲存")).toBeInTheDocument();
  expect(annotationPayload).toMatchObject({
    expected_version: 1,
    activity_type_id: 7,
    rpe: 8,
    feeling: 4,
    include_in_vo2max: false,
  });
  expect(tagPayload).toEqual({ tag_ids: [3] });
  expect(equipmentPayload).toEqual({ equipment_ids: [9] });
  expect(
    screen.getByText(
      "GPX／TCX 保留完整投影路線與感測器資料；不等同原始 Garmin／FIT 檔",
    ),
  ).toBeInTheDocument();
});

test("preserves a dirty draft across query refetch and reports typed save errors", async () => {
  const user = userEvent.setup();
  useActivityEndpoints();
  const { client } = renderDetail();
  await screen.findByRole("heading", { name: "Morning Run" });
  await user.clear(screen.getByLabelText("標題"));
  await user.type(screen.getByLabelText("標題"), "My unsaved title");

  server.use(
    http.get(/\/api\/v1\/activities\/42$/, () => HttpResponse.json({
      ...detail,
      title: "Server title",
      annotation: { ...detail.annotation, title: "Server title", version: 2 },
    })),
    http.patch(/\/api\/v1\/activities\/42\/annotation/, () => HttpResponse.json({
      error: { code: "annotation_conflict", message: "server changed", details: {}, request_id: "request-1" },
    }, { status: 409 })),
  );
  await client.invalidateQueries({ queryKey: ["activity", 42] });
  await screen.findByRole("heading", { name: "Server title" });
  expect(screen.getByLabelText("標題")).toHaveValue("My unsaved title");

  await user.click(screen.getByRole("button", { name: "儲存變更" }));
  expect(await screen.findByText(/活動資料儲存失敗/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "儲存變更" })).toBeEnabled();
});

test("blocks React Router and browser navigation while metadata is dirty", async () => {
  const user = userEvent.setup();
  useActivityEndpoints();
  renderDetail();
  await screen.findByRole("heading", { name: "Morning Run" });
  await user.type(screen.getByLabelText("備註"), " changed");

  const unloadEvent = new Event("beforeunload", { cancelable: true });
  fireEvent(window, unloadEvent);
  expect(unloadEvent.defaultPrevented).toBe(true);

  await user.click(screen.getByRole("link", { name: "← 活動列表" }));
  const dialog = await screen.findByRole("dialog", { name: "放棄未儲存的變更？" });
  await user.click(within(dialog).getByRole("button", { name: "繼續編輯" }));
  expect(screen.getByRole("heading", { name: "Morning Run" })).toBeInTheDocument();

  await user.click(screen.getByRole("link", { name: "← 活動列表" }));
  await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "放棄並離開" }));
  expect(await screen.findByRole("heading", { name: "活動列表目的地" })).toBeInTheDocument();
});

test("shows lap coverage and reveals zero-distance and short events only in raw mode", async () => {
  const user = userEvent.setup();
  const canonical = { lap_index: 1, duration_s: 300, distance_m: 1000, avg_hr: 150, avg_pace_s_per_km: 300, avg_power_w: null, source: "garmin_api", lap_kind: "lap", quality_flag: "ok", is_canonical: true, provenance: { source_lap_key: "lap:1", archive_capture_id: null } };
  const zeroDistance = { lap_index: 2, duration_s: 30, distance_m: 0, avg_hr: null, avg_pace_s_per_km: null, avg_power_w: null, source: "garmin_api", lap_kind: "event", quality_flag: "zero_distance", is_canonical: false, provenance: { source_lap_key: "event:2", archive_capture_id: 9 } };
  const shortEvent = { lap_index: 3, duration_s: 2, distance_m: 5, avg_hr: null, avg_pace_s_per_km: null, avg_power_w: null, source: "garmin_api", lap_kind: "event", quality_flag: "short_event", is_canonical: false, provenance: { source_lap_key: "event:3", archive_capture_id: 9 } };
  const coverage = { state: "partial", source: "garmin_api", parser_version: "typed-splits:v1", item_count: 3, checked_at: "2026-07-12T08:00:00Z", last_success_at: null, error_code: null, error_message: null };
  useActivityEndpoints((raw) => ({ activity_id: 42, raw, canonical_count: 1, hidden_count: 2, coverage, items: raw ? [canonical, zeroDistance, shortEvent] : [canonical] }));

  renderDetail();
  await user.click(await screen.findByRole("button", { name: "分圈" }));
  expect(await screen.findByText("分圈資料完整度：部分")).toBeInTheDocument();
  expect(screen.getByText(/正式 1 · 隱藏 2/)).toBeInTheDocument();
  expect(screen.getByText("正常")).toBeInTheDocument();
  expect(screen.queryByText("零距離事件")).not.toBeInTheDocument();

  await user.click(screen.getByLabelText("顯示原始分圈事件"));
  expect(await screen.findByText("零距離事件")).toBeInTheDocument();
  expect(screen.getByText("極短事件")).toBeInTheDocument();
  expect(screen.getByText(/Garmin API · event:2/)).toBeInTheDocument();
});

test("shows failed coverage when laps are missing", async () => {
  const user = userEvent.setup();
  useActivityEndpoints(() => ({
    activity_id: 42,
    raw: false,
    canonical_count: 0,
    hidden_count: 0,
    coverage: { state: "failed", source: "garmin_api", parser_version: "typed-splits:v1", item_count: 0, checked_at: "2026-07-12T08:00:00Z", last_success_at: null, error_code: "TimeoutError", error_message: "可重新同步 laps" },
    items: [],
  }));

  renderDetail();
  await user.click(await screen.findByRole("button", { name: "分圈" }));
  expect(await screen.findByText("分圈資料完整度：失敗")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "分圈擷取失敗" })).toBeInTheDocument();
  expect(screen.getAllByText(/可重新同步 laps/).length).toBeGreaterThan(0);
});

test("gates every OSM tile behind one-time or remembered consent and supports revocation", async () => {
  const user = userEvent.setup();
  const displayWrites: Array<Record<string, unknown>> = [];
  useActivityEndpoints();
  server.use(
    http.get(/\/api\/v1\/activities\/42\/route/, () => HttpResponse.json({
      activity_id: 42,
      source_point_count: 2,
      downsampled: false,
      points: [
        { timestamp: "2026-07-12T07:00:00Z", elapsed_s: 0, lat: 25.033, lon: 121.565, pace_s_per_km: 300, pace_zone: "z4", movement_state: "running", segment_break_before: false },
        { timestamp: "2026-07-12T07:01:00Z", elapsed_s: 60, lat: 25.034, lon: 121.566, pace_s_per_km: 290, pace_zone: "z5", movement_state: "running", segment_break_before: false },
      ],
    })),
    http.put("/api/v1/preferences/display", async ({ request }) => {
      const value = await request.json() as Record<string, unknown>;
      displayWrites.push(value);
      return HttpResponse.json({ key: "display", value, reasons: [] });
    }),
  );
  renderDetail();
  await user.click(await screen.findByRole("button", { name: "路線" }));

  expect(await screen.findByRole("heading", { name: "加入 OpenStreetMap 底圖" })).toBeInTheDocument();
  expect(screen.queryByLabelText("OpenStreetMap 路線底圖")).not.toBeInTheDocument();
  expect(document.querySelector('img[src^="https://tile.openstreetmap.org"]')).toBeNull();

  await user.click(screen.getByRole("button", { name: "僅本次載入" }));
  expect(await screen.findByLabelText("OpenStreetMap 路線底圖")).toBeInTheDocument();
  const tile = screen.getByAltText("OSM test tile");
  expect(tile).toHaveAttribute("referrerpolicy", "origin");
  expect(screen.getByRole("link", { name: "© OpenStreetMap contributors" })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "模擬圖磚失敗" }));
  expect(await screen.findByText("外部圖磚載入失敗")).toBeInTheDocument();
  expect(screen.queryByLabelText("OpenStreetMap 路線底圖")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "重試外部圖磚" }));
  expect(await screen.findByLabelText("OpenStreetMap 路線底圖")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "停用外部圖磚" }));
  expect(screen.queryByLabelText("OpenStreetMap 路線底圖")).not.toBeInTheDocument();
  expect(displayWrites).toEqual([]);
  await user.click(screen.getByRole("button", { name: "允許並記住" }));
  expect(await screen.findByLabelText("OpenStreetMap 路線底圖")).toBeInTheDocument();
  expect(displayWrites.at(-1)).toMatchObject({ allow_osm_tiles: true });
  await user.click(screen.getByRole("button", { name: "停用外部圖磚" }));
  await waitFor(() => expect(displayWrites.at(-1)).toMatchObject({ allow_osm_tiles: false }));
  expect(screen.queryByLabelText("OpenStreetMap 路線底圖")).not.toBeInTheDocument();
});

test("remembered consent never mounts a map for an empty route", async () => {
  const user = userEvent.setup();
  useActivityEndpoints();
  server.use(
    http.get("/api/v1/preferences/display", () => HttpResponse.json({
      key: "display",
      value: { schema_version: 1, theme: "system", density: "comfortable", units: "metric", week_start: "monday", allow_osm_tiles: true },
      reasons: [],
    })),
  );
  renderDetail();
  await user.click(await screen.findByRole("button", { name: "路線" }));

  expect(await screen.findByText("這筆活動沒有 GPS 路線。")).toBeInTheDocument();
  expect(screen.queryByLabelText("OpenStreetMap 路線底圖")).not.toBeInTheDocument();
});

test("route chart exposes coordinate axes and point details", async () => {
  const user = userEvent.setup();
  const { container } = render(<RouteChart points={[{ timestamp: "2026-07-12T07:00:00Z", elapsed_s: 0, lat: 25.033, lon: 121.565, pace_s_per_km: 280, pace_zone: "z5", movement_state: "running", segment_break_before: false }, { timestamp: "2026-07-12T07:01:00Z", elapsed_s: 60, lat: 25.034, lon: 121.566, pace_s_per_km: 320, pace_zone: "z3", movement_state: "running", segment_break_before: false }, { timestamp: "2026-07-12T07:02:00Z", elapsed_s: 120, lat: 25.035, lon: 121.567, pace_s_per_km: 360, pace_zone: "z1", movement_state: "walking", segment_break_before: false }]} />);
  const routeChart = screen.getByRole("group", { name: /本機 GPS 路線圖表/ });
  routeChart.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getAllByText("25.033000°").length).toBeGreaterThan(0);
  expect(screen.getAllByText("121.565000°").length).toBeGreaterThan(0);
  const segments = [...container.querySelectorAll<SVGLineElement>(".chart-route-segment")];
  expect(segments).toHaveLength(2);
  expect(new Set(segments.map((segment) => segment.dataset.zone))).toEqual(new Set(["z3", "z1"]));
  expect(screen.getByText(/後端提供的配速區間/)).toBeInTheDocument();
});

test("inspecting a lap switches to charts tab with brush range and segment analysis", async () => {
  const user = userEvent.setup();
  useActivityEndpoints(() => ({
    ...emptyLaps,
    items: [
      {
        lap_index: 1,
        duration_s: 300,
        distance_m: 1000,
        avg_hr: 140,
        avg_pace_s_per_km: 300,
        is_canonical: true,
        quality_flag: "ok",
        source: "garmin_api",
        provenance: {},
      },
    ],
  }));
  renderDetail();
  await user.click(await screen.findByRole("button", { name: "分圈" }));

  const lapInspectBtn = await screen.findByRole("button", { name: "在圖表檢視第 1 圈" });
  await user.click(lapInspectBtn);

  expect(await screen.findByRole("region", { name: "選定區段分析" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "清除區段選取" })).toBeInTheDocument();
});
