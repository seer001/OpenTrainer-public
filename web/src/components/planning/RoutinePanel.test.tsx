import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";

import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { RoutinePanel } from "./RoutinePanel";

const MENU = {
  as_of: "2026-07-25",
  days: 14,
  sport: "running",
  sport_source: "detected",
  sport_window_weeks: 4,
  sport_shares: { running: 0.82, trail_running: 0, cycling: 0.18 },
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
    { workout_id: null, plan_id: null, date: "2026-07-26", sport: "running", workout_type: "long", prescription: {}, target_load: 70, target_duration_s: 5400, status: "planned", notes: null, routine_workout_id: 4, adopted: true, completion: 0.92 },
  ],
  readiness: { as_of: "2026-07-25", band: "green", score: 0.4, components: {}, drivers: [], state: "current", reason: null },
  athlete_state: { readiness_band: "green", readiness_score: 0.4, ctl: 40, atl: 38, tsb: 2, ctl_vs_plan: 0, adherence_7d: 1, hrv_trend: 0, sleep_debt_h: 0, efficiency_trend: 0, days_suppressed: 0, markers_available: [] },
  adaptation: { state: "current", reason: null, rationale: "adaptation_on_track", week: { verdict: "normal", support: "supported", drivers: [], markers_missing: [], evidence_ids: [] }, evidence_ids: [] },
  injury: { budget_scale: 1, max_zone: "z3", allow_long: true, session_cap_min: null, offload_sport: null, suspend_primary_sport: false, clinical_referral: false, reasons: [], evidence_ids: [] },
};

const EMPTY_HISTORY = {
  before: "2026-07-25",
  limit: 20,
  items: [],
  matched: 0,
  median_completion: null,
};

function use(menu: Record<string, unknown> = MENU, history: Record<string, unknown> = EMPTY_HISTORY) {
  server.use(
    http.get(/\/api\/v1\/planning\/routine\/history/, () => HttpResponse.json(history)),
    http.get(/\/api\/v1\/planning\/routine/, () => HttpResponse.json(menu)),
  );
}

function renderPanel() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter><RoutinePanel /></MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

test("shows the fortnight, the cycle position, and the three-zone balance", async () => {
  use();
  renderPanel();

  expect(await screen.findByText("第 2 個增量週（3 增 1 減）")).toBeInTheDocument();
  expect(screen.getByText("260 分")).toBeInTheDocument();
  expect(screen.getByText("最近 4 個完整週的實際訓練中位數")).toBeInTheDocument();
  // The zones the athlete asked to see balanced, target beside actual.
  expect(screen.getByText("低強度有氧")).toBeInTheDocument();
  expect(screen.getByText("高強度有氧")).toBeInTheDocument();
  expect(screen.getByText("無氧")).toBeInTheDocument();
  expect(screen.getByText("79%")).toBeInTheDocument();
  expect(screen.getByText("目標 82%")).toBeInTheDocument();
  expect(screen.getByText("近 4 週佔訓練時間 82%")).toBeInTheDocument();
});

test("adopting a session posts that date and refreshes the menu", async () => {
  const adopted: string[] = [];
  use();
  server.use(
    http.post(/\/api\/v1\/planning\/routine\/adopt/, async ({ request }) => {
      const body = (await request.json()) as { date: string };
      adopted.push(body.date);
      return HttpResponse.json({
        routine_workout_id: 9, date: body.date, sport: "running", workout_type: "easy",
        prescription: {}, target_load: 30, target_duration_s: 2700,
        adopted_at: "2026-07-25T09:00:00Z", readiness_band: "green", activity_id: null,
        match_confirmed: false, match_confidence: null, actual_load: null,
        actual_duration_s: null, completion: null, basis: null, load_ratio: null,
        duration_ratio: null, state: "missing", reason: "no_comparable_actual",
      }, { status: 201 });
    }),
  );
  renderPanel();

  const buttons = await screen.findAllByRole("button", { name: "採用" });
  // The second row is already adopted, so only one button is offered.
  expect(buttons).toHaveLength(1);
  await userEvent.click(buttons[0]);
  await waitFor(() => expect(adopted).toEqual(["2026-07-25"]));
});

test("a blocked cycle says why it is not adding volume", async () => {
  use({
    ...MENU,
    progression: { ...MENU.progression, growth_blocked: ["growth_blocked_ctl_ramp"] },
  });
  renderPanel();

  expect(await screen.findByText("這個循環暫時不加量")).toBeInTheDocument();
  expect(
    screen.getByText("體能爬升已達每週 1.5% 上限，這個循環先不加量"),
  ).toBeInTheDocument();
});

test("a seed profile is not presented as a measurement", async () => {
  use({
    ...MENU,
    progression: { ...MENU.progression, profile_source: "default", anchor_source: "baseline" },
    warnings: ["profile_is_a_seed", "anchor_from_baseline"],
  });
  renderPanel();

  expect(await screen.findByText("還沒有足夠的訓練紀錄")).toBeInTheDocument();
  expect(screen.getByText("訓練紀錄不足，暫用推得的週基準")).toBeInTheDocument();
});

test("missing recovery data keeps the menu and names the gap", async () => {
  use({
    ...MENU,
    adaptation: { ...MENU.adaptation, state: "missing", reason: "insufficient_current_recovery_data" },
  });
  renderPanel();

  expect(await screen.findByText("今日恢復資料不足")).toBeInTheDocument();
  expect(screen.getByLabelText("未來 14 天日常課表")).toBeInTheDocument();
});

test("adopted sessions show the completion of that one session", async () => {
  use(MENU, {
    before: "2026-07-25",
    limit: 20,
    matched: 1,
    median_completion: 0.92,
    items: [
      {
        routine_workout_id: 4, date: "2026-07-20", sport: "running", workout_type: "long",
        prescription: {}, target_load: 70, target_duration_s: 5400,
        adopted_at: "2026-07-20T08:00:00Z", readiness_band: "green", activity_id: 55,
        match_confirmed: true, match_confidence: null, actual_load: 64.4,
        actual_duration_s: 5000, completion: 0.92, basis: "load", load_ratio: 0.92,
        duration_ratio: 0.93, state: "current", reason: null,
      },
    ],
  });
  renderPanel();

  expect(await screen.findByText("完成率 92%")).toBeInTheDocument();
  expect(screen.getByText("已確認配對")).toBeInTheDocument();
});
