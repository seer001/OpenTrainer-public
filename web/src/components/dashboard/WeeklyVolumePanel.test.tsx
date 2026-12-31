import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";

import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { WeeklyVolumePanel } from "./WeeklyVolumePanel";

const BODY = {
  weeks: 3,
  week_start: "monday",
  from: "2026-08-10",
  to: "2026-08-30",
  metrics: [
    { name: "load", unit: "TRIMP", aggregation: "sum" },
    { name: "distance", unit: "km", aggregation: "sum" },
    { name: "duration", unit: "h", aggregation: "sum" },
  ],
  groups: ["run", "cycle"],
  points: [
    { bucket: "2026-08-10", start: "2026-08-10", end: "2026-08-16", partial: false, count: 4, totals: { load: 300, distance: 40, duration: 4 }, by_group: { run: { load: 200, distance: 25, duration: 2.5 }, cycle: { load: 100, distance: 15, duration: 1.5 } }, count_by_group: { run: 3, cycle: 1 } },
    { bucket: "2026-08-17", start: "2026-08-17", end: "2026-08-23", partial: false, count: 2, totals: { load: 150, distance: 20, duration: 2 }, by_group: { run: { load: 150, distance: 20, duration: 2 } }, count_by_group: { run: 2 } },
    { bucket: "2026-08-24", start: "2026-08-24", end: "2026-08-30", partial: true, count: 1, totals: { load: 90, distance: 12, duration: 1 }, by_group: { run: { load: 90, distance: 12, duration: 1 } }, count_by_group: { run: 1 } },
  ],
  trends: {
    load: { direction: "down", slope: -50, slope_unit: "per_bucket", reason: null },
    distance: { direction: "down", slope: -5, slope_unit: "per_bucket", reason: null },
    duration: { direction: "down", slope: -0.5, slope_unit: "per_bucket", reason: null },
  },
  quality: { sample_count: 7, bucket_count: 3, level: "sufficient" },
  coverage: {
    load: { state: "current", ratio: 1, sample_count: 7, expected_count: 7, reason: null },
    distance: { state: "current", ratio: 1, sample_count: 7, expected_count: 7, reason: null },
    duration: { state: "current", ratio: 1, sample_count: 7, expected_count: 7, reason: null },
  },
  algorithm_version: "test",
  missing_reason: null,
};

function renderPanel() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter><WeeklyVolumePanel /></MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

function serve(body: Record<string, unknown> = BODY, onRequest?: () => void) {
  server.use(
    http.get(/\/api\/v1\/reports\/weekly-volume/, () => {
      onRequest?.();
      return HttpResponse.json(body);
    }),
  );
}

test("offers the three volume metrics and the sports actually trained", async () => {
  serve();
  renderPanel();

  expect(await screen.findByRole("button", { name: "負荷" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "距離" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "時間" })).toBeInTheDocument();
  const select = screen.getByLabelText("運動");
  expect(within(select).getByRole("option", { name: "全部運動" })).toBeInTheDocument();
  expect(within(select).getByRole("option", { name: "跑步" })).toBeInTheDocument();
  expect(within(select).getByRole("option", { name: "自行車" })).toBeInTheDocument();
});

test("switching metric or sport costs no extra request", async () => {
  let requests = 0;
  serve(BODY, () => { requests += 1; });
  const { container } = renderPanel();
  await screen.findByRole("button", { name: "距離" });
  expect(requests).toBe(1);

  // Every metric and every sport arrives in one response, so both switches are
  // instant rather than a page change.
  await userEvent.click(screen.getByRole("button", { name: "距離" }));
  await userEvent.selectOptions(screen.getByLabelText("運動"), "cycle");
  expect(requests).toBe(1);

  await userEvent.hover(container.querySelectorAll(".weekly-volume-hit")[0]);
  expect(container.querySelector(".weekly-volume-total")).toHaveTextContent("15 km · 1 筆");
});

test("no training says so rather than drawing an empty chart", async () => {
  serve({
    ...BODY,
    groups: [],
    points: BODY.points.map((point) => ({
      ...point,
      count: 0,
      totals: { load: 0, distance: 0, duration: 0 },
      by_group: {},
      count_by_group: {},
    })),
    quality: { sample_count: 0, bucket_count: 3, level: "insufficient" },
    missing_reason: "no_data",
  });
  renderPanel();

  expect(await screen.findByText("近 12 週沒有可統計的訓練")).toBeInTheDocument();
});

test("a failed request offers a retry instead of an empty panel", async () => {
  server.use(
    http.get(/\/api\/v1\/reports\/weekly-volume/, () =>
      HttpResponse.json({ error: { code: "boom", message: "failed" } }, { status: 500 })),
  );
  renderPanel();

  expect(await screen.findByText("週總量無法載入")).toBeInTheDocument();
});
