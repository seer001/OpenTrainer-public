import { expect, test, type Page } from "@playwright/test";

test.beforeEach(async ({ request }) => {
  const response = await request.post("/__e2e__/reset");
  expect(response.ok(), await response.text()).toBe(true);
});

async function expectSettledRoute(
  page: Page,
  route: string,
  heading: string,
): Promise<void> {
  await page.goto(route);
  await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible({
    timeout: 10_000,
  });
  await expect(page.locator(".ui-skeleton")).toHaveCount(0, { timeout: 10_000 });
}

async function exerciseChartKeyboard(
  page: Page,
  {
    route,
    heading,
    chartName,
    detailHeading,
  }: {
    route: string;
    heading: string;
    chartName: string;
    detailHeading: string;
  },
): Promise<void> {
  await expectSettledRoute(page, route, heading);
  const chart = page.locator(`svg[role="group"][aria-label*="${chartName}"]`).first();
  await expect(chart).toBeVisible();
  await expect(chart).toHaveAttribute("tabindex", "0");
  await expect(chart.locator("xpath=..").locator('[tabindex="0"]')).toHaveCount(1);
  await chart.press("ArrowRight");
  await expect(
    page.getByRole("status").filter({ hasText: detailHeading }).last(),
  ).toBeVisible();
}

test("dashboard layout controls work from the keyboard", async ({ page }) => {
  await expectSettledRoute(page, "/", "儀表板");

  const editor = page.getByRole("button", { name: "編輯面板" });
  await editor.press("Enter");
  await expect(page.getByText("面板顯示")).toBeVisible();

  const activityPanel = page.getByRole("checkbox", { name: "活動總覽" });
  await activityPanel.press("Space");
  await expect(activityPanel).not.toBeChecked();
  await expect(page.getByRole("status").filter({ hasText: "面板配置已儲存" })).toBeVisible();
});

test("activities list and detail charts work from the keyboard", async ({ page }) => {
  await expectSettledRoute(page, "/activities", "活動");

  const activityRow = page.getByRole("row", { name: /E2E Long Run/ });
  await expect(activityRow).toHaveAttribute("tabindex", "0");
  await activityRow.press("Enter");
  await expect(page).toHaveURL(/\/activities\/1$/);
  await expect(page.getByRole("heading", { level: 1, name: "E2E Long Run" })).toBeVisible();

  const chartsTab = page.getByRole("button", { name: "圖表" });
  await chartsTab.press("Enter");
  const chart = page.locator('svg[role="group"][aria-label*="心率串流圖表"]');
  await expect(chart).toHaveAttribute("tabindex", "0");
  await chart.press("ArrowRight");
  await expect(
    page.getByRole("status").filter({ hasText: /心率\s*詳細資料/ }),
  ).toBeVisible();
});

const PERFORMANCE_CHARTS = [
  {
    route: "/performance/load",
    heading: "訓練負荷與狀態",
    chartName: "CTL／ATL／TSB圖表",
    detailHeading: "CTL／ATL／TSB詳細資料",
  },
  {
    route: "/performance/fitness",
    heading: "體能與成績預測",
    chartName: "VO₂max 比較圖表",
    detailHeading: "VO₂max 比較詳細資料",
  },
  {
    route: "/performance/running-form",
    heading: "跑步姿勢與效率",
    chartName: "步頻趨勢圖表",
    detailHeading: "步頻趨勢詳細資料",
  },
  {
    route: "/performance/thresholds",
    heading: "乳酸閾值與 DFA HRVT",
    chartName: "心率閾值趨勢圖表",
    detailHeading: "心率閾值趨勢詳細資料",
  },
  {
    route: "/performance/cycling",
    heading: "單車表現",
    chartName: "每週 TSS圖表",
    detailHeading: "每週 TSS詳細資料",
  },
] as const;

for (const scenario of PERFORMANCE_CHARTS) {
  test(`${scenario.heading} chart has one keyboard entry point`, async ({ page }) => {
    await exerciseChartKeyboard(page, scenario);
  });
}

const REPORT_CHARTS = [
  {
    route: "/reports/weekly",
    heading: "週報",
    chartName: "每週訓練負荷圖表",
    detailHeading: "每週訓練負荷詳細資料",
  },
  {
    route: "/reports/statistics",
    heading: "統計",
    chartName: "訓練距離趨勢圖表",
    detailHeading: "訓練距離趨勢詳細資料",
  },
] as const;

for (const scenario of REPORT_CHARTS) {
  test(`${scenario.heading} chart has one keyboard entry point`, async ({ page }) => {
    await exerciseChartKeyboard(page, scenario);
  });
}

test("recovery trend has one keyboard entry point", async ({ page }) => {
  await exerciseChartKeyboard(page, {
    route: "/recovery",
    heading: "恢復",
    chartName: "靜息心率趨勢圖",
    detailHeading: "靜息心率詳細資料",
  });
});

test("planning creation controls work from the keyboard", async ({ page }) => {
  await expectSettledRoute(page, "/planning", "訓練計畫");

  const create = page.getByRole("button", { name: "建立新目標" });
  await create.press("Enter");
  await expect(page.getByRole("heading", { name: "建立目標" })).toBeVisible();
  await expect(page.getByRole("button", { name: "產生預覽" })).toBeEnabled();

  const close = page.getByRole("button", { name: "關閉建立表單" });
  await close.press("Enter");
  await expect(page.getByRole("heading", { name: "建立目標" })).toHaveCount(0);
});

test("sync controls remain operable from the keyboard", async ({ page }) => {
  await expectSettledRoute(page, "/sync", "資料同步");

  const limit = page.getByLabel("最大項目數");
  await limit.press("ArrowUp");
  await expect(limit).toHaveValue("51");

  const refresh = page.getByRole("button", { name: "重新整理" });
  await refresh.press("Enter");
  await expect(page.getByText("尚無同步工作")).toBeVisible();
});
