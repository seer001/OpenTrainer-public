import { mkdir } from "node:fs/promises";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

function installBrowserGates(page: Page): () => void {
  const failures: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") failures.push(`console: ${message.text()}`);
  });
  page.on("pageerror", (error) => failures.push(`pageerror: ${error.message}`));
  page.on("requestfailed", (request) => {
    // Browser engines use different strings for the same intentional abort:
    // Chromium ERR_ABORTED, Firefox NS_BINDING_ABORTED, and WebKit cancelled.
    // React Query also aborts superseded planning reads after invalidation or
    // route navigation; a non-abort failure on the same URL still fails.
    const failure = request.failure()?.errorText ?? "";
    const aborted =
      /ERR_ABORTED|NS_BINDING_ABORTED|cancelled|canceled|Frame load interrupted/i.test(
        failure,
      );
    const url = request.url();
    if (
      aborted &&
      (url.includes("/api/v1/activities/export.csv") ||
        url.includes("/api/v1/planning/"))
    ) {
      return;
    }
    failures.push(`requestfailed: ${request.url()} ${request.failure()?.errorText ?? "unknown"}`);
  });
  return () => expect(failures, failures.join("\n")).toEqual([]);
}

function rebuildReport(dryRun: boolean, asOf: string) {
  return {
    schema_version: 18,
    algorithm_version: "daily-bundle:v2",
    dry_run: dryRun,
    skipped: false,
    activity_count: 807,
    daily_count: 1134,
    method_counts: {},
    changed_activity_count: 3,
    new_activity_count: 26,
    removed_activity_count: 0,
    changed_daily_count: 42,
    new_daily_count: 42,
    removed_daily_count: 0,
    duration_s: 1.5,
    warnings: [],
    from_date: null,
    freshness: {
      status: dryRun ? "stale" : "current",
      reasons: dryRun ? ["source_data_changed"] : [],
      latest_snapshot_date: asOf,
      requested_date: asOf,
    },
  };
}

test.beforeAll(async () => {
  await mkdir("test-results/screenshots", { recursive: true });
});

test.beforeEach(async ({ request }) => {
  const response = await request.post("/__e2e__/reset");
  expect(response.ok(), await response.text()).toBe(true);
});

test("App Shell is usable at desktop, tablet, and mobile widths", async ({ page, browserName }) => {
  const assertBrowserGates = installBrowserGates(page);
  await page.goto("/");
  await expect(page.getByRole("link", { name: "OpenTrainer" })).toBeVisible();

  const themeTokens = await page.evaluate(`({
    background: getComputedStyle(document.documentElement).getPropertyValue("--bg").trim(),
    text: getComputedStyle(document.documentElement).getPropertyValue("--text").trim(),
  })`) as { background: string; text: string };
  expect(themeTokens.background).not.toBe("");
  expect(themeTokens.text).not.toBe("");

  for (const width of [390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: width < 768 ? 844 : 900 });
    await page.screenshot({
      path: `test-results/screenshots/${browserName}-app-shell-${width}.png`,
      fullPage: true,
    });
    if (width < 768) {
      await expect(page.getByRole("navigation", { name: "行動版快速導覽" })).toBeVisible();
    } else if (width >= 1024) {
      await expect(page.getByRole("complementary", { name: "側邊導覽" })).toBeVisible();
    } else {
      await expect(page.getByRole("button", { name: "開啟導覽" })).toBeVisible();
    }
    const accessibility = await new AxeBuilder({ page }).analyze();
    const blocking = accessibility.violations.filter((violation) => violation.impact === "critical" || violation.impact === "serious");
    expect(blocking, `width=${width}\n${JSON.stringify(blocking, null, 2)}`).toEqual([]);
  }
  assertBrowserGates();
});

test("full-stack core flow uses the seeded FastAPI server", async ({ page }) => {
  const assertBrowserGates = installBrowserGates(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "儀表板" })).toBeVisible();
  await expect(page.getByText("E2E Long Run", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "活動" }).first().click();
  const start = await page.evaluate(() => performance.now());
  await expect(page.getByRole("heading", { name: "活動", exact: true })).toBeVisible();
  const interactiveMs = await page.evaluate((started) => performance.now() - started, start);
  expect(interactiveMs).toBeLessThan(1500);
  const search = page.getByPlaceholder("標題、運動…");
  await search.fill("Run 1");
  await expect.poll(() => new URL(page.url()).searchParams.get("search")).toBe("Run 1");
  await search.fill("E2E Long");
  await expect.poll(() => new URL(page.url()).searchParams.get("search")).toBe("E2E Long");
  await page.getByText("已儲存檢視", { exact: true }).click();
  const savedViewForm = page.getByRole("form", { name: "儲存目前活動檢視" });
  await savedViewForm.getByLabel("檢視名稱").fill("E2E saved view");
  await savedViewForm.getByRole("button", { name: "儲存目前檢視" }).click();
  await expect(page.getByRole("status").filter({ hasText: "檢視已儲存" })).toBeVisible();

  await page.getByText("E2E Long Run", { exact: true }).first().click();
  await expect(page).toHaveURL(/\/activities\/1/);
  await expect(page.getByRole("heading", { name: "E2E Long Run" })).toBeVisible();
  await page.getByLabel("標題").fill("Edited E2E Long Run");
  await page.getByRole("button", { name: "儲存變更" }).click();
  await expect(page.getByRole("heading", { name: "Edited E2E Long Run" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await page.goBack();
  await expect(page).toHaveURL(/search=E2E\+Long/);

  await page.getByRole("link", { name: "恢復" }).first().click();
  await expect(page.getByRole("heading", { name: "恢復", exact: true })).toBeVisible();
  await page.getByLabel("每日恢復紀錄").fill("full-stack note");
  await page.getByRole("button", { name: "儲存紀錄" }).click();
  await expect(page.getByRole("status").filter({ hasText: "每日紀錄已儲存" })).toBeVisible();
  await page.getByLabel("健康事件標題").fill("E2E health event");
  await page.getByRole("button", { name: "新增事件" }).click();
  await expect(page.getByRole("status").filter({ hasText: "健康事件已新增" })).toBeVisible();

  await page.getByRole("link", { name: "訓練計畫" }).first().click();
  await expect(page.getByRole("heading", { name: "訓練計畫" })).toBeVisible();
  await expect(page.getByText("長距離", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "確認配對" }).click();
  await expect(page.getByText("已確認", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "取消配對" }).click();
  await expect(page.getByRole("button", { name: "確認配對" })).toBeVisible();
  // The mutation invalidates the planning insight queries. Let those shared
  // React Query requests settle before navigation so a deliberate page change
  // is not mistaken for a network failure.
  await page.waitForLoadState("networkidle");

  await page.getByRole("link", { name: "裝備" }).first().click();
  await expect(page.getByRole("heading", { name: "裝備" })).toBeVisible();
  await expect(page.getByText("E2E Trainer", { exact: true })).toBeVisible();
  const categoryForm = page.getByRole("form", { name: "建立裝備分類" });
  await categoryForm.locator("input").first().fill("E2E Category");
  await categoryForm.getByRole("button", { name: "建立分類" }).click();
  await expect(page.getByText("E2E Category", { exact: true })).toBeVisible();
  const itemForm = page.getByRole("form", { name: "建立項目 E2E Category" });
  await itemForm.locator("input").first().fill("E2E Shoe");
  await itemForm.getByRole("button", { name: "建立項目" }).click();
  await expect(page.getByText("E2E Shoe", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "設定" }).first().click();
  await expect(page.getByRole("heading", { name: "設定" })).toBeVisible();
  const gpx = `<?xml version="1.0"?><gpx version="1.1" creator="e2e"><trk><trkseg><trkpt lat="25.04" lon="121.56"><time>2026-07-13T00:00:00Z</time></trkpt><trkpt lat="25.05" lon="121.57"><time>2026-07-13T00:10:00Z</time></trkpt></trkseg></trk></gpx>`;
  await page.locator('input[type="file"]').setInputFiles({ name: "e2e.gpx", mimeType: "application/gpx+xml", buffer: Buffer.from(gpx) });
  await expect(page.getByText(/匯入完成：活動 #/)).toBeVisible();
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("link", { name: "活動 CSV" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("activities.csv");
  assertBrowserGates();
});

test("stale analysis preserves raw panels and requires dry-run before current", async ({ page }) => {
  const modes: string[] = [];
  let published = false;
  await page.route("**/api/v1/dashboard/panels/**", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.analysis = published
      ? {
          status: "current",
          reasons: [],
          latest_snapshot_date: body.to,
          requested_date: body.to,
          schema_version: 18,
          required_schema_version: 18,
          migration_required: false,
          source_revision: 4,
          built_revision: 4,
          last_built_as_of: body.to,
        }
      : {
          status: "stale",
          reasons: ["source_data_changed"],
          latest_snapshot_date: body.from,
          requested_date: body.to,
          schema_version: 18,
          required_schema_version: 18,
          migration_required: false,
          source_revision: 4,
          built_revision: 3,
          last_built_as_of: body.from,
        };
    await route.fulfill({ response, json: body });
  });
  await page.route("**/api/v1/analysis/rebuild?*", async (route) => {
    const url = new URL(route.request().url());
    const dryRun = url.searchParams.get("dry_run") === "true";
    const asOf = url.searchParams.get("as_of") ?? "2026-07-13";
    modes.push(dryRun ? "dry" : "write");
    if (!dryRun) published = true;
    await route.fulfill({ json: rebuildReport(dryRun, asOf) });
  });
  await page.route("**/api/v1/health", async (route) => {
    const today = new Date().toLocaleDateString("sv-SE");
    await route.fulfill({
      json: {
        status: "ok",
        process: "ok",
        schema_version: 18,
        required_schema_version: 18,
        migration_required: false,
        analysis_status: "current",
        analysis_reasons: [],
        latest_snapshot_date: today,
        requested_date: today,
        current_local_date: today,
        db_readable: true,
        frontend_build: true,
        algorithm_version: "daily-bundle:v2",
      },
    });
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "儀表板" })).toBeVisible();
  await expect(page.getByText("分析快照已過期")).toBeVisible();
  await expect(page.getByRole("button", { name: "確認寫入分析快照" })).toHaveCount(0);

  await page.getByRole("button", { name: "先執行分析試跑" }).click();
  await expect(page.getByText(/807 筆活動/)).toBeVisible();
  expect(modes).toEqual(["dry"]);
  await page.getByRole("button", { name: "確認寫入分析快照" }).click();
  await expect(page.getByText("分析已重建並驗證為最新")).toBeVisible();
  expect(modes).toEqual(["dry", "write"]);
});

test("schema-required state never offers an analysis rebuild", async ({ page }) => {
  let rebuildRequests = 0;
  await page.route("**/api/v1/dashboard/panels/**", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.analysis = {
      status: "migration_required",
      reasons: ["schema_upgrade_required"],
      latest_snapshot_date: null,
      requested_date: body.to,
      schema_version: 15,
      required_schema_version: 18,
      migration_required: true,
      source_revision: null,
      built_revision: null,
      last_built_as_of: null,
    };
    await route.fulfill({ response, json: body });
  });
  await page.route("**/api/v1/analysis/rebuild?*", async (route) => {
    rebuildRequests += 1;
    await route.abort();
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "儀表板" })).toBeVisible();
  await expect(page.getByText("資料庫結構需要升級")).toBeVisible();
  await expect(page.getByText(/db upgrade --dry-run/)).toBeVisible();
  await expect(page.getByRole("button", { name: /分析試跑/ })).toHaveCount(0);
  await expect(page.locator(".ui-skeleton")).toHaveCount(0);
  expect(rebuildRequests).toBe(0);
});

test("active sync polling settles to success and remains visible across pages", async ({ page }) => {
  let polls = 0;
  await page.route("**/api/v1/sync/status", async (route) => {
    polls += 1;
    const active = polls === 1;
    await route.fulfill({
      json: {
        last: {
          started_at: "2026-07-13T10:00:00Z",
          ended_at: active ? null : "2026-07-13T10:00:02Z",
          mode: "api",
          status: active ? "running" : "success",
          items_synced: active ? 0 : 3,
          error: null,
        },
        n_activities: 3,
        latest_activity: "2026-07-13T07:00:00+08:00",
        coverage: {
          activity: { latest_date: "2026-07-13", age_days: 0 },
          wellness: { latest_date: "2026-07-13", age_days: 0 },
          hrv: { latest_date: "2026-07-13", age_days: 0 },
          snapshot: { latest_date: "2026-07-13", age_days: 0 },
        },
        partial_errors: [],
        job_active: active,
      },
    });
  });

  await page.goto("/");
  await expect(page.getByText("同步進行中")).toBeVisible();
  await expect(page.getByText("資料已同步")).toBeVisible({ timeout: 6_000 });
  expect(polls).toBeGreaterThanOrEqual(2);
  await page.getByRole("link", { name: "活動" }).first().click();
  await expect(page.getByRole("heading", { name: "活動", exact: true })).toBeVisible();
  await expect(page.getByText("資料已同步")).toBeVisible();
});
