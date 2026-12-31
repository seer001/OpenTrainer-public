import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";

import type { ActivityListItem } from "../../api/client";
import { ActivityMetricSections } from "./ActivityMetricSections";

function activity(overrides: Partial<ActivityListItem> = {}): ActivityListItem {
  return {
    id: 1,
    source: "garmin",
    date: "2024-03-15",
    start_time: "2024-03-15T09:00:00+00:00",
    sport: "running",
    excluded: false,
    tags: [],
    equipment: [],
    ...overrides,
  } as ActivityListItem;
}

function renderFor(item: ActivityListItem) {
  return render(
    <MemoryRouter>
      <ActivityMetricSections activity={item} />
    </MemoryRouter>,
  );
}

test("running dynamics appear for the activity itself, not only as a trend", () => {
  // These were parsed and stored, then shown only as a ten-activity rolling
  // mean on the performance page — so the run in front of you could not tell
  // you its own cadence.
  renderFor(
    activity({
      metrics: {
        avg_cadence_spm: 176.4,
        avg_stride_length_m: 1.052,
        avg_ground_contact_time_ms: 241.3,
        avg_vertical_ratio_pct: 7.25,
        total_steps: 5200,
      },
    }),
  );

  expect(screen.getByRole("heading", { name: "跑步動態" })).toBeInTheDocument();
  expect(screen.getByText("176 spm")).toBeInTheDocument();
  expect(screen.getByText("1.05 m")).toBeInTheDocument();
  expect(screen.getByText("241 ms")).toBeInTheDocument();
  expect(screen.getByText("5200 步")).toBeInTheDocument();
});

test("Garmin's training-effect verdict is translated, not shown as an enum", () => {
  renderFor(
    activity({
      metrics: {
        training_effect_aerobic: 3.3,
        aerobic_te_label: "IMPROVING_AEROBIC_FITNESS_2",
        training_load_focus: "TEMPO",
      },
    }),
  );

  expect(screen.getByText("3.3")).toBeInTheDocument();
  expect(screen.getByText("提升有氧能力")).toBeInTheDocument();
  expect(screen.getByText("節奏")).toBeInTheDocument();
});

test("an unrecognised verdict falls back to its own stem rather than to nothing", () => {
  // Garmin renumbers these; a new key should degrade to something readable.
  renderFor(
    activity({
      metrics: { training_effect_aerobic: 2.0, aerobic_te_label: "SOME_NEW_VERDICT_99" },
    }),
  );

  expect(screen.getByText("some new verdict")).toBeInTheDocument();
});

test("what Garmin recorded is kept distinct from what the athlete typed here", () => {
  renderFor(activity({ rpe: 7, metrics: { garmin_rpe: 4, garmin_feel: 3 } }));

  expect(screen.getByText("4 / 10")).toBeInTheDocument();
  expect(screen.getByText("你在這裡填的是 7 / 10")).toBeInTheDocument();
  // Feel was never entered here, so it says where it came from instead.
  expect(screen.getByText("3 / 5")).toBeInTheDocument();
  expect(screen.getByText("在 Garmin Connect 填寫")).toBeInTheDocument();
});

test("a section with nothing in it is left out rather than filled with dashes", () => {
  // A swim has no cadence and an indoor ride has no temperature. Rendering "—"
  // for each would fill the page with the absence of things this activity was
  // never going to have.
  renderFor(activity({ avg_hr: 150, metrics: { min_hr: 92 } }));

  expect(screen.getByRole("heading", { name: "心率與訓練效果" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "跑步動態" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "體力與環境" })).not.toBeInTheDocument();
});

test("an activity with no device metrics at all renders nothing", () => {
  const { container } = renderFor(activity());
  expect(container).toBeEmptyDOMElement();
});

test("elapsed time is named only when it differs from moving time", () => {
  const { unmount } = renderFor(
    activity({ duration_s: 1900, metrics: { moving_duration_s: 1800 } }),
  );
  expect(screen.getByText("30:00")).toBeInTheDocument();
  expect(screen.getByText("經過時間 31:40")).toBeInTheDocument();
  unmount();

  // Identical spans would make the second line pure noise.
  renderFor(activity({ duration_s: 1800, metrics: { moving_duration_s: 1800 } }));
  expect(screen.queryByText(/經過時間/)).not.toBeInTheDocument();
});

test("performance condition reads as the range the device reports", () => {
  // "-3/±0" is the minimum and the maximum of the in-activity series.
  // A max of exactly zero is "±0".
  renderFor(
    activity({ metrics: { performance_condition: -2, performance_condition_min: -3, performance_condition_max: 0 } }),
  );
  expect(screen.getByText("-3 / ±0")).toBeInTheDocument();
});

test("a positive ceiling keeps its sign so the direction is unambiguous", () => {
  renderFor(
    activity({ metrics: { performance_condition: 1, performance_condition_min: -1, performance_condition_max: 4 } }),
  );
  expect(screen.getByText("-1 / +4")).toBeInTheDocument();
});

test("without the range it falls back to the single reading", () => {
  renderFor(activity({ metrics: { performance_condition: -2 } }));
  expect(screen.getByText("-2")).toBeInTheDocument();
});

test("a perfectly even ground contact reads as balanced, not one-sided", () => {
  // A difference of exactly zero is falsy, and used to fall through to the
  // worst verdict.
  renderFor(activity({ metrics: { avg_gct_balance_pct: 50 } }));
  expect(screen.getByText("極佳對稱")).toBeInTheDocument();
  expect(screen.queryByText("單側偏向")).not.toBeInTheDocument();
});

test("the cadence pointer sits inside the band its value belongs to", () => {
  const { container } = renderFor(activity({ metrics: { avg_cadence_spm: 175 } }));
  const pointer = container.querySelector<HTMLElement>(".cadence-meter-pointer");
  // 174–184 is the fourth of five equal bands.
  const left = Number.parseFloat(pointer?.style.left ?? "");
  expect(left).toBeGreaterThanOrEqual(60);
  expect(left).toBeLessThan(80);
});
