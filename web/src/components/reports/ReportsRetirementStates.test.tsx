import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { BrowserRouter } from "react-router-dom";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";

import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { ReportsPage, type ReportFocus } from "./ReportsPage";

type ReportScenario = {
  focus: Extract<ReportFocus, "weekly" | "statistics">;
  title: string;
  endpoint: string;
  emptyLabel: string;
  missingLabel: string;
  errorLabel: string;
  base: Record<string, unknown>;
};

const weeklyBase = {
  from: "2026-04-01",
  to: "2026-07-12",
  weeks: 16,
  algorithm_version: "weekly:v1",
  items: [],
  latest_tsb: null,
  vo2max_direction: null,
};

const statisticsBase = {
  from: "2025-07-12",
  to: "2026-07-12",
  frequency: "week",
  volume_metric: "distance",
  algorithm_version: "statistics:v1",
  mileage: [],
  records: [],
  sport_distribution: [],
  group_distribution: [],
  climbs: [],
  streaks: { current: 0, longest: 0 },
  calendar: [],
  seasons: [],
  achievements: [],
};

const scenarios: ReportScenario[] = [
  {
    focus: "weekly",
    title: "週報",
    endpoint: "/api/v1/reports/weekly",
    emptyLabel: "這段期間沒有週報資料",
    missingLabel: "週報資料不足",
    errorLabel: "週報無法載入",
    base: weeklyBase,
  },
  {
    focus: "statistics",
    title: "統計",
    endpoint: "/api/v1/reports/statistics",
    emptyLabel: "這段期間沒有統計明細",
    missingLabel: "統計資料不足",
    errorLabel: "統計資料無法載入",
    base: statisticsBase,
  },
];

function endpointPattern(endpoint: string): RegExp {
  return new RegExp(`${endpoint}(?:\\?|$)`);
}

function response(
  scenario: ReportScenario,
  state: "current" | "partial" | "missing",
): Record<string, unknown> {
  return {
    ...scenario.base,
    coverage: {
      state,
      ratio: state === "current" ? 1 : state === "partial" ? 0.5 : 0,
      sample_count: state === "missing" ? 0 : 1,
      expected_count: state === "partial" ? 2 : state === "missing" ? 0 : 1,
      reason: state === "partial"
        ? "activity_coverage_incomplete"
        : state === "missing"
          ? "no_activities_in_window"
          : null,
    },
    ...(state === "missing" ? { missing_reason: "no_activities_in_window" } : {}),
  };
}

function renderFocus(focus: ReportScenario["focus"]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <BrowserRouter>
          <ReportsPage focus={focus} />
        </BrowserRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

describe.each(scenarios)("$title retirement UI states", (scenario) => {
  test("loading", () => {
    server.use(
      http.get(endpointPattern(scenario.endpoint), async () => {
        await new Promise(() => undefined);
        return HttpResponse.json({});
      }),
    );
    const view = renderFocus(scenario.focus);
    expect(view.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  });

  test("empty", async () => {
    server.use(
      http.get(
        endpointPattern(scenario.endpoint),
        () => HttpResponse.json(response(scenario, "current")),
      ),
    );
    renderFocus(scenario.focus);
    expect(await screen.findByText(scenario.emptyLabel)).toBeInTheDocument();
  });

  test("missing", async () => {
    server.use(
      http.get(
        endpointPattern(scenario.endpoint),
        () => HttpResponse.json(response(scenario, "missing")),
      ),
    );
    renderFocus(scenario.focus);
    expect(await screen.findByText(scenario.missingLabel)).toBeInTheDocument();
  });

  test("partial", async () => {
    server.use(
      http.get(
        endpointPattern(scenario.endpoint),
        () => HttpResponse.json(response(scenario, "partial")),
      ),
    );
    renderFocus(scenario.focus);
    const coverage = await screen.findByText("資料涵蓋率 50%");
    expect(coverage.closest(".ui-status")).toHaveClass("ui-status-caution");
  });

  test("typed error", async () => {
    server.use(
      http.get(endpointPattern(scenario.endpoint), () => HttpResponse.json({
        error: {
          code: "schema_upgrade_required",
          message: "typed retirement fixture",
          details: {},
          request_id: "retirement-report-state",
        },
      }, { status: 409 })),
    );
    renderFocus(scenario.focus);
    expect(await screen.findByText(scenario.errorLabel)).toBeInTheDocument();
  });

  test("unexpected error", async () => {
    server.use(
      http.get(
        endpointPattern(scenario.endpoint),
        () => HttpResponse.text("not-json", { status: 500 }),
      ),
    );
    renderFocus(scenario.focus);
    expect(await screen.findByText(scenario.errorLabel)).toBeInTheDocument();
  });
});

describe("report date range", () => {
  test("statistics requests the selected window, not a fixed trailing year", async () => {
    const requested: string[] = [];
    server.use(
      http.get(endpointPattern("/api/v1/reports/statistics"), ({ request }) => {
        const url = new URL(request.url);
        requested.push(`${url.searchParams.get("from")}..${url.searchParams.get("to")}`);
        return HttpResponse.json(response(scenarios[1], "current"));
      }),
    );
    const user = userEvent.setup();
    renderFocus("statistics");
    await screen.findByText(scenarios[1].emptyLabel);
    const initial = requested[0];
    expect(initial).toBeDefined();

    requested.length = 0;
    await user.click(screen.getByRole("button", { name: "近 3 個月" }));

    const narrowed = await vi.waitFor(() => {
      expect(requested.length).toBeGreaterThan(0);
      return requested[0];
    });
    expect(narrowed).not.toBe(initial);
    expect(narrowed.split("..")[0] > initial.split("..")[0]).toBe(true);
  });

  test("an inverted range holds the last valid window instead of sending a 400", async () => {
    const requested: string[] = [];
    server.use(
      http.get(endpointPattern("/api/v1/reports/statistics"), ({ request }) => {
        const url = new URL(request.url);
        requested.push(`${url.searchParams.get("from")}..${url.searchParams.get("to")}`);
        return HttpResponse.json(response(scenarios[1], "current"));
      }),
    );
    renderFocus("statistics");
    await screen.findByText(scenarios[1].emptyLabel);
    const before = requested.at(-1);

    fireEvent.change(screen.getByLabelText("起始日期"), { target: { value: "2099-01-01" } });

    expect(await screen.findByRole("alert")).toHaveTextContent("區間未套用");
    expect(requested.at(-1)).toBe(before);
  });
});
