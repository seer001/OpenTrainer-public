import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { DateRangePicker } from "./DateRangePicker";

test("editing a bound reports the new range to the caller", async () => {
  const onChange = vi.fn();
  const user = userEvent.setup();
  render(
    <DateRangePicker value={{ from: "2026-01-01", to: "2026-08-25" }} onChange={onChange} max="2026-08-25" />,
  );

  await user.click(screen.getByRole("button", { name: "近 3 個月" }));

  expect(onChange).toHaveBeenCalledWith({ from: "2026-05-25", to: "2026-08-25" });
});

test("an inverted range is announced rather than silently submitted", () => {
  render(
    <DateRangePicker value={{ from: "2026-08-25", to: "2026-01-01" }} onChange={vi.fn()} max="2026-08-25" />,
  );

  expect(screen.getByRole("alert")).toHaveTextContent("起始日期不可晚於結束日期");
});

test("no date beyond the anchor can be selected", () => {
  render(
    <DateRangePicker value={{ from: "2026-01-01", to: "2026-08-25" }} onChange={vi.fn()} max="2026-08-25" />,
  );

  expect(screen.getByLabelText("起始日期")).toHaveAttribute("max", "2026-08-25");
  expect(screen.getByLabelText("結束日期")).toHaveAttribute("max", "2026-08-25");
});
