import { expect, test } from "vitest";

import { resolvePreset } from "./dateRange";

test("month presets clamp day overflow instead of spilling into the next month", () => {
  // 3 months before 31 May is 28 Feb in a non-leap year, not 3 March.
  expect(resolvePreset({ id: "3m", label: "", months: 3 }, "2026-05-31")).toEqual({
    from: "2026-02-28",
    to: "2026-05-31",
  });
});

test("month presets keep the day of month when it exists in the target month", () => {
  expect(resolvePreset({ id: "6m", label: "", months: 6 }, "2026-08-25")).toEqual({
    from: "2026-02-25",
    to: "2026-08-25",
  });
});

test("year-to-date starts on 1 January of the anchor's year", () => {
  expect(resolvePreset({ id: "ytd", label: "", yearToDate: true }, "2026-08-25")).toEqual({
    from: "2026-01-01",
    to: "2026-08-25",
  });
});

test("a twelve-month preset crosses the year boundary", () => {
  expect(resolvePreset({ id: "12m", label: "", months: 12 }, "2026-08-25")).toEqual({
    from: "2025-08-25",
    to: "2026-08-25",
  });
});
