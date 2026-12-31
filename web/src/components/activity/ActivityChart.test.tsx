import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import type { ActivityIntensityResponse, StreamsResponse } from "../../api/client";
import { ActivityChart } from "./ActivityChart";
import { computeSegmentStats } from "./segmentStats";

const streams = {
  activity_id: 1,
  source_point_count: 6,
  returned_point_count: 6,
  downsampled: false,
  available_series: ["hr", "pace_s_per_km"],
  series: {
    hr: [
      { timestamp: "2026-01-01T00:00:00Z", elapsed_s: 0, value: 120, hr_zone: "z1", movement_state: "running", segment_break_before: false },
      { timestamp: "2026-01-01T00:00:10Z", elapsed_s: 10, value: 140, hr_zone: "z2", movement_state: "running", segment_break_before: false },
      { timestamp: "2026-01-01T00:00:20Z", elapsed_s: 20, value: 160, hr_zone: "z4", movement_state: "walking", segment_break_before: true },
    ],
    pace_s_per_km: [
      { timestamp: "2026-01-01T00:00:00Z", elapsed_s: 0, value: 310, pace_zone: "z4", movement_state: "running", segment_break_before: false },
      { timestamp: "2026-01-01T00:00:12Z", elapsed_s: 12, value: 290, pace_zone: "z5", movement_state: "running", segment_break_before: false },
      { timestamp: "2026-01-01T00:00:20Z", elapsed_s: 20, value: 500, pace_zone: "z2", movement_state: "walking", segment_break_before: true },
    ],
  },
} satisfies StreamsResponse;

const intensity = {
  activity_id: 1,
  sport: "running",
  algorithm_version: "activity-intensity:v2-coverage-gated-ratios",
  timeline: { source_point_count: 6, returned_point_count: 6, downsampled: false, elapsed_span_s: 20, eligible_duration_s: 20, summary_duration_s: 20, coverage: 1, gap_s: 0, invalid_interval_count: 0, max_gap_s: 3 },
  metrics: [
    { key: "hr", state: "available", unit: "bpm", direction: "higher", basis: { kind: "manual_hr_cutpoints", sport: "running", value: null, unit: "bpm", cutpoints: [130, 145, 155, 170], source_date: "2025-12-31", method: "athlete_profile_event", quality: "manual", max_age_days: null, age_days: 1, source_id: 1, normalized_legacy_input: false }, zones: [{ key: "z1", label: "Z1", semantic_token: "zone-1", lower_bound: null, upper_bound: 130, lower_inclusive: false, upper_inclusive: false }, { key: "z2", label: "Z2", semantic_token: "zone-2", lower_bound: 130, upper_bound: 145, lower_inclusive: true, upper_inclusive: false }, { key: "z3", label: "Z3", semantic_token: "zone-3", lower_bound: 145, upper_bound: 155, lower_inclusive: true, upper_inclusive: false }, { key: "z4", label: "Z4", semantic_token: "zone-4", lower_bound: 155, upper_bound: 170, lower_inclusive: true, upper_inclusive: false }, { key: "z5", label: "Z5", semantic_token: "zone-5", lower_bound: 170, upper_bound: null, lower_inclusive: true, upper_inclusive: false }], time_in_zone: [], data_coverage: 1, observed_duration_s: 20, unclassified_duration_s: 0, missing_reason: null },
    { key: "pace", state: "available", unit: "s_per_km", direction: "lower", basis: { kind: "threshold_pace", sport: "running", value: 300, unit: "s_per_km", cutpoints: [], source_date: "2025-12-31", method: "garmin", quality: "ok", max_age_days: 180, age_days: 1, source_id: 2, normalized_legacy_input: false }, zones: [{ key: "z2", label: "Z2", semantic_token: "zone-2", lower_bound: 342, upper_bound: 387, lower_inclusive: true, upper_inclusive: false }, { key: "z4", label: "Z4", semantic_token: "zone-4", lower_bound: 297, upper_bound: 318, lower_inclusive: true, upper_inclusive: false }, { key: "z5", label: "Z5", semantic_token: "zone-5", lower_bound: null, upper_bound: 297, lower_inclusive: false, upper_inclusive: false }], time_in_zone: [], data_coverage: 1, observed_duration_s: 20, unclassified_duration_s: 0, missing_reason: null },
  ],
  run_walk: { state: "available", classifier_version: "run-walk:v2-cadence-provenance", running_s: 10, walking_s: 10, stopped_s: 0, unknown_s: 0, gap_s: 0, denominator_s: 20, running_ratio: 0.5, walking_ratio: 0.5, transition_count: 1, classified_coverage: 1, quality: "current", reason: null },
  points: [],
  warnings: [],
  provenance: { source_owner: "records", formula_owner: "opentrainer.analysis.intensity", as_of: "2026-01-01" },
} as ActivityIntensityResponse;

function setChartBounds(chart: Element) {
  Object.defineProperty(chart, "getBoundingClientRect", {
    configurable: true,
    value: () => ({ left: 0, top: 0, width: 640, height: 320, right: 640, bottom: 320, x: 0, y: 0, toJSON: () => ({}) }),
  });
}

test("synchronizes mouse, touch, and keyboard cursors by elapsed time", async () => {
  const user = userEvent.setup();
  const { container } = render(
    <ActivityChart
      streams={streams}
      activeSeries={["hr", "pace_s_per_km"]}
      intensity={intensity}
    />,
  );
  const charts = screen.getAllByRole("group", { name: /串流圖表/ });
  charts.forEach(setChartBounds);

  fireEvent.pointerMove(charts[0], { clientX: 350, pointerType: "mouse", pointerId: 1 });
  expect(container.querySelectorAll(".chart-cursor")).toHaveLength(2);
  expect(screen.getAllByText("140 bpm").length).toBeGreaterThan(0);
  expect(screen.getAllByText(/4:50 min\/km/).length).toBeGreaterThan(0);

  fireEvent.pointerLeave(charts[0]);
  expect(container.querySelectorAll(".chart-cursor")).toHaveLength(0);

  fireEvent.pointerDown(charts[0], { clientX: 622, pointerType: "touch", pointerId: 2 });
  fireEvent.pointerLeave(charts[0]);
  expect(container.querySelectorAll(".chart-cursor")).toHaveLength(2);
  expect(screen.getAllByText("160 bpm").length).toBeGreaterThan(0);

  charts[0].focus();
  await user.keyboard("{Escape}");
  expect(container.querySelectorAll(".chart-cursor")).toHaveLength(0);
  await user.keyboard("{Home}");
  expect(screen.getAllByText("120 bpm").length).toBeGreaterThan(0);
  expect(container.querySelectorAll(".chart-cursor")).toHaveLength(2);
});

test("uses one elapsed-time domain even when active series end at different times", () => {
  const unequalStreams = {
    ...streams,
    series: {
      ...streams.series,
      pace_s_per_km: [
        ...streams.series.pace_s_per_km.slice(0, 2),
        { ...streams.series.pace_s_per_km[2], timestamp: "2026-01-01T00:00:40Z", elapsed_s: 40 },
      ],
    },
  } satisfies StreamsResponse;

  const { container } = render(
    <ActivityChart
      streams={unequalStreams}
      activeSeries={["hr", "pace_s_per_km"]}
      intensity={intensity}
    />,
  );

  const axesWithSharedEnd = [...container.querySelectorAll(".chart-axes")].filter((axes) =>
    [...axes.querySelectorAll("text")].some((label) => label.textContent === "40 秒"),
  );
  expect(axesWithSharedEnd).toHaveLength(2);
});

test("selects cycling FTP zones instead of the unsupported running-power metric", () => {
  const powerStreams = {
    ...streams,
    available_series: ["power_w"],
    series: {
      power_w: streams.series.hr.map((point) => ({
        ...point,
        value: 220,
        hr_zone: null,
        power_zone: "z3",
      })),
    },
  } as StreamsResponse;
  const metricTemplate = intensity.metrics[0];
  const cyclingIntensity = {
    ...intensity,
    sport: "cycling",
    metrics: [
      {
        ...metricTemplate,
        key: "running_power",
        state: "unsupported",
        basis: null,
        zones: [],
        missing_reason: "running_power_not_supported_for_sport",
      },
      {
        ...metricTemplate,
        key: "cycling_power",
        unit: "w",
        basis: {
          ...metricTemplate.basis!,
          kind: "cycling_ftp",
          sport: "cycling",
          value: 250,
          unit: "w",
          method: "friel_tt_rolling_max_42d",
        },
      },
    ],
  } as ActivityIntensityResponse;

  render(
    <ActivityChart
      streams={powerStreams}
      activeSeries={["power_w"]}
      intensity={cyclingIntensity}
    />,
  );

  expect(screen.getByText(/friel_tt_rolling_max_42d/)).toBeInTheDocument();
});

test("uses rpm for cycling cadence instead of running steps per minute", () => {
  const cadenceStreams = {
    ...streams,
    available_series: ["cadence_spm"],
    series: {
      cadence_spm: streams.series.hr.map((point) => ({
        ...point,
        hr_zone: null,
        cadence_band: null,
      })),
    },
  } as StreamsResponse;
  const cyclingIntensity = {
    ...intensity,
    sport: "cycling",
    metrics: [
      {
        ...intensity.metrics[0],
        key: "cadence",
        unit: "rpm",
        basis: null,
        zones: [],
      },
    ],
  } as ActivityIntensityResponse;

  render(
    <ActivityChart
      streams={cadenceStreams}
      activeSeries={["cadence_spm"]}
      intensity={cyclingIntensity}
    />,
  );

  expect(screen.getByText("Y 軸：rpm")).toBeInTheDocument();
  expect(screen.getAllByText("120 rpm").length).toBeGreaterThan(0);
});

test("renders backend zones, state cues, semantic tables, and explicit segment breaks", () => {
  const { container } = render(
    <ActivityChart
      streams={streams}
      activeSeries={["hr", "pace_s_per_km"]}
      intensity={intensity}
    />,
  );

  expect(container.querySelectorAll(".chart-zone-band").length).toBeGreaterThan(0);
  expect(container.querySelectorAll(".chart-state-strip").length).toBeGreaterThan(0);
  const paths = [...container.querySelectorAll<SVGPathElement>(".chart-line")];
  expect(paths.every((path) => (path.getAttribute("d")?.match(/M/g)?.length ?? 0) === 2)).toBe(true);
  expect(container.querySelectorAll(".chart-point")).toHaveLength(0);
  expect(screen.getAllByText("區間").length).toBeGreaterThan(0);
  expect(screen.getAllByText("狀態").length).toBeGreaterThan(0);
  expect(screen.getAllByText("跑步").length).toBeGreaterThan(0);
});

test("supports brush selection and computes segment stats with clear action", async () => {
  const user = userEvent.setup();
  const { container } = render(
    <ActivityChart
      streams={streams}
      activeSeries={["hr", "pace_s_per_km"]}
      intensity={intensity}
      brushRange={{ startElapsedS: 0, endElapsedS: 15 }}
    />,
  );

  expect(screen.getByRole("region", { name: "選定區段分析" })).toBeInTheDocument();
  expect(screen.getByText(/0 秒 – 15 秒/)).toBeInTheDocument();
  expect(container.querySelectorAll(".chart-brush")).toHaveLength(2);
  expect(screen.getByText("區段平均心率")).toBeInTheDocument();

  const clearButton = screen.getByRole("button", { name: "清除區段選取" });
  await user.click(clearButton);
});

test("computeSegmentStats calculates aggregated metrics accurately", () => {
  const stats = computeSegmentStats(streams, 0, 15);
  expect(stats.durationS).toBe(15);
  expect(stats.avgHr).toBe(130); // (120 + 140) / 2
  expect(stats.maxHr).toBe(140);
  expect(stats.avgPace).toBe(300); // (310 + 290) / 2
});
