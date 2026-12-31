import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { ActivityMapBoundary } from "./ActivityMapBoundary";

function BrokenMap(): never {
  throw new Error("lazy map chunk rejected");
}

test("contains a map chunk failure and offers an explicit reload", async () => {
  const user = userEvent.setup();
  const onReload = vi.fn();
  const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);

  render(
    <ActivityMapBoundary onReload={onReload}>
      <BrokenMap />
    </ActivityMapBoundary>,
  );

  expect(screen.getByRole("alert")).toHaveTextContent("本機 SVG 路線仍可使用");
  await user.click(screen.getByRole("button", { name: "重新載入此頁" }));
  expect(onReload).toHaveBeenCalledOnce();
  consoleError.mockRestore();
});
