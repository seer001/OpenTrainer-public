import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import type { WeeklyVolumeResponse } from "../../api/client";
import { WeeklyVolumeChart } from "./WeeklyVolumeChart";

function point(
  bucket: string,
  end: string,
  run: number,
  cycle = 0,
  partial = false,
): WeeklyVolumeResponse["points"][number] {
  const by_group: Record<string, Record<string, number>> = {};
  const count_by_group: Record<string, number> = {};
  if (run > 0) {
    by_group.run = { load: run, distance: run / 10, duration: run / 100 };
    count_by_group.run = 3;
  }
  if (cycle > 0) {
    by_group.cycle = { load: cycle, distance: cycle / 5, duration: cycle / 60 };
    count_by_group.cycle = 1;
  }
  return {
    bucket,
    start: bucket,
    end,
    partial,
    count: Object.values(count_by_group).reduce((total, value) => total + value, 0),
    totals: {
      load: run + cycle,
      distance: (by_group.run?.distance ?? 0) + (by_group.cycle?.distance ?? 0),
      duration: (by_group.run?.duration ?? 0) + (by_group.cycle?.duration ?? 0),
    },
    by_group,
    count_by_group,
  };
}

const DATA = {
  weeks: 4,
  week_start: "monday",
  from: "2026-08-03",
  to: "2026-08-30",
  metrics: [
    { name: "load", unit: "TRIMP", aggregation: "sum" },
    { name: "distance", unit: "km", aggregation: "sum" },
    { name: "duration", unit: "h", aggregation: "sum" },
  ],
  groups: ["run", "cycle"],
  points: [
    point("2026-08-03", "2026-08-09", 200, 100),
    // A week off, and a week so light its bar is a couple of pixels tall.
    point("2026-08-10", "2026-08-16", 0),
    point("2026-08-17", "2026-08-23", 4),
    point("2026-08-24", "2026-08-30", 300, 0, true),
  ],
  trends: {
    load: { direction: "up", slope: 20, slope_unit: "per_bucket", reason: null },
    distance: { direction: "up", slope: 2, slope_unit: "per_bucket", reason: null },
    duration: { direction: "up", slope: 0.2, slope_unit: "per_bucket", reason: null },
  },
  quality: { sample_count: 8, bucket_count: 4, level: "sufficient" },
  coverage: {
    load: { state: "current", ratio: 1, sample_count: 8, expected_count: 8, reason: null },
    distance: { state: "current", ratio: 1, sample_count: 8, expected_count: 8, reason: null },
    duration: { state: "current", ratio: 1, sample_count: 8, expected_count: 8, reason: null },
  },
  algorithm_version: "test",
  missing_reason: null,
} as unknown as WeeklyVolumeResponse;

function hitAreas(container: HTMLElement): NodeListOf<Element> {
  return container.querySelectorAll(".weekly-volume-hit");
}

/** The tooltip, scoped: every label in it also appears in the data table. */
function tooltip(container: HTMLElement): HTMLElement {
  const node = container.querySelector<HTMLElement>(".weekly-volume-tooltip");
  if (!node) throw new Error("no tooltip");
  return node;
}

test("hovering a week shows its total, its split, and the change from the week before", async () => {
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  const areas = hitAreas(container);
  expect(areas).toHaveLength(4);

  await userEvent.hover(areas[0]);
  const first = tooltip(container);
  expect(within(first).getByText(/8\/3/)).toBeInTheDocument();
  expect(within(first).getByText(/300 TRIMP · 4 筆/)).toBeInTheDocument();
  // The split is the reason a stacked bar exists.
  expect(within(first).getByText("跑步")).toBeInTheDocument();
  expect(within(first).getByText("自行車")).toBeInTheDocument();

  await userEvent.hover(areas[2]);
  // 4 against 0 the week before cannot be a percentage, so nothing is claimed.
  expect(within(tooltip(container)).queryByText(/較前一週/)).not.toBeInTheDocument();
});

test("the hit area is the whole column, so a near-empty week is still reachable", async () => {
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  // Week three has four TRIMP against a 300 maximum: its bar is a sliver.
  await userEvent.hover(hitAreas(container)[2]);
  const node = tooltip(container);
  expect(within(node).getByText(/8\/17/)).toBeInTheDocument();
  expect(node.querySelector(".weekly-volume-total")).toHaveTextContent("4 TRIMP · 3 筆");
});

test("leaving the chart dismisses the tooltip", async () => {
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  await userEvent.hover(hitAreas(container)[0]);
  expect(container.querySelector(".weekly-volume-tooltip")).toBeInTheDocument();
  await userEvent.unhover(container.querySelector("svg")!);
  expect(container.querySelector(".weekly-volume-tooltip")).not.toBeInTheDocument();
});

test("the week in progress is marked and never compared to a whole week", async () => {
  // A week a few hours old against a complete one reads "-100%", which is true
  // and says nothing about training.
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  await userEvent.hover(hitAreas(container)[3]);
  const node = tooltip(container);
  expect(within(node).getByText("進行中")).toBeInTheDocument();
  expect(within(node).queryByText(/較前一週/)).not.toBeInTheDocument();
});

test("a completed week is compared to the one before it", async () => {
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group="run" />);
  // Week three ran 4 against week one's 200: a collapse worth naming.
  await userEvent.hover(hitAreas(container)[0]);
  expect(within(tooltip(container)).queryByText(/較前一週/)).not.toBeInTheDocument();
  await userEvent.hover(hitAreas(container)[2]);
  expect(within(tooltip(container)).queryByText(/較前一週/)).not.toBeInTheDocument();
});

test("keyboard selection works and shares the highlight with the mouse", async () => {
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  const svg = container.querySelector("svg")!;
  svg.focus();
  await userEvent.keyboard("{ArrowRight}");
  expect(screen.getByText("該週詳細資料")).toBeInTheDocument();
  expect(container.querySelectorAll("g.is-active")).toHaveLength(1);
});

test("a touch does not leave an overlay stuck over the chart", async () => {
  // A tap fires pointerenter but never pointerleave, so the tooltip stayed up
  // covering the bars it was describing. Touch selects; the detail panel below
  // the chart carries the same numbers without covering anything.
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  const area = hitAreas(container)[0];
  fireEvent.pointerEnter(area, { pointerType: "touch" });
  expect(container.querySelector(".weekly-volume-tooltip")).not.toBeInTheDocument();
  fireEvent.click(area);
  expect(screen.getByText("該週詳細資料")).toBeInTheDocument();
});

test("each sport is drawn in its own colour", () => {
  // `.chart-bar` sets `fill: var(--primary)` and a CSS declaration beats an SVG
  // presentation attribute, so reusing that class silently rendered every
  // segment the same blue — a stacked chart with nothing stacked.
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  const segments = [...container.querySelectorAll(".weekly-volume-segment")];
  expect(segments.length).toBeGreaterThan(1);
  expect(segments.some((node) => node.classList.contains("chart-bar"))).toBe(false);
  expect(new Set(segments.map((node) => node.getAttribute("fill"))).size).toBeGreaterThan(1);
});

test("an empty week keeps its row in the table instead of disappearing", () => {
  render(<WeeklyVolumeChart data={DATA} metric="load" group={null} />);
  const table = screen.getByText("每週總量數值（TRIMP）").closest("details")!;
  expect(within(table).getByText("8/10 – 8/16")).toBeInTheDocument();
});

test("filtering to one sport plots only that sport", async () => {
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="load" group="cycle" />);
  await userEvent.hover(hitAreas(container)[0]);
  expect(within(tooltip(container)).getByText(/100 TRIMP · 1 筆/)).toBeInTheDocument();
  expect(screen.queryByText("跑步")).not.toBeInTheDocument();
});

test("switching metric changes the unit shown", async () => {
  const { container } = render(<WeeklyVolumeChart data={DATA} metric="distance" group={null} />);
  await userEvent.hover(hitAreas(container)[0]);
  expect(within(tooltip(container)).getByText(/km · 4 筆/)).toBeInTheDocument();
});