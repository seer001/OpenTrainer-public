import { render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary";

function BrokenChild(): never {
  throw new Error("test render failure");
}

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

test("renders recovery UI after a child throws", () => {
  render(
    <ErrorBoundary>
      <BrokenChild />
    </ErrorBoundary>,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("頁面暫時無法顯示");
  expect(screen.getByRole("button", { name: "重新整理" })).toBeInTheDocument();
});
