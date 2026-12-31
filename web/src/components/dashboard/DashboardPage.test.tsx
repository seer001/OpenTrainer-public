import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { BrowserRouter } from "react-router-dom";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { DashboardPage } from "./DashboardPage";
import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";

const analysis = {
  status: "stale",
  reasons: ["source_data_changed"],
  latest_snapshot_date: "2026-07-11",
  requested_date: "2026-07-12",
  schema_version: 24,
  required_schema_version: 24,
  migration_required: false,
};
const panels = [
  { id: "activity_browser", title: "活動總覽", configurable: true, status: "ok", data: { count: 3, distance_m: 30000, duration_s: 9000, load: 120 } },
  { id: "load", title: "訓練負荷", configurable: true, status: "maintenance", data: { ctl: 40, atl: 50, tsb: -10 }, reason: "analysis_rebuild_required" },
  { id: "performance", title: "表現趨勢", configurable: true, status: "ok", data: { latest: { effective_vo2max_shape: 48, marathon_shape: 2 } } },
  { id: "recovery", title: "恢復狀態", configurable: true, status: "ok", data: { date: "2026-07-12", status: { light: "green", score: 82, components: {}, freshness: {}, missing_reasons: [] } } },
  { id: "prognosis", title: "成績預測", configurable: true, status: "ok", data: { items: [] } },
  { id: "training_plan", title: "訓練計畫", configurable: true, status: "ok", data: { planned_count: 1, target_load: 40, target_duration_s: 1800 } },
  { id: "sync", title: "同步與資料新鮮度", configurable: true, status: "ok", data: { last: null } },
] as const;

// Layout ids, including the panel that fetches its own data.
const LAYOUT_IDS = [
  "activity_browser",
  "weekly_volume",
  "load",
  "performance",
  "recovery",
  "prognosis",
  "training_plan",
  "sync",
] as const;

function panelResponse(panelId: string) {
  return {
    from: "2026-06-13",
    to: "2026-07-12",
    analysis,
    panel: panels.find((panel) => panel.id === panelId),
  };
}

const WEEKLY_VOLUME = {
  weeks: 4,
  week_start: "monday",
  from: "2026-06-15",
  to: "2026-07-12",
  metrics: [
    { name: "load", unit: "TRIMP", aggregation: "sum" },
    { name: "distance", unit: "km", aggregation: "sum" },
    { name: "duration", unit: "h", aggregation: "sum" },
  ],
  groups: ["run"],
  points: [
    { bucket: "2026-06-15", start: "2026-06-15", end: "2026-06-21", partial: false, count: 3, totals: { load: 210, distance: 30, duration: 3 }, by_group: { run: { load: 210, distance: 30, duration: 3 } }, count_by_group: { run: 3 } },
    { bucket: "2026-06-22", start: "2026-06-22", end: "2026-06-28", partial: false, count: 0, totals: { load: 0, distance: 0, duration: 0 }, by_group: {}, count_by_group: {} },
    { bucket: "2026-06-29", start: "2026-06-29", end: "2026-07-05", partial: false, count: 2, totals: { load: 180, distance: 24, duration: 2.4 }, by_group: { run: { load: 180, distance: 24, duration: 2.4 } }, count_by_group: { run: 2 } },
    { bucket: "2026-07-06", start: "2026-07-06", end: "2026-07-12", partial: true, count: 1, totals: { load: 90, distance: 12, duration: 1.2 }, by_group: { run: { load: 90, distance: 12, duration: 1.2 } }, count_by_group: { run: 1 } },
  ],
  trends: {
    load: { direction: "flat", slope: 0, slope_unit: "per_bucket", reason: null },
    distance: { direction: "flat", slope: 0, slope_unit: "per_bucket", reason: null },
    duration: { direction: "flat", slope: 0, slope_unit: "per_bucket", reason: null },
  },
  quality: { sample_count: 6, bucket_count: 4, level: "sufficient" },
  coverage: {
    load: { state: "current", ratio: 1, sample_count: 6, expected_count: 6, reason: null },
    distance: { state: "current", ratio: 1, sample_count: 6, expected_count: 6, reason: null },
    duration: { state: "current", ratio: 1, sample_count: 6, expected_count: 6, reason: null },
  },
  algorithm_version: "test",
  missing_reason: null,
};

function installSuccessHandlers() {
  server.use(
    http.get(/\/api\/v1\/reports\/weekly-volume/, () => HttpResponse.json(WEEKLY_VOLUME)),
    http.get("/api/v1/preferences/display", () => HttpResponse.json({
      key: "display",
      value: { schema_version: 1, theme: "system", density: "comfortable", units: "metric", week_start: "monday" },
      reasons: [],
    })),
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => (
      HttpResponse.json(panelResponse(String(params.panelId)))
    )),
    http.get("/api/v1/dashboard/layout", () => HttpResponse.json({ panels: [] })),
    http.put("/api/v1/dashboard/layout", () => HttpResponse.json({ panels: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({
      items: [{
        id: 1,
        date: "2026-07-12",
        start_time: "2026-07-12T07:00:00Z",
        sport: "running",
        title: "今日長跑",
        distance_m: 10000,
        duration_s: 3000,
        pace_s_per_km: 300,
        load: 80,
        excluded: false,
        tags: [],
        equipment: [],
      }],
      page: 1,
      page_size: 5,
      total: 1,
    })),
  );
}

function renderDashboard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <BrowserRouter>
          <DashboardPage />
        </BrowserRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

beforeEach(installSuccessHandlers);

test("renders all core panels and maintenance status", async () => {
  renderDashboard();
  expect(await screen.findByRole("heading", { name: "儀表板" })).toBeInTheDocument();
  expect(await screen.findByText("活動總覽")).toBeInTheDocument();
  expect((await screen.findAllByText("需要維護")).length).toBeGreaterThan(0);
  expect(screen.getByText("分析快照已過期")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "先執行分析試跑" })).toBeInTheDocument();
  expect(await screen.findByText("恢復良好")).toBeInTheDocument();
  expect(await screen.findByText("今日長跑")).toBeInTheDocument();
  expect(screen.queryByText("[object Object]")).not.toBeInTheDocument();
  await userEvent.setup().click(screen.getByRole("button", { name: "編輯面板" }));
  expect(screen.getByText("面板顯示")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "下移面板 活動總覽" })).toBeInTheDocument();
});

test("keeps healthy panels usable while one panel fails and retries only that panel", async () => {
  let recoveryFails = true;
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => {
      if (params.panelId === "recovery" && recoveryFails) {
        return HttpResponse.json({ error: { message: "recovery unavailable" } }, { status: 500 });
      }
      return HttpResponse.json(panelResponse(String(params.panelId)));
    }),
  );
  renderDashboard();

  expect(await screen.findByText("今日長跑")).toBeInTheDocument();
  expect(await screen.findByText("恢復狀態 載入失敗")).toBeInTheDocument();
  const recoveryCard = screen.getByRole("heading", { name: "恢復狀態" }).closest(".dashboard-panel");
  expect(recoveryCard).not.toBeNull();
  recoveryFails = false;
  await userEvent.setup().click(within(recoveryCard as HTMLElement).getByRole("button", { name: "再試一次" }));
  expect(await within(recoveryCard as HTMLElement).findByText("恢復良好")).toBeInTheDocument();
  expect(screen.getByText("今日長跑")).toBeInTheDocument();
});

test("shows missing recovery as insufficient data instead of a zero score", async () => {
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => {
      if (params.panelId === "recovery") {
        return HttpResponse.json({
          ...panelResponse("recovery"),
          panel: {
            ...panels[3],
            data: {
              date: "2026-07-12",
              status: {
                light: "unknown",
                score: null,
                components: {},
                freshness: { hrv: "missing", sleep: "missing" },
                missing_reasons: ["hrv:missing", "sleep:missing"],
              },
            },
          },
        });
      }
      return HttpResponse.json(panelResponse(String(params.panelId)));
    }),
  );
  renderDashboard();

  expect(await screen.findByText("恢復資料不足")).toBeInTheDocument();
  // The reason codes are what the API reports; the panel has to translate them
  // and say where the data would come from, or it reads as a stuck interface.
  expect(screen.getByText("原因：缺少 HRV、缺少睡眠資料")).toBeInTheDocument();
  expect(screen.getByText(/只能由裝置提供/)).toBeInTheDocument();
  expect(screen.queryByText("hrv:missing、sleep:missing")).not.toBeInTheDocument();
  expect(screen.queryByText("0.0")).not.toBeInTheDocument();
});

test("exposes loading and an explicit all-panels-hidden empty state", async () => {
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", async ({ params }) => {
      await new Promise(() => undefined);
      return HttpResponse.json(panelResponse(String(params.panelId)));
    }),
  );
  const pending = renderDashboard();
  expect(pending.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  pending.unmount();

  server.resetHandlers();
  installSuccessHandlers();
  server.use(
    http.get("/api/v1/dashboard/layout", () => HttpResponse.json({
      panels: LAYOUT_IDS.map((id, order) => ({ id, visible: false, order, width: 1 })),
    })),
  );
  renderDashboard();
  expect(await screen.findByText("所有儀表板面板皆已隱藏")).toBeInTheDocument();
});

test("labels partial sync without exposing a raw enum", async () => {
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => {
      if (params.panelId === "sync") {
        return HttpResponse.json({
          ...panelResponse("sync"),
          panel: {
            ...panels[6],
            data: {
              last: {
                status: "partial",
                ended_at: "2026-07-12T08:00:00Z",
              },
            },
          },
        });
      }
      return HttpResponse.json(panelResponse(String(params.panelId)));
    }),
  );
  renderDashboard();
  const partial = await screen.findByText("部分完成");
  expect(partial.closest(".ui-status")).toHaveClass("ui-status-caution");
  expect(screen.queryByText("partial")).not.toBeInTheDocument();
});

test("keeps typed and unexpected panel failures isolated", async () => {
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => {
      if (params.panelId === "recovery") {
        return HttpResponse.json({
          error: {
            code: "schema_upgrade_required",
            message: "typed dashboard fixture",
            details: {},
            request_id: "dashboard-state-test",
          },
        }, { status: 409 });
      }
      if (params.panelId === "prognosis") {
        return HttpResponse.text("not-json", { status: 500 });
      }
      return HttpResponse.json(panelResponse(String(params.panelId)));
    }),
  );
  renderDashboard();
  expect(await screen.findByText("恢復狀態 載入失敗")).toBeInTheDocument();
  expect(screen.getByText(/HTTP 409/)).toBeInTheDocument();
  expect(await screen.findByText("成績預測 載入失敗")).toBeInTheDocument();
  expect(await screen.findByText("今日長跑")).toBeInTheDocument();
});

test("dashboard toast can be dismissed manually after a saved layout change", async () => {
  renderDashboard();
  const user = userEvent.setup();
  await screen.findByText("今日長跑");
  await user.click(screen.getByRole("button", { name: "編輯面板" }));
  await user.click(screen.getByRole("checkbox", { name: "活動總覽" }));

  expect(await screen.findByText("面板配置已儲存")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "關閉通知" }));
  expect(screen.queryByText("面板配置已儲存")).not.toBeInTheDocument();
});

test("dashboard toast closes automatically after five seconds", async () => {
  const timerSpy = vi.spyOn(window, "setTimeout");
  renderDashboard();
  const user = userEvent.setup();
  await screen.findByText("今日長跑");
  await user.click(screen.getByRole("button", { name: "編輯面板" }));
  await user.click(screen.getByRole("checkbox", { name: "活動總覽" }));
  await screen.findByText("面板配置已儲存");

  const dismiss = timerSpy.mock.calls.find(([, delay]) => delay === 5000)?.[0];
  expect(typeof dismiss).toBe("function");
  act(() => {
    if (typeof dismiss === "function") dismiss();
  });
  expect(screen.queryByText("面板配置已儲存")).not.toBeInTheDocument();
  timerSpy.mockRestore();
});

test("summary period switch requests a narrower window and marks the active choice", async () => {
  const requested: string[] = [];
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params, request }) => {
      const url = new URL(request.url);
      requested.push(`${url.searchParams.get("from")}..${url.searchParams.get("to")}`);
      return HttpResponse.json(panelResponse(String(params.panelId)));
    }),
  );
  renderDashboard();
  const user = userEvent.setup();
  await screen.findByText("今日長跑");

  const group = screen.getByRole("group", { name: "摘要期間" });
  expect(within(group).getByRole("button", { name: "近 30 天" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const rollingWindow = requested[0];
  expect(rollingWindow).toBeDefined();

  requested.length = 0;
  await user.click(within(group).getByRole("button", { name: "每日" }));

  expect(within(group).getByRole("button", { name: "每日" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const dayWindow = await vi.waitFor(() => {
    expect(requested.length).toBeGreaterThan(0);
    return requested[0];
  });
  const [dayFrom, dayTo] = dayWindow.split("..");
  expect(dayFrom).toBe(dayTo);
  expect(dayWindow).not.toBe(rollingWindow);
});


test("prognosis summarises per distance instead of repeating one label", async () => {
  // The API emits one item per (distance, model). Slicing the first four used
  // to render "5 km" three times with three different times, which reads as a
  // broken number rather than as three methods disagreeing.
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => {
      if (params.panelId === "prognosis") {
        return HttpResponse.json({
          ...panelResponse("prognosis"),
          panel: {
            ...panels.find((panel) => panel.id === "prognosis"),
            data: {
              items: [
                { target_key: "5k", label: "5 km", model: "riegel", predicted_s: 2010,
                  quality: { level: "stale" } },
                { target_key: "5k", label: "5 km", model: "cameron", predicted_s: 2010,
                  quality: { level: "good" } },
                { target_key: "5k", label: "5 km", model: "vdot", predicted_s: 1320,
                  quality: { level: "good" } },
                { target_key: "10k", label: "10 km", model: "riegel", predicted_s: 2742,
                  quality: { level: "good" } },
                { target_key: "10k", label: "10 km", model: "vdot", predicted_s: 2742,
                  quality: { level: "good" } },
              ],
            },
          },
        });
      }
      return HttpResponse.json(panelResponse(String(params.panelId)));
    }),
  );
  renderDashboard();

  // Three 5 km methods spanning 22–34 minutes collapse to one row that says so.
  expect(await screen.findByText(/22–34 分/)).toBeInTheDocument();
  expect(screen.getByText(/3 種模型/)).toBeInTheDocument();
  // The least confident method decides the label, not whichever came first.
  expect(screen.getByText(/依據已久/)).toBeInTheDocument();
  // Agreeing methods show a single figure rather than a zero-width range.
  expect(screen.getByText(/^46 分 · 良好/)).toBeInTheDocument();
  expect(screen.getAllByText("5 km")).toHaveLength(1);
});

test("load figures arrive with the arithmetic and the athlete's own range", async () => {
  // A bare "CTL 49" is not readable. The panel now says what the number is
  // against — the peak this athlete has reached — and shows the subtraction
  // behind TSB rather than only its result.
  installSuccessHandlers();
  server.use(
    http.get("/api/v1/dashboard/panels/load", () =>
      HttpResponse.json({
        from: "2026-06-13",
        to: "2026-07-12",
        analysis,
        panel: {
          id: "load",
          title: "訓練負荷",
          configurable: true,
          status: "ok",
          data: {
            date: "2026-07-12",
            ctl: 48.8,
            atl: 51.7,
            tsb: -2.8,
            ac_ratio: 1.06,
            ctl_max: 123.5,
            atl_max: 189.7,
            ctl_pct_all_time_max: 39.5,
            atl_pct_all_time_max: 27.2,
            tsb_band: "neutral",
            ac_ratio_band: "balanced",
            algorithm_version: "daily:v2",
            computed_at: "2026-07-12T00:00:00+08:00",
          },
        },
      }),
    ),
  );
  renderDashboard();

  expect(await screen.findByText("歷史最高 123.5 · 40%")).toBeInTheDocument();
  expect(screen.getByText("歷史最高 189.7 · 27%")).toBeInTheDocument();
  expect(screen.getByText("48.8 − 51.7 · 中性")).toBeInTheDocument();
  expect(screen.getByText("51.7 ÷ 48.8 · 均衡")).toBeInTheDocument();
  // And each one can be looked up without leaving for the navigation.
  expect(screen.getByRole("link", { name: "TSB 的說明" })).toHaveAttribute(
    "href",
    "/glossary#tsb",
  );
});

test("a panel that is fine does not announce that it is fine", async () => {
  // "資料正常" stood above all eight panels at once, which is the same as
  // saying nothing while occupying the line the panel name should lead. The
  // states that do vary still announce themselves.
  installSuccessHandlers();
  renderDashboard();

  // Wait for the state that does vary, so every panel has settled.
  expect((await screen.findAllByText("需要維護")).length).toBeGreaterThan(0);
  expect(screen.queryByText("資料正常")).not.toBeInTheDocument();
});

test("renders coach guidance banner with contextual advice and deep links", async () => {
  installSuccessHandlers();
  renderDashboard();

  expect(await screen.findByRole("complementary", { name: "今日教練視角洞察" })).toBeInTheDocument();
  expect(screen.getByText("教練視角洞察")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "表現與負荷趨勢 →" })).toHaveAttribute("href", "/performance");
  expect(screen.getByRole("link", { name: "恢復日誌與體感 →" })).toHaveAttribute("href", "/recovery");
});

function overridePanelData(overrides: Record<string, Record<string, unknown>>) {
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => {
      const id = String(params.panelId);
      const response = panelResponse(id);
      if (!overrides[id]) return HttpResponse.json(response);
      return HttpResponse.json({
        ...response,
        panel: { ...response.panel, status: "ok", data: overrides[id] },
      });
    }),
  );
}

const YELLOW_RECOVERY = {
  date: "2026-07-12",
  status: { light: "yellow", score: 60, components: {}, freshness: {}, missing_reasons: [] },
};

test("a recovery warning is not reported as a load warning", async () => {
  overridePanelData({
    load: { ctl: 40, atl: 41, tsb: -1, tsb_band: "neutral", ac_ratio: 1, ac_ratio_band: "balanced" },
    recovery: YELLOW_RECOVERY,
  });
  renderDashboard();

  expect(await screen.findByText("恢復指標需要留意")).toBeInTheDocument();
  expect(screen.queryByText("負荷迅速累積，注意節奏控制")).not.toBeInTheDocument();
});

test("a rising load ratio is still named as the reason", async () => {
  overridePanelData({
    load: { ctl: 40, atl: 56, tsb: -16, tsb_band: "productive", ac_ratio: 1.4, ac_ratio_band: "elevated_load" },
    recovery: YELLOW_RECOVERY,
  });
  renderDashboard();

  expect(await screen.findByText("負荷迅速累積，注意節奏控制")).toBeInTheDocument();
});

test("the overview does not show progress against a goal nobody set", async () => {
  renderDashboard();

  expect(await screen.findByText("30.0 km")).toBeInTheDocument();
  expect(screen.queryByText(/運動目標/)).not.toBeInTheDocument();
});

test("an untitled activity is named by its sport in the reader's language", async () => {
  server.use(
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({
      items: [{
        id: 1, date: "2026-07-12", start_time: "2026-07-12T07:00:00Z", sport: "running", title: null,
        distance_m: 10000, duration_s: 3000, pace_s_per_km: 300, load: 80, excluded: false, tags: [], equipment: [],
      }],
      page: 1, page_size: 5, total: 1,
    })),
  );
  renderDashboard();

  expect(await screen.findByRole("link", { name: /跑步/ })).toHaveAttribute("href", "/activities/1");
  expect(screen.queryByText("running")).not.toBeInTheDocument();
});
