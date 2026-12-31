import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { expect, test, vi } from "vitest";

import {
  clientXToElapsed,
  formatDateTick,
  formatElapsed,
  formatNumber,
  formatPace,
  handleChartNavigationKeyDown,
  indexedTicks,
  makeTicks,
  nearestElapsedIndex,
  paddedDomain,
  scaleLinear,
} from "./chartUtils";

test("builds stable chart domains, scales, ticks, and reader-facing values", () => {
  expect(paddedDomain([])).toEqual([0, 1]);
  expect(paddedDomain([5], 2)).toEqual([3, 7]);
  expect(paddedDomain([5], 2, true)).toEqual([0, 7]);
  expect(paddedDomain([-5], 2, true)).toEqual([-7, 0]);
  expect(paddedDomain([0, 100], 1)).toEqual([-8, 108]);

  expect(scaleLinear(5, [0, 10], [0, 100])).toBe(50);
  expect(Number.isFinite(scaleLinear(1, [1, 1], [0, 100]))).toBe(true);
  expect(makeTicks([2, 8], 1)).toEqual([2]);
  expect(makeTicks([2, 2], 5)).toEqual([2]);
  expect(makeTicks([0, 4], 3)).toEqual([0, 2, 4]);

  expect(indexedTicks([])).toEqual([]);
  expect(indexedTicks(["a", "b"])).toEqual([
    { position: 0, label: "a" },
    { position: 1, label: "b" },
  ]);
  expect(indexedTicks(["a", "b", "c", "d", "e", "f"])).toEqual([
    { position: 0, label: "a" },
    { position: 3, label: "d" },
    { position: 5, label: "f" },
  ]);

  expect(formatNumber(1.234)).toBe("1.23");
  expect(formatNumber(12.34)).toBe("12.3");
  expect(formatNumber(123.45)).toBe("123");
  expect(formatNumber(1.234, 1)).toBe("1.2");
  expect(formatPace(300)).toBe("5:00");
  expect(formatElapsed(-5)).toBe("0 秒");
  expect(formatElapsed(59)).toBe("59 秒");
  expect(formatElapsed(60)).toBe("1 分鐘");
  expect(formatElapsed(61)).toBe("1 分 1 秒");
  expect(formatElapsed(3600)).toBe("1 小時");
  expect(formatElapsed(3660)).toBe("1 小時 1 分鐘");
  expect(formatDateTick("2026-07-25")).toBe("07-25");
  expect(formatDateTick("W28")).toBe("W28");

  const points = [{ elapsed_s: 0 }, { elapsed_s: 12 }, { elapsed_s: 30 }];
  expect(nearestElapsedIndex([], 10)).toBeNull();
  expect(nearestElapsedIndex(points, -1)).toBe(0);
  expect(nearestElapsedIndex(points, 6)).toBe(0);
  expect(nearestElapsedIndex(points, 7)).toBe(1);
  expect(nearestElapsedIndex(points, 21)).toBe(1);
  expect(nearestElapsedIndex(points, 99)).toBe(2);
  expect(clientXToElapsed(78, { left: 0, width: 640 }, 60)).toBe(0);
  expect(clientXToElapsed(350, { left: 0, width: 640 }, 60)).toBe(30);
  expect(clientXToElapsed(999, { left: 0, width: 640 }, 60)).toBe(60);
  expect(clientXToElapsed(350, { left: 0, width: 0 }, 60)).toBe(0);
});

test("moves a single chart cursor with arrows, boundaries, home/end, and activation keys", () => {
  const selected: number[] = [];
  const event = (key: string) => ({
    key,
    preventDefault: vi.fn(),
  }) as unknown as ReactKeyboardEvent<SVGElement>;

  const noItems = event("ArrowRight");
  handleChartNavigationKeyDown(noItems, null, 0, (index) => selected.push(index));
  expect(noItems.preventDefault).not.toHaveBeenCalled();

  const cases: Array<[string, number | null, number]> = [
    ["ArrowRight", null, 0],
    ["ArrowDown", 1, 2],
    ["ArrowRight", 2, 2],
    ["ArrowLeft", null, 2],
    ["ArrowUp", 1, 0],
    ["ArrowLeft", 0, 0],
    ["Home", 2, 0],
    ["End", 0, 2],
    ["PageDown", 0, 1],
    ["PageUp", 2, 1],
    ["Enter", null, 0],
    [" ", null, 0],
  ];
  for (const [key, current, expected] of cases) {
    const keyboardEvent = event(key);
    handleChartNavigationKeyDown(keyboardEvent, current, 3, (index) => selected.push(index));
    expect(selected.at(-1)).toBe(expected);
    expect(keyboardEvent.preventDefault).toHaveBeenCalledOnce();
  }

  const ignoredActivation = event("Enter");
  handleChartNavigationKeyDown(ignoredActivation, 1, 3, (index) => selected.push(index));
  expect(ignoredActivation.preventDefault).not.toHaveBeenCalled();
  const ignoredKey = event("Escape");
  handleChartNavigationKeyDown(ignoredKey, null, 3, (index) => selected.push(index));
  expect(ignoredKey.preventDefault).not.toHaveBeenCalled();
  const clear = vi.fn();
  const escape = event("Escape");
  handleChartNavigationKeyDown(escape, 1, 3, (index) => selected.push(index), clear);
  expect(escape.preventDefault).toHaveBeenCalledOnce();
  expect(clear).toHaveBeenCalledOnce();
});
