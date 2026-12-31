import { render, screen } from "@testing-library/react";
import { MemoryRouter, Outlet } from "react-router-dom";
import { expect, test, vi } from "vitest";

vi.mock("./components/shell/AppShell", () => ({
  AppShell: () => <Outlet />,
}));
vi.mock("./components/dashboard/DashboardPage", () => ({
  DashboardPage: () => <h1>mock-dashboard</h1>,
}));
vi.mock("./components/data-browser/DataBrowser", () => ({
  DataBrowser: () => <h1>mock-activities</h1>,
}));
vi.mock("./components/activity/ActivityDetailPage", () => ({
  ActivityDetailPage: () => <h1>mock-activity-detail</h1>,
}));
vi.mock("./components/performance/PerformancePage", () => ({
  PerformancePage: ({ focusDomain }: { focusDomain?: string }) => (
    <h1>mock-performance-{focusDomain ?? "overview"}</h1>
  ),
}));
vi.mock("./components/recovery/RecoveryPage", () => ({
  RecoveryPage: () => <h1>mock-recovery</h1>,
}));
vi.mock("./components/planning/PlanningPage", () => ({
  PlanningPage: () => <h1>mock-planning</h1>,
}));
vi.mock("./components/equipment/EquipmentPage", () => ({
  EquipmentPage: () => <h1>mock-equipment</h1>,
}));
vi.mock("./components/reports/ReportsPage", () => ({
  ReportsPage: ({ focus }: { focus?: string }) => <h1>mock-reports-{focus ?? "overview"}</h1>,
}));
vi.mock("./components/settings/SettingsPage", () => ({
  SettingsPage: () => <h1>mock-settings</h1>,
}));
vi.mock("./components/sync/SyncPage", () => ({
  SyncPage: () => <h1>mock-sync</h1>,
}));
vi.mock("./components/metadata/MetadataPage", () => ({
  MetadataPage: () => <h1>mock-metadata</h1>,
}));

import { App } from "./App";

async function renderRoute(path: string, heading: string) {
  const view = render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
  expect(await screen.findByRole("heading", { name: heading })).toBeInTheDocument();
  view.unmount();
}

test("loads every lazy route module and preserves focused performance routes", async () => {
  const routes = [
    ["/", "mock-dashboard"],
    ["/activities", "mock-activities"],
    ["/activities/42", "mock-activity-detail"],
    ["/performance", "mock-performance-overview"],
    ["/performance/load", "mock-performance-load"],
    ["/performance/fitness", "mock-performance-fitness"],
    ["/performance/running-form", "mock-performance-running-form"],
    ["/performance/thresholds", "mock-performance-thresholds"],
    ["/performance/cycling", "mock-performance-cycling"],
    ["/recovery", "mock-recovery"],
    ["/planning", "mock-planning"],
    ["/equipment", "mock-equipment"],
    ["/reports", "mock-reports-overview"],
    ["/reports/weekly", "mock-reports-weekly"],
    ["/reports/statistics", "mock-reports-statistics"],
    ["/reports/group-comparison", "mock-reports-group-comparison"],
    ["/settings", "mock-settings"],
    ["/sync", "mock-sync"],
    ["/metadata", "mock-metadata"],
  ] as const;

  for (const [path, heading] of routes) {
    await renderRoute(path, heading);
  }
});

test("renders development and unknown placeholders with a working home link", async () => {
  await renderRoute("/__dev/design-system", "設計系統");
  const view = render(
    <MemoryRouter initialEntries={["/not-a-route"]}>
      <App />
    </MemoryRouter>,
  );
  expect(await screen.findByRole("heading", { name: "找不到頁面" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "回到首頁" })).toHaveAttribute("href", "/");
  view.unmount();
});
