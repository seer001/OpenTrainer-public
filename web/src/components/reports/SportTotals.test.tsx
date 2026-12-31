import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { server } from "../../test/setup";
import { SportTotals } from "./SportTotals";

const asked: URL[] = [];

beforeEach(() => {
  asked.length = 0;
  // Anchored on today, so the test pins today rather than the assertions.
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date(2026, 7, 27, 9, 0, 0));
  server.use(
    http.get(/\/api\/v1\/reports\/statistics/, ({ request }) => {
      asked.push(new URL(request.url));
      return HttpResponse.json({
        from: "2026-07-29",
        to: "2026-08-27",
        group_distribution: [
          { key: "run", count: 15, distance_km: 101.2, moving_time_h: 11.6, share_pct: 88 },
          { key: "hike", count: 4, distance_km: 9.22, moving_time_h: 2.04, share_pct: 8 },
        ],
        mileage: [], calendar: [], records: [], climbs: [], seasons: [], streaks: {},
        achievements: [], frequency: [], sport_distribution: [],
        coverage: { state: "current" }, algorithm_version: "daily-bundle:v2",
        volume_metric: "distance", missing_reason: null,
      });
    }),
  );
});

afterEach(() => vi.useRealTimers());

function renderTotals() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SportTotals />
    </QueryClientProvider>,
  );
}

test("totals are shown per sport with count and time beside the distance", async () => {
  renderTotals();

  expect(await screen.findByText("101 km")).toBeInTheDocument();
  expect(screen.getByText("15 次 · 11.6 小時")).toBeInTheDocument();
  // The analysis core's own group keys, translated.
  expect(screen.getByText("跑步")).toBeInTheDocument();
  expect(screen.getByText("健行")).toBeInTheDocument();
});

test("each window asks for its own range, anchored on today", async () => {
  renderTotals();
  await screen.findByText("101 km");
  expect(asked[0].searchParams.get("from")).toBe("2026-07-29"); // 30 days back
  expect(asked[0].searchParams.get("to")).toBe("2026-08-27");

  await userEvent.selectOptions(screen.getByRole("combobox"), "ytd");
  await waitFor(() => expect(asked.at(-1)?.searchParams.get("from")).toBe("2026-01-01"));

  // "All" has to reach back further than any training history, since the
  // reports range picker offers no way to ask for one.
  await userEvent.selectOptions(screen.getByRole("combobox"), "all");
  await waitFor(() => expect(asked.at(-1)?.searchParams.get("from")).toBe("1990-01-01"));
});
