import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { AppShell } from "./AppShell";
import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";

function renderShell(
  displayValue: Record<string, unknown> = {
    schema_version: 1,
    theme: "dark",
    density: "comfortable",
    units: "metric",
  },
  onDisplayWrite?: (value: unknown) => void,
) {
  window.history.pushState({}, "", "/");
  server.use(
    http.get("/api/v1/preferences/display", () => HttpResponse.json({
      key: "display",
      value: displayValue,
      reasons: [],
    })),
    http.put("/api/v1/preferences/display", async ({ request }) => {
      const value = await request.json();
      onDisplayWrite?.(value);
      return HttpResponse.json({ key: "display", value, reasons: [] });
    }),
  );
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/" element={<h1>Dashboard page</h1>} />
              <Route path="/activities" element={<h1>Activities page</h1>} />
              <Route path="/activities/:activityId" element={<h1>Activity detail page</h1>} />
            </Route>
          </Routes>
        </BrowserRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

test("server display preference replaces the first-render cache and owns updates", async () => {
  window.localStorage.setItem("opentrainer.theme", "dark");
  let saved: unknown;
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
  );
  renderShell(
    { schema_version: 1, theme: "light", density: "compact", units: "metric" },
    (value) => { saved = value; },
  );

  await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
  expect(document.documentElement.dataset.density).toBe("compact");
  await userEvent.setup().click(screen.getByRole("button", { name: "切換明暗主題" }));
  await waitFor(() => expect(saved).toMatchObject({ theme: "dark", density: "compact" }));
});

test("renders typed navigation, sync freshness, and favorite persistence", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: { status: "success", ended_at: "2026-07-12T10:00:00Z" }, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
    http.put("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: ["activities"] }, reasons: [] })),
  );
  renderShell();
  expect(screen.getAllByRole("link", { name: /活動/ }).length).toBeGreaterThan(0);
  expect(await screen.findByText("資料已同步")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "加入最愛：活動" }));
  expect(await screen.findByRole("button", { name: "移除最愛：活動" })).toBeInTheDocument();
});

test("AppShell owns the only main landmark", () => {
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
  );
  renderShell();
  expect(screen.getAllByRole("main")).toHaveLength(1);
  expect(screen.queryByRole("complementary", { name: "舊版觀察入口" })).not.toBeInTheDocument();
});

test("mobile drawer traps focus, inerts the background, closes on Escape, and restores its trigger", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
  );
  renderShell();

  const trigger = screen.getByRole("button", { name: "開啟導覽" });
  await user.click(trigger);
  const drawer = screen.getByRole("dialog", { name: "行動版導覽" });
  const close = within(drawer).getByRole("button", { name: "關閉導覽" });
  expect(close).toHaveFocus();
  expect(screen.getByRole("main")).toHaveAttribute("inert");

  await user.keyboard("{Shift>}{Tab}{/Shift}");
  expect(within(drawer).getByRole("button", { name: "加入最愛：設定" })).toHaveFocus();

  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "行動版導覽" })).not.toBeInTheDocument());
  expect(trigger).toHaveFocus();
  expect(screen.getByRole("main")).not.toHaveAttribute("inert");
});

test("mobile drawer closes when its navigation changes the route", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
  );
  renderShell();

  await user.click(screen.getByRole("button", { name: "開啟導覽" }));
  const drawer = screen.getByRole("dialog", { name: "行動版導覽" });
  await user.click(within(drawer).getByRole("link", { name: "活動" }));

  expect(await screen.findByRole("heading", { name: "Activities page" })).toBeInTheDocument();
  expect(screen.queryByRole("dialog", { name: "行動版導覽" })).not.toBeInTheDocument();
});

test.each([
  [
    "failure",
    { last: { status: "failure", ended_at: "2026-07-13T10:00:00Z", error: "Garmin timeout" }, partial_errors: [], job_active: false },
    "同步失敗",
    "Garmin timeout",
    "ui-status-danger",
  ],
  [
    "partial",
    { last: { status: "partial", ended_at: "2026-07-13T10:00:00Z", error: "HRV unavailable" }, partial_errors: [{ endpoint: "hrv" }], job_active: false },
    "同步部分完成",
    "HRV unavailable",
    "ui-status-caution",
  ],
  [
    "stale coverage",
    { last: { status: "success", ended_at: "2026-07-10T10:00:00Z", error: null }, coverage: { snapshot: { latest_date: "2026-07-10", age_days: 3 } }, partial_errors: [], job_active: false },
    "資料可能過期",
    "分析快照：3 天前",
    "ui-status-caution",
  ],
])("maps %s sync state without presenting it as success", async (_name, payload, label, detail, className) => {
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json(payload)),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
  );

  renderShell();

  const status = (await screen.findByText(label)).closest(".ui-status");
  expect(status).toHaveClass(className);
  expect(screen.getByText(detail)).toBeInTheDocument();
});

test("debounces global search and renders page/activity results", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
    http.get(/\/api\/v1\/activities/, () => HttpResponse.json({ items: [{ id: 42, title: "Morning Run", sport: "running", date: "2026-07-12" }], page: 1, page_size: 8, total: 1 })),
  );
  renderShell();
  await user.type(screen.getByRole("combobox"), "run");
  expect(await screen.findByRole("option", { name: /Morning Run/ })).toBeInTheDocument();
});

test("global search exposes an active option and supports arrow/Enter selection", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
    http.get(/\/api\/v1\/activities/, () => HttpResponse.json({ items: [{ id: 42, title: "Morning Run", sport: "running", date: "2026-07-12" }], page: 1, page_size: 8, total: 1 })),
  );
  renderShell();

  const search = screen.getByRole("combobox");
  await user.type(search, "run");
  const option = await screen.findByRole("option", { name: /Morning Run/ });
  expect(search).toHaveAttribute("aria-expanded", "true");
  expect(option).toHaveAttribute("aria-selected", "false");

  await user.keyboard("{ArrowDown}");
  expect(search).toHaveAttribute("aria-activedescendant", option.id);
  expect(option).toHaveAttribute("aria-selected", "true");

  await user.keyboard("{Enter}");
  expect(await screen.findByRole("heading", { name: "Activity detail page" })).toBeInTheDocument();
  expect(search).toHaveValue("");
  expect(screen.queryByRole("listbox", { name: "搜尋結果" })).not.toBeInTheDocument();
});

test("global search keeps a single tab stop and closes when Tab leaves the combobox", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
    http.get(/\/api\/v1\/activities/, () => HttpResponse.json({ items: [{ id: 42, title: "Morning Run", sport: "running", date: "2026-07-12" }], page: 1, page_size: 8, total: 1 })),
  );
  renderShell();

  const search = screen.getByRole("combobox");
  await user.type(search, "run");
  const option = await screen.findByRole("option", { name: /Morning Run/ });
  expect(option).toHaveAttribute("tabindex", "-1");

  await user.tab();
  expect(screen.getByRole("button", { name: "切換明暗主題" })).toHaveFocus();
  expect(screen.queryByRole("listbox", { name: "搜尋結果" })).not.toBeInTheDocument();
});

test("search suggestions close when focus leaves the search", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/sync/status", () => HttpResponse.json({ last: null, job_active: false })),
    http.get("/api/v1/preferences/navigation", () => HttpResponse.json({ key: "navigation", value: { favorites: [] }, reasons: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ items: [{ id: 42, title: "Morning Run", sport: "running", date: "2026-07-12" }], page: 1, page_size: 8, total: 1 })),
  );
  renderShell();
  const search = screen.getByRole("combobox");
  await user.type(search, "run");
  expect(await screen.findByRole("option", { name: /Morning Run/ })).toBeInTheDocument();
  await user.click(screen.getByRole("heading", { name: "Dashboard page" }));
  expect(screen.queryByRole("option", { name: /Morning Run/ })).not.toBeInTheDocument();
  await user.click(search);
  expect(screen.getByRole("option", { name: /Morning Run/ })).toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("option", { name: /Morning Run/ })).not.toBeInTheDocument();
});
