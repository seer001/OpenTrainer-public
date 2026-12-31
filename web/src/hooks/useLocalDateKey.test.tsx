import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { useLocalDateKey } from "./useLocalDateKey";

function Probe() {
  return <span>{useLocalDateKey()}</span>;
}

afterEach(() => {
  vi.useRealTimers();
});

test("rolls query dates forward at local midnight without a page reload", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(2026, 6, 13, 23, 59, 59, 500));
  render(<Probe />);
  expect(screen.getByText("2026-07-13")).toBeInTheDocument();

  act(() => vi.advanceTimersByTime(1_000));

  expect(screen.getByText("2026-07-14")).toBeInTheDocument();
});
