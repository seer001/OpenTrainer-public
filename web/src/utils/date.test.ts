import { expect, test } from "vitest";

import { localDateDaysAgo, localDateKey, summaryRange } from "./date";

test("uses the host local calendar date in every timezone", () => {
  const value = new Date("2026-07-11T16:30:00Z");
  const expected = [
    value.getFullYear(),
    String(value.getMonth() + 1).padStart(2, "0"),
    String(value.getDate()).padStart(2, "0"),
  ].join("-");

  expect(localDateKey(value)).toBe(expected);
});

test("localDateDaysAgo walks back across a month boundary", () => {
  expect(localDateDaysAgo(5, new Date(2026, 2, 3))).toBe("2026-02-26");
});

test("day period is a single inclusive date", () => {
  expect(summaryRange("day", "2026-08-25")).toEqual({ from: "2026-08-25", to: "2026-08-25" });
});

test("week period starts on Monday of the anchor's ISO week", () => {
  // 2026-08-25 is a Tuesday.
  expect(summaryRange("week", "2026-08-25")).toEqual({ from: "2026-08-24", to: "2026-08-25" });
});

test("week period treats Sunday as the last day of its own week, not the first", () => {
  // 2026-08-23 is a Sunday; its ISO week began Monday 2026-08-17.
  expect(summaryRange("week", "2026-08-23")).toEqual({ from: "2026-08-17", to: "2026-08-23" });
});

test("week period on a Monday is a single day", () => {
  expect(summaryRange("week", "2026-08-24")).toEqual({ from: "2026-08-24", to: "2026-08-24" });
});

test("month period starts on the first of the anchor's month", () => {
  expect(summaryRange("month", "2026-08-25")).toEqual({ from: "2026-08-01", to: "2026-08-25" });
});

test("rolling30 spans 30 inclusive days and crosses a month boundary", () => {
  expect(summaryRange("rolling30", "2026-08-25")).toEqual({ from: "2026-07-27", to: "2026-08-25" });
});

test("the week range follows the athlete's first day of the week", () => {
  // 2026-08-25 is a Tuesday: the Monday convention opens the week on the 24th,
  // the Sunday convention on the 23rd.
  expect(summaryRange("week", "2026-08-25", "monday")).toEqual({ from: "2026-08-24", to: "2026-08-25" });
  expect(summaryRange("week", "2026-08-25", "sunday")).toEqual({ from: "2026-08-23", to: "2026-08-25" });
  // A Sunday belongs to the week it closes, or the one it opens.
  expect(summaryRange("week", "2026-08-30", "monday").from).toBe("2026-08-24");
  expect(summaryRange("week", "2026-08-30", "sunday").from).toBe("2026-08-30");
});
