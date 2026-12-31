import { describe, expect, it } from "vitest";

import {
  formatDateTime,
  formatDistance,
  formatDuration,
  formatPace,
  formatRelativeTime,
  formatTimeOfDay,
} from "./format";

describe("format", () => {
  it("formats distance with two decimals everywhere", () => {
    expect(formatDistance(12345)).toBe("12.35 km");
    expect(formatDistance(null)).toBe("—");
  });

  describe("formatDuration", () => {
    it("keeps the seconds, because a personal best is decided by them", () => {
      // 5 km in 25:20.228 — the old formatter reported this as "0:25".
      expect(formatDuration(1520.228)).toBe("25:20");
      expect(formatDuration(6630.4)).toBe("1:50:30");
    });

    it("omits the hour field until there is an hour to show", () => {
      expect(formatDuration(2652)).toBe("44:12");
      expect(formatDuration(3600)).toBe("1:00:00");
      expect(formatDuration(3900)).toBe("1:05:00");
    });

    it("carries rounding into the next unit instead of printing 0:60", () => {
      expect(formatDuration(59.6)).toBe("1:00");
      expect(formatDuration(3599.7)).toBe("1:00:00");
    });

    it("reports absent and impossible durations as absent", () => {
      expect(formatDuration(0)).toBe("0:00");
      expect(formatDuration(undefined)).toBe("—");
      expect(formatDuration(null)).toBe("—");
      expect(formatDuration(-1)).toBe("—");
      expect(formatDuration(Number.NaN)).toBe("—");
    });
  });

  it("formats pace with optional suffix", () => {
    expect(formatPace(305)).toBe("5:05");
    expect(formatPace(305, { suffix: true })).toBe("5:05 /km");
    expect(formatPace(null)).toBe("—");
  });

  describe("formatDateTime", () => {
    // Built through the local-time constructor so the expectation holds
    // whatever timezone the test runner is in.
    const instant = new Date(2026, 7, 26, 21, 51, 7).toISOString();

    it("renders an instant in the reader's own timezone", () => {
      expect(formatDateTime(instant)).toBe("2026-08-26 21:51");
      expect(formatDateTime(instant, { seconds: true })).toBe("2026-08-26 21:51:07");
    });

    it("gives back just the clock when the date is already on the row", () => {
      expect(formatTimeOfDay(instant)).toBe("21:51");
    });

    it("reports unusable input as absent rather than as Invalid Date", () => {
      expect(formatDateTime(null)).toBe("—");
      expect(formatDateTime("")).toBe("—");
      expect(formatDateTime("not a timestamp")).toBe("—");
      expect(formatTimeOfDay(undefined)).toBe("—");
    });
  });

  describe("formatRelativeTime", () => {
    const now = new Date(2026, 7, 26, 12, 0, 0);
    const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();

    it("describes recent instants by how long ago they were", () => {
      expect(formatRelativeTime(ago(30_000), now)).toBe("剛剛");
      expect(formatRelativeTime(ago(5 * 60_000), now)).toBe("5 分鐘前");
      expect(formatRelativeTime(ago(3 * 3_600_000), now)).toBe("3 小時前");
      expect(formatRelativeTime(ago(2 * 86_400_000), now)).toBe("2 天前");
    });

    it("hands back to the absolute date once the age stops being legible", () => {
      // "9 天前" is no easier to place than the date itself.
      expect(formatRelativeTime(ago(9 * 86_400_000), now)).toBe("2026-08-17 12:00");
    });

    it("does not report a future instant as a negative age", () => {
      const soon = new Date(now.getTime() + 3_600_000).toISOString();
      expect(formatRelativeTime(soon, now)).toBe("2026-08-26 13:00");
    });

    it("reports unusable input as absent", () => {
      expect(formatRelativeTime(null, now)).toBe("—");
    });
  });
});
