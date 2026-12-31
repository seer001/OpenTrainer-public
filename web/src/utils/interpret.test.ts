import { describe, expect, it } from "vitest";

import {
  CADENCE_BANDS,
  cadenceMeterPercent,
  cadenceVerdict,
  contactBalanceVerdict,
} from "./interpret";

describe("contactBalanceVerdict", () => {
  it.each([
    [50, "極佳對稱", "positive"],
    [49, "極佳對稱", "positive"],
    [52, "正常範圍", "positive"],
    [47.5, "單側偏向", "caution"],
  ])("reads %s%% left as %s", (left, label, tone) => {
    expect(contactBalanceVerdict(left)).toEqual({ label, tone });
  });
});

describe("cadenceVerdict", () => {
  it("never pairs a steady verdict with a warning colour", () => {
    expect(cadenceVerdict(166)).toEqual({ label: "穩定有氧", tone: "positive" });
    expect(cadenceVerdict(182)).toEqual({ label: "高效率節奏", tone: "positive" });
    expect(cadenceVerdict(158)).toEqual({ label: "步頻偏低", tone: "caution" });
  });
});

describe("cadenceMeterPercent", () => {
  it("places every whole cadence inside its own colour band", () => {
    const width = 100 / CADENCE_BANDS.length;
    CADENCE_BANDS.forEach((band, index) => {
      for (let spm = band.from; spm < band.to; spm += 1) {
        const percent = cadenceMeterPercent(spm);
        expect(percent).toBeGreaterThanOrEqual(index * width - 1e-9);
        expect(percent).toBeLessThan((index + 1) * width);
      }
    });
  });

  it("clamps to the ends of the strip", () => {
    expect(cadenceMeterPercent(90)).toBe(0);
    expect(cadenceMeterPercent(230)).toBe(100);
  });
});
