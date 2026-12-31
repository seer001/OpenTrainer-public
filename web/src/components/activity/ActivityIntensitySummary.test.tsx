import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { ActivityIntensityResponse } from "../../api/client";
import { ActivityIntensitySummary } from "./ActivityIntensitySummary";

const partialIntensity = {
  activity_id: 1,
  sport: "running",
  algorithm_version: "activity-intensity:v2-coverage-gated-ratios",
  timeline: {
    source_point_count: 100,
    returned_point_count: 100,
    downsampled: false,
    elapsed_span_s: 99,
    eligible_duration_s: 99,
    summary_duration_s: 100,
    coverage: 0.99,
    gap_s: 0,
    invalid_interval_count: 0,
    max_gap_s: 3,
  },
  metrics: [],
  run_walk: {
    state: "available",
    classifier_version: "run-walk:v2-cadence-provenance",
    running_s: 0,
    walking_s: 5,
    stopped_s: 0,
    unknown_s: 94,
    gap_s: 0,
    denominator_s: 5,
    running_ratio: null,
    walking_ratio: null,
    transition_count: 0,
    classified_coverage: 0.05,
    quality: "partial",
    reason: "cadence_semantics_unverified",
  },
  points: [],
  warnings: ["cadence_semantics_unverified"],
  provenance: {
    source_owner: "canonical activity_records and dated source evidence",
    formula_owner: "opentrainer.analysis.intensity",
    as_of: "2026-01-01",
  },
} as ActivityIntensityResponse;

test("does not present low-coverage walking time as an exact percentage", () => {
  render(<ActivityIntensitySummary intensity={partialIntensity} />);

  expect(screen.getAllByText("—")).toHaveLength(2);
  expect(screen.queryByText("100%")).not.toBeInTheDocument();
  expect(screen.getByText("分類依據不足，不顯示比例")).toBeInTheDocument();
  expect(screen.getByText(/未知 1:34/)).toBeInTheDocument();
});
