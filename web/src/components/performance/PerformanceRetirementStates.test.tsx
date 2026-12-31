import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { BrowserRouter } from "react-router-dom";
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { PerformancePage, type PerformanceFocus } from "./PerformancePage";

const shape = {
  from: "2026-04-14",
  to: "2026-07-12",
  as_of: "2026-07-12",
  days: 90,
  source: "daily_analysis",
  algorithm_version: "daily-bundle:v2",
  latest: {
    ctl: 40,
    atl: 50,
    ac_ratio: 1.2,
    effective_vo2max_shape: 48,
    marathon_shape: 62,
  },
  points: [{ date: "2026-07-12", ctl: 40, atl: 50, tsb: -10 }],
};

const prognosis = {
  as_of: "2026-07-12",
  items: [],
  shape_adjustment: { applied: false },
  quality: { level: "insufficient", reason: "no_run_bests" },
};

const currentCoverage = {
  state: "current",
  ratio: 1,
  sample_count: 1,
  expected_count: 1,
  reason: null,
};

const partialCoverage = {
  state: "partial",
  ratio: 0.5,
  sample_count: 1,
  expected_count: 2,
  reason: "coverage_incomplete",
};

const missingCoverage = {
  state: "missing",
  ratio: 0,
  sample_count: 0,
  expected_count: 0,
  reason: "no_eligible_data",
};

type DomainScenario = {
  focus: PerformanceFocus;
  title: string;
  endpoint: string;
  emptyLabel: string;
  missingLabel: string;
  errorLabel: string;
  empty: Record<string, unknown>;
  partial: Record<string, unknown>;
  missing: Record<string, unknown>;
};

function endpointPattern(endpoint: string): RegExp {
  return new RegExp(`${endpoint}(?:\\?|$)`);
}

const loadBase = {
  from: "2026-04-14",
  to: "2026-07-12",
  as_of: "2026-07-12",
  days: 90,
  algorithm_version: "daily-bundle:v2",
  latest: null,
  points: [],
  sport_ctl: [],
  relative_trimp: [],
};

const fitnessBase = {
  from: "2026-04-14",
  to: "2026-07-12",
  as_of: "2026-07-12",
  days: 90,
  algorithm_version: "fitness:v1",
  effective_vo2: {
    estimate: 49,
    shape: 48,
    sample_count: 1,
    correction_factor: 1,
    freshness: "current",
    algorithm_version: "vo2shape:v2-mean30",
  },
  marathon_shape: {
    shape_pct: 65,
    mileage_component: 60,
    long_run_component: 70,
    weekly_mileage_km: 42,
    long_run_completion: 0.8,
    target_distance_km: 42.195,
    mileage_weight: 0.6,
    mileage_window_weeks: 6,
    long_run_window_weeks: 12,
    long_run_count: 4,
    freshness: "current",
    algorithm_version: "marathon:v2",
  },
  vdot: null,
  daniels_paces: [],
  effective_vo2_points: [],
  native_vo2_points: [],
  pb_progression: [],
};

const runningFormBase = {
  from: "2026-04-14",
  to: "2026-07-12",
  as_of: "2026-07-12",
  days: 90,
  algorithm_version: "running-form:v1-roll10",
  metric_coverage: [{
    metric: "cadence",
    unit: "spm",
    state: "current",
    ratio: 1,
    sample_count: 1,
    expected_count: 1,
  }],
  provenance: {
    source_owner: "Garmin activity summary",
    formula_owner: "opentrainer.analysis.metrics.running_form_trends",
    method: "last_10_valid_observations_arithmetic_mean",
    sources: ["activities"],
    source_date: "2026-07-12",
  },
  points: [],
};

const thresholdsBase = {
  from: "2026-04-14",
  to: "2026-07-12",
  as_of: "2026-07-12",
  days: 90,
  algorithm_version: "thresholds:v1-source-precedence",
  metric_coverage: [],
  provenance: [],
  latest: {
    running_lthr_bpm: null,
    running_lt_pace_s_per_km: null,
    running_lt_power_w: null,
    cycling_lthr_bpm: null,
    dfa_hrvt1_bpm: null,
    dfa_hrvt2_bpm: null,
  },
  points: [],
};

const cyclingBase = {
  from: "2026-04-14",
  to: "2026-07-12",
  as_of: "2026-07-12",
  days: 90,
  algorithm_version: "cycling:v1-ftp-precedence",
  component_coverage: [],
  provenance: [],
  rides_total: 0,
  moving_time_h: 0,
  distance_km: 0,
  cycling_vo2max: null,
  latest_ftp_w: null,
  ftp_provenance: { method: "none" },
  ftp_points: [],
  weekly_load: [],
  zones: [],
  volume: [],
};

const scenarios: DomainScenario[] = [
  {
    focus: "load",
    title: "訓練負荷與狀態",
    endpoint: "/api/v1/performance/load",
    emptyLabel: "沒有負荷歷史資料",
    missingLabel: "負荷資料不足",
    errorLabel: "負荷分析無法載入",
    empty: { ...loadBase, coverage: currentCoverage },
    partial: {
      ...loadBase,
      coverage: partialCoverage,
      latest: { ctl: 40, atl: 50, tsb: -10, ac_ratio: 1.2, easy_trimp: 30 },
      points: [{
        date: "2026-07-12",
        trimp: 60,
        ctl: 40,
        atl: 50,
        tsb: -10,
        ac_ratio: 1.2,
        monotony: null,
        strain: null,
      }],
    },
    missing: {
      ...loadBase,
      coverage: missingCoverage,
      missing_reason: "no_heart_rate_activities",
    },
  },
  {
    focus: "fitness",
    title: "體能與成績預測",
    endpoint: "/api/v1/performance/fitness",
    emptyLabel: "沒有體能歷史資料",
    missingLabel: "體能資料不足",
    errorLabel: "體能分析無法載入",
    empty: { ...fitnessBase, coverage: currentCoverage },
    partial: {
      ...fitnessBase,
      coverage: partialCoverage,
      effective_vo2_points: [{ activity_id: 1, date: "2026-07-12", vo2max: 49 }],
    },
    missing: {
      ...fitnessBase,
      coverage: missingCoverage,
      missing_reason: "no_eligible_runs",
      effective_vo2: {
        ...fitnessBase.effective_vo2,
        estimate: null,
        shape: null,
        sample_count: 0,
        freshness: "missing",
      },
    },
  },
  {
    focus: "running-form",
    title: "跑步姿勢與效率",
    endpoint: "/api/v1/performance/running-form",
    emptyLabel: "沒有跑步姿勢歷史",
    missingLabel: "跑步姿勢資料不足",
    errorLabel: "跑步姿勢分析無法載入",
    empty: { ...runningFormBase, coverage: currentCoverage },
    partial: {
      ...runningFormBase,
      coverage: partialCoverage,
      points: [{
        activity_id: 1,
        date: "2026-07-12",
        sport: "running",
        metric: "cadence",
        value: 178,
        rolling_10: 177,
        unit: "spm",
      }],
    },
    missing: {
      ...runningFormBase,
      coverage: missingCoverage,
      missing_reason: "running_dynamics_not_provided",
      metric_coverage: [],
    },
  },
  {
    focus: "thresholds",
    title: "乳酸閾值與 DFA HRVT",
    endpoint: "/api/v1/performance/thresholds",
    emptyLabel: "沒有閾值歷史",
    missingLabel: "閾值資料不足",
    errorLabel: "閾值分析無法載入",
    empty: { ...thresholdsBase, coverage: currentCoverage },
    partial: {
      ...thresholdsBase,
      coverage: partialCoverage,
      latest: { ...thresholdsBase.latest, running_lthr_bpm: 170 },
      points: [{
        date: "2026-07-12",
        activity_id: 1,
        method: "garmin",
        sport: "running",
        lthr_bpm: 170,
        lt_pace_s_per_km: null,
        lt_power_w: null,
        hrvt1_bpm: null,
        hrvt2_bpm: null,
        hrvt1_pace_s_per_km: null,
        hrvt2_pace_s_per_km: null,
        quality: "ok",
      }],
    },
    missing: {
      ...thresholdsBase,
      coverage: missingCoverage,
      missing_reason: "thresholds_not_provided",
    },
  },
  {
    focus: "cycling",
    title: "單車表現",
    endpoint: "/api/v1/performance/cycling",
    emptyLabel: "沒有單車歷史資料",
    missingLabel: "單車資料不足",
    errorLabel: "單車分析無法載入",
    empty: { ...cyclingBase, coverage: currentCoverage },
    partial: {
      ...cyclingBase,
      coverage: partialCoverage,
      rides_total: 1,
      moving_time_h: 1,
      distance_km: 25,
      weekly_load: [{
        week_end: "2026-07-12",
        tss: 80,
        if_mean: 0.8,
        rides: 1,
        tss_coverage: 0.5,
      }],
    },
    missing: {
      ...cyclingBase,
      coverage: missingCoverage,
      missing_reason: "no_cycling_activities",
    },
  },
];

function installCommonHandlers(): void {
  server.use(
    http.get(/\/api\/v1\/performance\/shape/, () => HttpResponse.json(shape)),
    http.get(/\/api\/v1\/performance\/prognosis/, () => HttpResponse.json(prognosis)),
  );
}

function renderFocus(focus: PerformanceFocus) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <BrowserRouter>
          <PerformancePage focusDomain={focus} />
        </BrowserRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

describe.each(scenarios)("$title retirement UI states", (scenario) => {
  test("loading", async () => {
    installCommonHandlers();
    server.use(
      http.get(endpointPattern(scenario.endpoint), async () => {
        await new Promise(() => undefined);
        return HttpResponse.json({});
      }),
    );
    const view = renderFocus(scenario.focus);
    expect(await screen.findByRole("heading", { level: 1, name: scenario.title })).toBeInTheDocument();
    expect(view.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  });

  test("empty", async () => {
    installCommonHandlers();
    server.use(http.get(endpointPattern(scenario.endpoint), () => HttpResponse.json(scenario.empty)));
    renderFocus(scenario.focus);
    expect(await screen.findByText(scenario.emptyLabel)).toBeInTheDocument();
  });

  test("missing", async () => {
    installCommonHandlers();
    server.use(http.get(endpointPattern(scenario.endpoint), () => HttpResponse.json(scenario.missing)));
    renderFocus(scenario.focus);
    expect(await screen.findByText(scenario.missingLabel)).toBeInTheDocument();
  });

  test("partial", async () => {
    installCommonHandlers();
    server.use(http.get(endpointPattern(scenario.endpoint), () => HttpResponse.json(scenario.partial)));
    renderFocus(scenario.focus);
    const coverage = (await screen.findAllByText("資料涵蓋率 50%"))
      .find((element) => element.closest(".ui-status"));
    expect(coverage?.closest(".ui-status")).toHaveClass("ui-status-caution");
  });

  test("typed error", async () => {
    installCommonHandlers();
    server.use(
      http.get(endpointPattern(scenario.endpoint), () => HttpResponse.json({
        error: {
          code: "schema_upgrade_required",
          message: "typed retirement fixture",
          details: {},
          request_id: "retirement-state-test",
        },
      }, { status: 409 })),
    );
    renderFocus(scenario.focus);
    expect(await screen.findByText(scenario.errorLabel)).toBeInTheDocument();
  });

  test("unexpected error", async () => {
    installCommonHandlers();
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
