import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";

import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { PlanningPage } from "./PlanningPage";

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter><PlanningPage /></MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

const ROUTINE_MENU = {
  as_of: "2026-07-25",
  days: 14,
  sport: "running",
  sport_source: "detected",
  sport_window_weeks: 4,
  sport_shares: { running: 0.8, trail_running: 0.0, cycling: 0.2 },
  philosophy_id: "pyramidal_to_polarized",
  algorithm: "ahp-routine:v1",
  progression: {
    anchor_min: 260,
    anchor_source: "realized",
    growth_cap: 1.08,
    growth_blocked: [],
    week_kind: "normal",
    progression_step: 1,
    baseline_weekly_min: 250,
    ceiling_weekly_min: 285,
    profile_source: "inferred",
  },
  weeks: [],
  distribution: { z1: 0.79, z2: 0.15, z3: 0.06 },
  distribution_target: { z1: 0.82, z2: 0.13, z3: 0.05 },
  warnings: [],
  items: [
    { workout_id: null, plan_id: null, date: "2026-07-25", sport: "running", workout_type: "easy", prescription: {}, target_load: 30, target_duration_s: 2700, status: "planned", notes: null, routine_workout_id: null, adopted: false, completion: null },
    { workout_id: null, plan_id: null, date: "2026-07-26", sport: "running", workout_type: "long", prescription: {}, target_load: 70, target_duration_s: 5400, status: "planned", notes: null, routine_workout_id: null, adopted: false, completion: null },
  ],
  readiness: { as_of: "2026-07-25", band: "green", score: 0.4, components: {}, drivers: [], state: "current", reason: null },
  athlete_state: { readiness_band: "green", readiness_score: 0.4, ctl: 40, atl: 38, tsb: 2, ctl_vs_plan: 0, adherence_7d: 1, hrv_trend: 0, sleep_debt_h: 0, efficiency_trend: 0, days_suppressed: 0, markers_available: [] },
  adaptation: { state: "current", reason: null, rationale: "adaptation_on_track", week: { verdict: "normal", support: "supported", drivers: [], markers_missing: [], evidence_ids: [] }, evidence_ids: [] },
  injury: { budget_scale: 1, max_zone: "z3", allow_long: true, session_cap_min: null, offload_sport: null, suspend_primary_sport: false, clinical_referral: false, reasons: [], evidence_ids: [] },
};

function routineHandlers(menu: Record<string, unknown> = ROUTINE_MENU) {
  return [
    http.get(/\/api\/v1\/planning\/routine\/history/, () => HttpResponse.json({
      before: "2026-07-25", limit: 20, items: [], matched: 0, median_completion: null,
    })),
    http.get(/\/api\/v1\/planning\/routine/, () => HttpResponse.json(menu)),
  ];
}

function planningHandlers(onCalendar?: (url: URL) => void) {
  return [
    http.get(/\/api\/v1\/planning\/plans$/, () => HttpResponse.json({
      items: [
        { id: 1, created_at: "2026-07-20T00:00:00Z", status: "active", discipline: "road_run", event_type: "10k", race_date: "2026-10-25", is_active: true },
        { id: 2, created_at: "2026-07-21T00:00:00Z", status: "draft", discipline: "road_run", event_type: "hm", race_date: "2026-11-01", is_active: false },
      ],
      page: 1,
      page_size: 50,
      total: 2,
      active_plan_id: 1,
    })),
    http.get(/\/api\/v1\/planning\/calendar/, ({ request }) => {
      onCalendar?.(new URL(request.url));
      return HttpResponse.json({
        from: "2026-07-20",
        to: "2026-07-26",
        days: [{ date: "2026-07-25", planned: [], completed: [], matches: [] }],
      });
    }),
    http.get(/\/api\/v1\/planning\/readiness/, () => HttpResponse.json({
      as_of: "2026-07-25", band: "green", score: 0.4, components: { hrv: 0.3, sleep: 0.5 }, drivers: [], state: "current", reason: null,
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+$/, ({ params }) => HttpResponse.json({
      plan: { id: Number(params[0] ?? 1), goal_id: 1, created_at: "2026-07-20T00:00:00Z", model: "ahp", periodization_mode: "hybrid", start_date: "2026-07-25", race_date: "2026-10-25", weekly_hours: 6, status: "active", discipline: "road_run", event_type: "10k", target_value: 3000 },
      goal: { id: 1, discipline: "road_run", event_type: "10k", target_date: "2026-10-25", target_value: 3000, goal_kind: "time", label: "10 km" },
      phases: [],
      workouts: [],
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/menu/, () => HttpResponse.json({
      plan_id: 1, as_of: "2026-07-25", days: 14,
      current_phase: { id: 1, plan_id: 1, phase_index: 0, phase_type: "base", ability_focus: null, start_date: "2026-07-25", end_date: "2026-08-25", weeks: 4, target_weekly_load: 300, intensity_distribution: {} },
      items: [{ workout_id: 8, plan_id: 1, date: "2026-07-26", sport: "running", workout_type: "long", prescription: {}, target_load: 80, target_duration_s: 5400, status: "planned", notes: null }],
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/feasibility/, () => HttpResponse.json({
      state: "current", metric: "time", current: 50, required: 52, gap: 2, feasible_gain: 3, weeks: 12, confidence: 90, band: "realistic", predicted_now_s: 3200, note: "Achievable", reason: null,
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/adaptation/, () => HttpResponse.json({
      plan_id: 1, as_of: "2026-07-25", state: "current", reason: null,
      athlete_state: { readiness_band: "green", readiness_score: 0.4, ctl: 40, atl: 42, tsb: -2, ctl_vs_plan: 0, adherence_7d: 1, hrv_trend: 0, sleep_debt_h: 0 },
      rationale: "adaptation_cap_intensity", macro_preserved: true, revised_menu: [],
      changes: [
        { date: "2026-07-25", action: "swap_easy", from_type: "vo2", to_type: "easy", reason: "change_above_intensity_ceiling" },
      ],
      modulations: [
        { date: "2026-07-25", days_ahead: 0, scale: 0.72, max_zone: "z1", drivers: ["readiness_below_baseline"] },
        { date: "2026-07-28", days_ahead: 3, scale: 0.94, max_zone: "z3", drivers: ["readiness_below_baseline"] },
      ],
      week: {
        verdict: "normal", confidence: "unsupported",
        signals: ["readiness_suppressed_4d"],
        missing_markers: ["rpe", "mood"],
        evidence_ids: ["roete_2021_overreaching_markers"],
      },
      accepted_dates: [],
    })),
    http.get(/\/api\/v1\/planning\/injury/, () => HttpResponse.json({
      current: null,
      constraint: { budget_scale: 1, max_zone: "z3", allow_long: true, suspend_primary_sport: false, offload_sport: null, clinical_referral: false, reasons: [], evidence_ids: [] },
      return_stages: 6, history: [],
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/adherence/, () => HttpResponse.json({
      plan_id: 1, as_of: "2026-07-25", overall: 0.8, weeks: [{ week_start: "2026-07-20", prescribed_load: 300, actual_load: 240, ratio: 0.8 }],
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/history/, () => HttpResponse.json({ plan_id: 1, items: [] })),
  ];
}

test("active is the default and a draft calendar is requested only after explicit selection", async () => {
  const seenCalendarQueries: URL[] = [];
  server.use(...planningHandlers((url) => seenCalendarQueries.push(url)));
  server.use(http.post(/\/api\/v1\/planning\/plans\/2\/activate/, () => HttpResponse.json({ plan_id: 2, status: "active", previous_active_plan_id: 1 })));
  const user = userEvent.setup();
  renderPage();

  expect(await screen.findByRole("heading", { name: "訓練計畫" })).toBeInTheDocument();
  expect(await screen.findByText("長距離")).toBeInTheDocument();
  await waitFor(() => expect(seenCalendarQueries.some((url) => !url.searchParams.has("plan_id"))).toBe(true));

  await user.selectOptions(screen.getByLabelText("檢視計畫"), "2");
  await waitFor(() => expect(seenCalendarQueries.some((url) => url.searchParams.get("plan_id") === "2")).toBe(true));
  await user.click(screen.getByRole("button", { name: "啟用計畫" }));
  expect(await screen.findByText("計畫已更新為「使用中」")).toBeInTheDocument();
});

test("plan builder previews before saving a draft", async () => {
  server.use(...planningHandlers());
  server.use(
    http.post(/\/api\/v1\/planning\/plans\/preview/, () => HttpResponse.json({
      plan: { id: null, goal_id: null, created_at: null, model: "ahp", periodization_mode: "hybrid", start_date: "2026-07-25", race_date: "2026-10-25", weekly_hours: 6, status: "draft", discipline: "road_run", event_type: "10k", target_value: null },
      goal: { id: null, discipline: "road_run", event_type: "10k", target_date: "2026-10-25", target_value: null, goal_kind: "time", label: "10 km" },
      phases: [{ id: null, plan_id: null, phase_index: 0, phase_type: "base", ability_focus: null, start_date: "2026-07-25", end_date: "2026-08-25", weeks: 4, target_weekly_load: 300, intensity_distribution: {}, notes: null }],
      workouts: [{ workout_id: null, plan_id: null, date: "2026-07-26", sport: "running", workout_type: "long", prescription: {}, target_load: 80, target_duration_s: 5400, status: "planned", notes: null }],
      menu: [],
      warnings: [],
      feasibility: { state: "not_requested", reason: null },
      readiness: { as_of: "2026-07-25", band: "unknown", score: null, components: {}, drivers: ["insufficient_current_data"], state: "missing", reason: "insufficient_current_data" },
      algorithm: "ahp-core:v1",
    })),
    http.post(/\/api\/v1\/planning\/plans$/, () => HttpResponse.json({ plan_id: 3, status: "draft", previous_active_plan_id: null }, { status: 201 })),
  );
  const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
  const user = userEvent.setup();
  renderPage();

  await user.click(await screen.findByRole("button", { name: "建立新目標" }));
  await user.click(screen.getByRole("button", { name: "產生預覽" }));
  expect(await screen.findByLabelText("計畫預覽")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "儲存草稿" }));
  expect(await screen.findByText("草稿 #3 已儲存")).toBeInTheDocument();
  confirmSpy.mockRestore();
});

test("archives and deletes plans, toggles matches, and renders rich insight states", async () => {
  const user = userEvent.setup();
  const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
  const matchBodies: unknown[] = [];
  server.use(...planningHandlers());
  server.use(
    http.get(/\/api\/v1\/planning\/calendar/, () => HttpResponse.json({
      from: "2026-07-20",
      to: "2026-07-26",
      days: [{
        date: "2026-07-25",
        planned: [
          { workout_id: 7, workout_type: "tempo", sport: "running", target_load: 70 },
          { workout_id: 9, workout_type: "rest", sport: "running", target_load: null },
        ],
        completed: [{ activity_id: 42 }],
        matches: [
          { workout_id: 7, activity_id: 42, confidence: 0.84, confirmed: false, reason: "high_confidence" },
        ],
      }],
    })),
    http.get(/\/api\/v1\/planning\/readiness/, () => HttpResponse.json({
      as_of: "2026-07-25",
      band: "amber",
      score: 0.2,
      components: { hrv: 0.2, resting_hr: -0.1, training_load: 0.5, custom: 0.1 },
      drivers: ["sleep_low"],
      state: "current",
      reason: "sleep_low",
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/adaptation/, () => HttpResponse.json({
      plan_id: 1,
      as_of: "2026-07-25",
      state: "current",
      reason: null,
      athlete_state: {},
      rationale: "fatigue_detected",
      macro_preserved: false,
      changes: [
        { date: "2026-07-26", action: "replace", from_type: "tempo", to_type: "easy", reason: "fatigue_detected" },
        { date: "2026-07-27", action: "keep", from_type: "long", to_type: "long", reason: "on_track" },
      ],
      revised_menu: [],
    })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/history/, () => HttpResponse.json({
      plan_id: 1,
      items: [
        { date: "2026-07-24", actual_load: null, prescribed_load: 70, readiness_band: null },
        { date: "2026-07-25", actual_load: 65, prescribed_load: null, readiness_band: "limited" },
      ],
    })),
    http.post("/api/v1/planning/plans/1/archive", () => HttpResponse.json({
      plan_id: 1,
      status: "archived",
      previous_active_plan_id: 1,
    })),
    http.delete("/api/v1/planning/plans/2", () => HttpResponse.json({
      plan_id: 2,
      status: "deleted",
      previous_active_plan_id: null,
    })),
    http.post("/api/v1/planning/matches/7", async ({ request }) => {
      matchBodies.push(await request.json());
      return HttpResponse.json({ workout_id: 7, activity_id: 42, confidence: 1, confirmed: true });
    }),
  );
  renderPage();
  expect(await screen.findByText("需要留意")).toBeInTheDocument();
  expect(await screen.findByText("大週期檢查失敗")).toBeInTheDocument();
  expect(document.querySelector(".planning-change-list li")).toHaveTextContent("節奏 → 輕鬆");
  expect(screen.getAllByText("資料不足").length).toBeGreaterThan(0);
  expect(await screen.findByText("limited")).toBeInTheDocument();
  expect(screen.getByText("尚無完成活動")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "確認配對" }));
  await waitFor(() => expect(matchBodies).toEqual([{ activity_id: 42, confirmed: true }]));
  expect(await screen.findByText("活動配對已確認")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "關閉通知" }));
  expect(screen.queryByText("活動配對已確認")).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "封存" }));
  expect(confirmSpy).toHaveBeenCalledWith("封存後仍保留完整歷史。要繼續嗎？");
  expect(await screen.findByText("計畫已更新為「已封存」")).toBeInTheDocument();

  await user.selectOptions(screen.getByLabelText("檢視計畫"), "2");
  await user.click(screen.getByRole("button", { name: "刪除草稿" }));
  expect(confirmSpy).toHaveBeenCalledWith("確定永久刪除這份草稿？");
  expect(await screen.findByText("草稿已刪除")).toBeInTheDocument();
  confirmSpy.mockRestore();
});

test("plan builder maps every editable field and validates run and cycling targets", async () => {
  const user = userEvent.setup();
  const payloads: Array<Record<string, unknown>> = [];
  const preview = {
    plan: { id: null, goal_id: null, created_at: null, model: "ahp", periodization_mode: "block", start_date: "2026-08-01", race_date: "2026-12-01", weekly_hours: 8, status: "draft", discipline: "cycling", event_type: "climb", target_value: 4.2 },
    goal: { id: null, discipline: "cycling", event_type: "climb", target_date: "2026-12-01", target_value: 4.2, goal_kind: "power", label: "爬坡" },
    phases: [
      { id: null, plan_id: null, phase_index: 0, phase_type: "base", ability_focus: null, start_date: "2026-08-01", end_date: "2026-09-01", weeks: 4, target_weekly_load: 300, intensity_distribution: {}, notes: null },
    ],
    workouts: [{ workout_id: null, plan_id: null, date: "2026-08-02", sport: "cycling", workout_type: "long", prescription: {}, target_load: 80, target_duration_s: 5400, status: "planned", notes: null }],
    menu: [],
    warnings: ["limited_history"],
    feasibility: { state: "current", confidence: 72, reason: null },
    readiness: { as_of: "2026-07-25", band: "red", score: -0.4, components: {}, drivers: [], state: "current", reason: null },
    algorithm: "ahp-core:v1",
  };
  server.use(...planningHandlers());
  server.use(http.post(/\/api\/v1\/planning\/plans\/preview/, async ({ request }) => {
    payloads.push(await request.json() as Record<string, unknown>);
    return HttpResponse.json(preview);
  }));
  renderPage();

  await user.click(await screen.findByRole("button", { name: "建立新目標" }));
  const form = screen.getByRole("heading", { name: "建立目標" }).closest(".planning-builder")?.querySelector("form") as HTMLElement;
  expect(form).not.toBeNull();
  await user.selectOptions(within(form).getByRole("combobox", { name: "項目" }), "cycling");
  expect(within(form).getByLabelText("目標功率（W）")).toBeInTheDocument();
  await user.selectOptions(within(form).getByRole("combobox", { name: "賽事" }), "long");
  expect(within(form).getByLabelText("目標距離（公里）")).toBeInTheDocument();
  await user.selectOptions(within(form).getByRole("combobox", { name: "賽事" }), "climb");
  const cyclingTarget = within(form).getByRole("spinbutton", { name: "目標 W/kg" });
  await user.type(cyclingTarget, "4.2");
  await user.clear(within(form).getByLabelText("開始日"));
  await user.type(within(form).getByLabelText("開始日"), "2026-08-01");
  await user.clear(within(form).getByLabelText("A 賽日期"));
  await user.type(within(form).getByLabelText("A 賽日期"), "2026-12-01");
  await user.clear(within(form).getByRole("spinbutton", { name: "每週可訓練時數" }));
  await user.type(within(form).getByRole("spinbutton", { name: "每週可訓練時數" }), "8");
  await user.selectOptions(within(form).getByRole("combobox", { name: "週期模式" }), "block");
  await user.type(within(form).getByRole("textbox", { name: "B 賽日期（逗號分隔）" }), " 2026-10-01, ,2026-11-01 ");
  await user.click(within(form).getByRole("button", { name: "產生預覽" }));
  await waitFor(() => expect(payloads.at(-1)).toMatchObject({
    discipline: "cycling",
    event_type: "climb",
    start_date: "2026-08-01",
    race_date: "2026-12-01",
    weekly_hours: 8,
    periodization_mode: "block",
    target_value: 4.2,
    b_races: ["2026-10-01", "2026-11-01"],
  }));
  expect(screen.getByText("計畫警示")).toBeInTheDocument();
  expect(screen.getByText("優先恢復")).toBeInTheDocument();

  await user.selectOptions(within(form).getByRole("combobox", { name: "項目" }), "road_run");
  const runTarget = within(form).getByRole("textbox", { name: "目標完賽時間（HH:MM:SS）" });
  await user.clear(runTarget);
  await user.type(runTarget, "01:02:03");
  await user.selectOptions(within(form).getByRole("combobox", { name: "週期模式" }), "traditional");
  await user.click(within(form).getByRole("button", { name: "產生預覽" }));
  await waitFor(() => expect(payloads.at(-1)?.target_value).toBe(3723));

  await user.clear(runTarget);
  await user.type(runTarget, "45:30");
  await user.click(within(form).getByRole("button", { name: "產生預覽" }));
  await waitFor(() => expect(payloads.at(-1)?.target_value).toBe(2730));

  await user.clear(runTarget);
  await user.type(runTarget, "00:70:00");
  fireEvent.submit(form);
  await waitFor(() => expect(payloads.at(-1)?.target_value).toBeNull());

  await user.click(screen.getByRole("button", { name: "關閉建立表單" }));
  expect(screen.queryByRole("form")).not.toBeInTheDocument();
});

test("shows no-active, missing, empty, partial, and independent insight error states", async () => {
  server.use(
    http.get(/\/api\/v1\/planning\/plans$/, () => HttpResponse.json({
      items: [],
      page: 1,
      page_size: 50,
      total: 0,
      active_plan_id: null,
    })),
    http.get(/\/api\/v1\/planning\/calendar/, () => HttpResponse.json({
      from: "2026-07-20",
      to: "2026-07-26",
      days: [{ date: "2026-07-25", planned: [], completed: [], matches: [] }],
    })),
    http.get(/\/api\/v1\/planning\/readiness/, () => HttpResponse.json({
      as_of: "2026-07-25",
      band: "unknown",
      score: null,
      components: {},
      drivers: ["insufficient_current_data"],
      state: "missing",
      reason: "insufficient_current_data",
    })),
    ...routineHandlers(),
  );
  const emptyView = renderPage();
  // The plan selector still offers the empty option; the fortnight card is now
  // the routine, not a second copy of the same empty state.
  expect((await screen.findAllByText("目前沒有使用中的計畫")).length).toBe(1);
  expect(await screen.findByText("日常課表 · 未來 14 天")).toBeInTheDocument();
  expect(screen.getAllByText("請先選擇計畫").length).toBeGreaterThan(2);
  expect(screen.getByText("至少需要兩個新鮮生理組件")).toBeInTheDocument();
  expect(screen.getByText("休息／無計畫")).toBeInTheDocument();
  emptyView.unmount();

  server.resetHandlers();
  server.use(...planningHandlers());
  server.use(
    http.get(/\/api\/v1\/planning\/readiness/, () => HttpResponse.json({ error: { code: "readiness_failed", message: "failed" } }, { status: 500 })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/menu/, () => HttpResponse.json({ plan_id: 1, as_of: "2026-07-25", days: 14, current_phase: null, items: [] })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/feasibility/, () => HttpResponse.json({ state: "missing", confidence: null, band: "unknown", reason: "insufficient_data" })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/adaptation/, () => HttpResponse.json({ plan_id: 1, as_of: "2026-07-25", state: "missing", reason: "insufficient_data", changes: [], revised_menu: [] })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/adherence/, () => HttpResponse.json({ error: { code: "adherence_failed", message: "failed" } }, { status: 500 })),
    http.get(/\/api\/v1\/planning\/plans\/\d+\/history/, () => HttpResponse.json({ error: { code: "history_failed", message: "failed" } }, { status: 500 })),
    http.get(/\/api\/v1\/planning\/plans\/\d+$/, () => HttpResponse.json({ error: { code: "detail_failed", message: "failed" } }, { status: 500 })),
  );
  renderPage();
  expect(await screen.findByText("準備資料無法取得")).toBeInTheDocument();
  expect(await screen.findByText("資料不足")).toBeInTheDocument();
  expect(await screen.findByText("目前不在任何訓練階段")).toBeInTheDocument();
  expect(await screen.findByText("未來 14 天沒有課表")).toBeInTheDocument();
  expect(await screen.findByText("不進行推測性調整")).toBeInTheDocument();
  expect(await screen.findByText("執行率無法取得")).toBeInTheDocument();
  expect(await screen.findByText("歷史無法取得")).toBeInTheDocument();
  expect(await screen.findByText("計畫明細無法載入")).toBeInTheDocument();
});

test("renders top-level planning loading and typed error boundaries", async () => {
  server.use(
    http.get(/\/api\/v1\/planning\/plans$/, async () => {
      await new Promise(() => undefined);
      return HttpResponse.json({});
    }),
    http.get(/\/api\/v1\/planning\/calendar/, async () => {
      await new Promise(() => undefined);
      return HttpResponse.json({});
    }),
    http.get(/\/api\/v1\/planning\/readiness/, async () => {
      await new Promise(() => undefined);
      return HttpResponse.json({});
    }),
  );
  const pending = renderPage();
  expect(pending.container.querySelectorAll(".ui-skeleton")).toHaveLength(2);
  pending.unmount();

  server.resetHandlers();
  server.use(
    http.get(/\/api\/v1\/planning\/plans$/, () => HttpResponse.json({
      error: { code: "planning_failed", message: "planning unavailable" },
    }, { status: 503 })),
    http.get(/\/api\/v1\/planning\/calendar/, () => HttpResponse.json({ from: "2026-07-20", to: "2026-07-26", days: [] })),
    http.get(/\/api\/v1\/planning\/readiness/, () => HttpResponse.json({ as_of: "2026-07-25", band: "unknown", score: null, components: {}, drivers: [], state: "missing", reason: null })),
  );
  renderPage();
  expect(await screen.findByText("訓練計畫無法載入")).toBeInTheDocument();
});

test("renders an unexpected non-JSON planning failure", async () => {
  server.use(
    http.get(
      /\/api\/v1\/planning\/plans$/,
      () => HttpResponse.text("not-json", { status: 500 }),
    ),
    http.get(/\/api\/v1\/planning\/calendar/, () => HttpResponse.json({
      from: "2026-07-20",
      to: "2026-07-26",
      days: [],
    })),
    http.get(/\/api\/v1\/planning\/readiness/, () => HttpResponse.json({
      as_of: "2026-07-25",
      band: "unknown",
      score: null,
      components: {},
      drivers: [],
      state: "missing",
      reason: null,
    })),
  );
  renderPage();
  expect(await screen.findByText("訓練計畫無法載入")).toBeInTheDocument();
});

test("the adaptation panel shows how fast the effect fades", async () => {
  // The shape is the point: a bad night must not read as a rewritten fortnight.
  server.use(...planningHandlers());
  renderPage();

  const heading = await screen.findByText(/調整幅度隨天數遞減/);
  const panel = heading.closest(".planning-modulations") as HTMLElement;
  const rows = within(panel).getAllByRole("listitem");
  expect(rows[0].textContent).toContain("今天");
  expect(rows[0].textContent).toContain("-28%");
  expect(rows[1].textContent).toContain("+3 天");
  expect(rows[1].textContent).toContain("-6%");
});

test("a weakly founded week verdict says so instead of hiding it", async () => {
  server.use(...planningHandlers());
  renderPage();

  expect(await screen.findByText(/僅依恢復指標連續低落/)).toBeInTheDocument();
});

test("the markers the engine could not compute are named", async () => {
  // Otherwise a verdict implies it weighed evidence it never had.
  server.use(...planningHandlers());
  renderPage();

  const label = await screen.findByText(/算不出來的標記/);
  const paragraph = label.closest("p");
  expect(paragraph?.textContent).toContain("自覺強度");
  expect(paragraph?.textContent).toContain("情緒");
});

test("an adjustment can be applied, and the panel says what applying means", async () => {
  server.use(
    ...planningHandlers(),
    http.post(/\/api\/v1\/planning\/plans\/\d+\/adaptation\/accept/, () =>
      HttpResponse.json({ plan_id: 1, as_of: "2026-07-25", accepted: 1, rationale: null, week: null }),
    ),
  );
  renderPage();

  const button = await screen.findByRole("button", { name: /套用調整（1 天）/ });
  expect(screen.getByText(/套用之前，這裡的預覽會跟著你的狀態每天變動/)).toBeInTheDocument();
  await userEvent.click(button);
  await waitFor(() => expect(button).toBeEnabled());
});

test("an athlete with no reported injury sees that the plan is unconstrained", async () => {
  server.use(...planningHandlers());
  renderPage();
  expect(await screen.findByText("目前沒有回報傷病")).toBeInTheDocument();
});

test("reporting an injury shows what the plan will now refuse", async () => {
  // injury.py could already suspend the sport and cap the zone; nothing in the
  // product could reach it.
  server.use(
    ...planningHandlers(),
    http.post(/\/api\/v1\/planning\/injury/, () =>
      HttpResponse.json({
        current: { id: 1, date: "2026-07-25", state: "acute", tissue: "bone_stress", site: null, pain_during: null, pain_next_day: null, stage: 0, note: null },
        constraint: { budget_scale: 0, max_zone: "z1", allow_long: false, suspend_primary_sport: true, offload_sport: null, clinical_referral: true, reasons: ["screen_energy_availability"], evidence_ids: ["mountjoy_2023_reds"] },
        return_stages: 6, history: [],
      }),
    ),
  );
  renderPage();

  await screen.findByText("目前沒有回報傷病");
  await userEvent.selectOptions(screen.getByLabelText("目前狀態"), "acute");
  await userEvent.click(screen.getByRole("button", { name: "回報" }));

  expect(await screen.findByText("已暫停所有排課")).toBeInTheDocument();
  const referral = screen.getByText(/本系統不做診斷/);
  expect(referral.textContent).toContain("相對能量不足");
});

test("the form only asks for a tissue once something is wrong", async () => {
  server.use(...planningHandlers());
  renderPage();

  await screen.findByText("目前沒有回報傷病");
  expect(screen.queryByLabelText("組織")).not.toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("目前狀態"), "niggle");
  expect(screen.getByLabelText("組織")).toBeInTheDocument();
});
