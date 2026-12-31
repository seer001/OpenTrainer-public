import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Request } from "@playwright/test";

const OSM_PATTERN = "https://tile.openstreetmap.org/**";
const TRANSPARENT_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
  "base64",
);

function isLoopback(url: string): boolean {
  const parsed = new URL(url);
  return parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost" || parsed.hostname === "::1";
}

async function openRouteTab(page: Page): Promise<void> {
  await page.goto("/activities/1");
  await expect(page.getByRole("heading", { level: 1, name: "E2E Long Run" })).toBeVisible();
  await page.getByRole("button", { name: "路線" }).click();
  await expect(page.getByRole("group", { name: /本機 GPS 路線圖表/ })).toBeVisible();
}

async function expectNoSeriousAxeViolations(page: Page): Promise<void> {
  const result = await new AxeBuilder({ page }).analyze();
  expect(
    result.violations.filter((violation) => violation.impact === "critical" || violation.impact === "serious"),
  ).toEqual([]);
}

test.beforeEach(async ({ request }) => {
  const response = await request.post("/__e2e__/reset");
  expect(response.ok(), await response.text()).toBe(true);
});

test("charts expose synchronized backend-owned values across pointer and keyboard", async ({ page }) => {
  await page.goto("/activities/1");
  await page.getByRole("button", { name: "圖表" }).click();
  await expect(page.getByRole("heading", { name: "完整串流強度分析" })).toBeVisible();
  await expect(page.getByText(/完整來源點計算/)).toContainText("121");

  const heartRate = page.locator('svg[aria-label*="心率串流圖表"]');
  const pace = page.locator('svg[aria-label*="配速串流圖表"]');
  await heartRate.hover({ position: { x: 180, y: 120 } });
  await expect(page.locator(".chart-cursor")).toHaveCount(2);
  await expect(page.locator(".chart-tooltip")).toHaveCount(2);
  await expect(page.locator(".chart-zone-band").first()).toBeVisible();

  await heartRate.focus();
  await heartRate.press("End");
  await expect(page.getByRole("status").filter({ hasText: "心率 詳細資料" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "配速 詳細資料" })).toBeVisible();
  await expectNoSeriousAxeViolations(page);
  await pace.press("Escape");
  await expect(page.locator(".chart-cursor")).toHaveCount(0);

  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});

test("OSM tiles are absent before consent and origin-scoped after consent", async ({ page, baseURL }) => {
  const external: Request[] = [];
  const tileRequests: Request[] = [];
  page.on("request", (request) => {
    if (!isLoopback(request.url()) && !request.url().startsWith("data:")) external.push(request);
  });
  await page.route(OSM_PATTERN, async (route) => {
    tileRequests.push(route.request());
    await route.fulfill({ status: 200, contentType: "image/png", body: TRANSPARENT_PNG });
  });

  await openRouteTab(page);
  await expect(page.getByRole("heading", { name: "加入 OpenStreetMap 底圖" })).toBeVisible();
  await expectNoSeriousAxeViolations(page);
  await page.waitForTimeout(250);
  expect(external).toEqual([]);
  await expect(page.locator('img[src^="https://tile.openstreetmap.org"]')).toHaveCount(0);

  await page.getByRole("button", { name: "僅本次載入" }).click();
  await expect(page.getByRole("link", { name: "© OpenStreetMap contributors" }).first()).toBeVisible();
  await expect.poll(() => tileRequests.length).toBeGreaterThan(0);
  await expectNoSeriousAxeViolations(page);
  await expect(page.locator("img.leaflet-tile").first()).toHaveAttribute("referrerpolicy", "origin");

  const expectedReferer = `${new URL(baseURL ?? "http://127.0.0.1:4175").origin}/`;
  for (const request of tileRequests) {
    expect(request.url()).toMatch(/^https:\/\/tile\.openstreetmap\.org\/\d+\/\d+\/\d+\.png$/);
    const referer = await request.headerValue("referer");
    expect(referer).toBe(expectedReferer);
    expect(referer).not.toContain("/activities/1");
  }
  expect(new Set(external.map((request) => new URL(request.url()).origin))).toEqual(
    new Set(["https://tile.openstreetmap.org"]),
  );

  const requestCount = tileRequests.length;
  await page.getByRole("button", { name: "停用外部圖磚" }).click();
  await expect(page.getByRole("heading", { name: "加入 OpenStreetMap 底圖" })).toBeVisible();
  await page.getByRole("button", { name: "總覽" }).click();
  await page.getByRole("button", { name: "路線" }).click();
  await page.waitForTimeout(250);
  expect(tileRequests).toHaveLength(requestCount);
});

test("remembered OSM consent survives navigation and Settings revokes it", async ({ page }) => {
  const tileRequests: Request[] = [];
  await page.route(OSM_PATTERN, async (route) => {
    tileRequests.push(route.request());
    await route.fulfill({ status: 200, contentType: "image/png", body: TRANSPARENT_PNG });
  });

  await page.goto("/settings");
  const consent = page.getByLabel("允許 OpenStreetMap 外部圖磚並記住");
  await expect(consent).not.toBeChecked();
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/v1/preferences/display") && response.request().method() === "PUT"),
    consent.click(),
  ]);
  await expect(consent).toBeChecked();

  await openRouteTab(page);
  await expect(page.getByLabel("OpenStreetMap 路線底圖")).toBeVisible();
  await expect.poll(() => tileRequests.length).toBeGreaterThan(0);
  const requestCount = tileRequests.length;

  await page.goto("/settings");
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/v1/preferences/display") && response.request().method() === "PUT"),
    page.getByLabel("允許 OpenStreetMap 外部圖磚並記住").click(),
  ]);
  await openRouteTab(page);
  await expect(page.getByRole("heading", { name: "加入 OpenStreetMap 底圖" })).toBeVisible();
  await page.waitForTimeout(250);
  expect(tileRequests).toHaveLength(requestCount);
});
