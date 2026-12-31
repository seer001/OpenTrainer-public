import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { render, screen } from "@testing-library/react";
import { beforeEach, expect, test } from "vitest";

import { App } from "./App";
import { server } from "./test/setup";
import { ThemeProvider } from "./theme/ThemeProvider";

function renderApp() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "*", element: <App /> }], {
    initialEntries: ["/"],
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  const panelData: Record<string, unknown> = {
    activity_browser: { count: 0, distance_m: 0, duration_s: 0, load: 0 },
    load: {},
    performance: { latest: {}, points: [] },
    recovery: { date: "2026-07-12", status: { light: "unknown", score: null, missing_reasons: [] } },
    prognosis: { items: [] },
    training_plan: { planned_count: 0, target_load: 0, target_duration_s: 0 },
    sync: { last: null },
  };
  const panelTitles: Record<string, string> = {
    activity_browser: "活動總覽",
    load: "訓練負荷",
    performance: "表現趨勢",
    recovery: "恢復狀態",
    prognosis: "成績預測",
    training_plan: "訓練計畫",
    sync: "同步與資料新鮮度",
  };
  server.use(
    http.get("/api/v1/dashboard/panels/:panelId", ({ params }) => HttpResponse.json({
      from: "2026-06-13",
      to: "2026-07-12",
      analysis: {
        status: "current",
        reasons: [],
        requested_date: "2026-07-12",
        schema_version: 24,
        required_schema_version: 24,
        migration_required: false,
      },
      panel: {
        id: params.panelId,
        title: panelTitles[String(params.panelId)],
        configurable: true,
        status: "ok",
        data: panelData[String(params.panelId)],
      },
    })),
    http.get("/api/v1/dashboard/layout", () => HttpResponse.json({ panels: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ items: [], page: 1, page_size: 5, total: 0 })),
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
  );
});

test("renders the app shell and dashboard panels", async () => {
  renderApp();
  expect(await screen.findByRole("heading", { name: "活動總覽" })).toBeInTheDocument();
  expect(screen.getAllByRole("main")).toHaveLength(1);
});

test("shows a useful state when the dashboard API is unavailable", async () => {
  server.use(http.get("/api/v1/dashboard/panels/:panelId", () => HttpResponse.error()));
  renderApp();
  expect(await screen.findByText("活動總覽 載入失敗")).toBeInTheDocument();
  expect(screen.getAllByText(/無法連線到本機 API/).length).toBeGreaterThan(0);
  expect(screen.queryByRole("button", { name: "先執行分析試跑" })).not.toBeInTheDocument();
});
