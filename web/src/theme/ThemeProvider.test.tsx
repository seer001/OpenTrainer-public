import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { ThemeProvider } from "./ThemeProvider";
import { useTheme } from "./useTheme";

function ThemeProbe() {
  const { theme, toggleTheme } = useTheme();
  return <button onClick={toggleTheme}>{theme}</button>;
}

test("persists and toggles light/dark theme", async () => {
  window.localStorage.clear();
  const user = userEvent.setup();
  render(
    <ThemeProvider>
      <ThemeProbe />
    </ThemeProvider>,
  );
  const button = screen.getByRole("button");
  expect(button).toHaveTextContent("dark");
  expect(document.documentElement.dataset.theme).toBe("dark");
  await user.click(button);
  expect(button).toHaveTextContent("light");
  expect(document.documentElement.dataset.theme).toBe("light");
  expect(window.localStorage.getItem("opentrainer.theme")).toBe("light");
});
