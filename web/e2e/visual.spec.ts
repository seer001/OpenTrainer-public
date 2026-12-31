import { readFile } from "node:fs/promises";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { NAV_ITEMS } from "../src/app/navigation";

type Theme = "light" | "dark";
type Layout = "mobile" | "tablet" | "desktop";

type VisualContract = {
  layout: Layout;
  topbar_height: { min: number; max: number };
  main_left: number;
  main_width: number;
  sidebar_width: number;
  menu_visible: boolean;
  mobile_dock_visible: boolean;
  horizontal_overflow: number;
  tokens: Record<string, string>;
};

type ObservedVisualContract = Omit<VisualContract, "topbar_height"> & {
  topbar_height: number;
};

type VisualScenario = {
  id: string;
  theme: Theme;
  viewport: { width: number; height: number };
  contract: VisualContract;
};

type VisualManifest = {
  schema_version: number;
  baseline_kind: string;
  capture: {
    route: string;
    locale: string;
    timezone_id: string;
    device_scale_factor: number;
    animations: string;
    caret: string;
    density: string;
  };
  scenarios: VisualScenario[];
};

const manifestUrl = new URL("./visual-baseline-manifest.json", import.meta.url);
const manifest = JSON.parse(await readFile(manifestUrl, "utf8")) as VisualManifest;

const RETIREMENT_REPLACEMENT_PAGES = [
  { id: "activity-detail", path: "/activities/1" },
  { id: "performance-load", path: "/performance/load" },
  { id: "performance-fitness", path: "/performance/fitness" },
  { id: "performance-running-form", path: "/performance/running-form" },
  { id: "performance-thresholds", path: "/performance/thresholds" },
  { id: "performance-cycling", path: "/performance/cycling" },
  { id: "reports-weekly", path: "/reports/weekly" },
  { id: "reports-statistics", path: "/reports/statistics" },
  { id: "reports-group-comparison", path: "/reports/group-comparison" },
] as const;

const RELEASE_PAGES = [...NAV_ITEMS, ...RETIREMENT_REPLACEMENT_PAGES];

// Axe returns a very large `incomplete` tree for SVG text in WebKit. Recording
// that payload for every route can grow a single retained trace past 100 MiB
// and eventually stall the WebKit worker before it sends the next navigation.
// Failure screenshots, named route/width steps and the filtered blocking
// violations remain available without serializing the full axe result.
test.use({ trace: "off" });

test.beforeEach(async ({ request }) => {
  const response = await request.post("/__e2e__/reset");
  expect(response.ok(), await response.text()).toBe(true);
});

function assertManifestIsComplete(value: VisualManifest): void {
  expect(value.schema_version).toBe(1);
  expect(value.baseline_kind).toBe("structural_visual_contract");
  expect(value.capture).toEqual({
    route: "/",
    locale: "zh-TW",
    timezone_id: "Asia/Taipei",
    device_scale_factor: 1,
    animations: "disabled",
    caret: "hidden",
    density: "comfortable",
  });

  const expectedIds = ["light", "dark"].flatMap((theme) =>
    [390, 768, 1440].map((width) => `app-shell-${theme}-${width}`),
  );
  expect(manifest.scenarios.map((scenario) => scenario.id).sort()).toEqual(expectedIds.sort());
  expect(new Set(manifest.scenarios.map((scenario) => scenario.id)).size).toBe(expectedIds.length);
}

async function forceDisplayPreference(page: Page, theme: Theme): Promise<void> {
  await page.route("**/api/v1/preferences/display", async (route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }
    await route.fulfill({
      json: {
        key: "display",
        value: {
          schema_version: 1,
          theme,
          density: manifest.capture.density,
          units: "metric",
        },
        reasons: [],
      },
    });
  });
  await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
}

async function readVisualContract(page: Page): Promise<ObservedVisualContract> {
  return page.evaluate(() => {
    const root = document.documentElement;
    const topbar = document.querySelector<HTMLElement>(".shell-topbar");
    const main = document.querySelector<HTMLElement>(".shell-main");
    const sidebar = document.querySelector<HTMLElement>(".shell-sidebar-desktop");
    const menu = document.querySelector<HTMLElement>(".menu-toggle");
    const mobileDock = document.querySelector<HTMLElement>(".mobile-dock");
    if (!topbar || !main || !sidebar || !menu || !mobileDock) {
      throw new Error("App Shell visual landmarks are incomplete");
    }

    const visible = (element: HTMLElement): boolean => {
      const style = getComputedStyle(element);
      const rect = element.getBoundingClientRect();
      return style.display !== "none" && style.visibility !== "hidden" && rect.width > 0 && rect.height > 0;
    };
    const topbarRect = topbar.getBoundingClientRect();
    const mainRect = main.getBoundingClientRect();
    const sidebarRect = sidebar.getBoundingClientRect();
    const rootStyle = getComputedStyle(root);
    const width = window.innerWidth;

    return {
      layout: width < 768 ? "mobile" : width < 1024 ? "tablet" : "desktop",
      topbar_height: Math.round(topbarRect.height),
      main_left: Math.round(mainRect.left),
      main_width: Math.round(mainRect.width),
      sidebar_width: visible(sidebar) ? Math.round(sidebarRect.width) : 0,
      menu_visible: visible(menu),
      mobile_dock_visible: visible(mobileDock),
      horizontal_overflow: Math.max(0, root.scrollWidth - root.clientWidth),
      tokens: {
        "--bg": rootStyle.getPropertyValue("--bg").trim(),
        "--surface": rootStyle.getPropertyValue("--surface").trim(),
        "--border": rootStyle.getPropertyValue("--border").trim(),
        "--text": rootStyle.getPropertyValue("--text").trim(),
      },
    };
  });
}

test.describe("responsive visual baseline contracts", () => {
  test.beforeAll(() => {
    assertManifestIsComplete(manifest);
  });

  for (const scenario of manifest.scenarios) {
    test(`${scenario.id} matches its baseline`, async ({ page, browserName }, testInfo) => {
      await page.setViewportSize(scenario.viewport);
      await forceDisplayPreference(page, scenario.theme);
      await page.goto(manifest.capture.route);
      await expect(page.locator("html")).toHaveAttribute("data-theme", scenario.theme);
      await expect(page.locator(".shell-main")).toBeVisible();
      await expect(page.locator(".ui-skeleton")).toHaveCount(0, { timeout: 10_000 });
      expect(
        await page.evaluate(() => ({
          locale: navigator.language,
          timezone_id: Intl.DateTimeFormat().resolvedOptions().timeZone,
          device_scale_factor: window.devicePixelRatio,
        })),
      ).toEqual({
        locale: manifest.capture.locale,
        timezone_id: manifest.capture.timezone_id,
        device_scale_factor: manifest.capture.device_scale_factor,
      });
      await page.addStyleTag({
        content: "*, *::before, *::after { animation: none !important; transition: none !important; caret-color: transparent !important; }",
      });
      await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
      });

      const observed = await readVisualContract(page);
      expect(observed.topbar_height).toBeGreaterThanOrEqual(scenario.contract.topbar_height.min);
      expect(observed.topbar_height).toBeLessThanOrEqual(scenario.contract.topbar_height.max);
      expect({ ...observed, topbar_height: scenario.contract.topbar_height }).toEqual(scenario.contract);

      const accessibility = await new AxeBuilder({ page }).analyze();
      const blocking = accessibility.violations.filter(
        (violation) => violation.impact === "critical" || violation.impact === "serious",
      );
      expect(
        blocking,
        `${scenario.id}\n${JSON.stringify(blocking, null, 2)}`,
      ).toEqual([]);

      const screenshotPath = testInfo.outputPath(`${browserName}-${scenario.id}.png`);
      await page.screenshot({
        path: screenshotPath,
        animations: "disabled",
        caret: "hide",
        fullPage: false,
        scale: "css",
      });
      await testInfo.attach(`${browserName}-${scenario.id}`, {
        path: screenshotPath,
        contentType: "image/png",
      });
    });
  }
});

test.describe("all release and retirement routes remain accessible at release widths", () => {
  for (const width of [390, 768, 1440]) {
    test(`all routes at ${width}px have no blocking axe issue`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize({ width, height: width < 768 ? 844 : 900 });

      for (const item of RELEASE_PAGES) {
        await test.step(item.id, async () => {
          await page.goto(item.path);
          await expect(page.locator("main")).toBeVisible();
          await expect(page.locator("main h1").first()).toBeVisible({ timeout: 10_000 });
          await expect(page.locator(".ui-skeleton")).toHaveCount(0, { timeout: 10_000 });

          const accessibility = await new AxeBuilder({ page }).analyze();
          const blocking = accessibility.violations.filter(
            (violation) => violation.impact === "critical" || violation.impact === "serious",
          );
          expect(
            blocking,
            `${item.path} width=${width}\n${JSON.stringify(blocking, null, 2)}`,
          ).toEqual([]);

          const overflow = await page.evaluate(() => {
            const viewportWidth = document.documentElement.clientWidth;
            const landmarks = [".data-table-shell", ".data-browser-page", ".shell-main", ".shell"]
              .flatMap((selector) => {
                const element = document.querySelector<HTMLElement>(selector);
                if (!element) return [];
                const rect = element.getBoundingClientRect();
                const style = getComputedStyle(element);
                return [{
                  selector,
                  left: Math.round(rect.left),
                  right: Math.round(rect.right),
                  width: Math.round(rect.width),
                  clientWidth: element.clientWidth,
                  scrollWidth: element.scrollWidth,
                  overflowX: style.overflowX,
                }];
              });
            return {
              amount: Math.max(0, document.documentElement.scrollWidth - viewportWidth),
              landmarks,
              offenders: [...document.querySelectorAll<HTMLElement>("body *")]
                .flatMap((element) => {
                  const rect = element.getBoundingClientRect();
                  return rect.right > viewportWidth + 1
                    ? [{
                        tag: element.tagName.toLowerCase(),
                        className: element.className,
                        right: Math.round(rect.right),
                        width: Math.round(rect.width),
                      }]
                    : [];
                })
                .slice(0, 12),
            };
          });
          expect(overflow.amount, JSON.stringify(overflow, null, 2)).toBe(0);
        });
      }
    });
  }
});
