import { expect, test } from "vitest";

import { calculatePeriodRange } from "./PeriodNavigator";

test("calculates timezone-stable week/month/year/custom boundaries", () => {
  expect(calculatePeriodRange("week", "2026-01-01")).toMatchObject({ from: "2025-12-29", to: "2026-01-04" });
  expect(calculatePeriodRange("month", "2026-02-15")).toMatchObject({ from: "2026-02-01", to: "2026-02-28" });
  expect(calculatePeriodRange("year", "2026-07-12")).toMatchObject({ from: "2026-01-01", to: "2026-12-31" });
  expect(calculatePeriodRange("custom", "2026-07-12", "2026-07-20", "2026-07-10")).toMatchObject({ from: "2026-07-10", to: "2026-07-20" });
});
