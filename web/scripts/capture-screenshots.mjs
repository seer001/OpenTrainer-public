/**
 * Capture README screenshots from a running instance.
 *
 * Point it at a demo instance (`opentrainer demo --apply`), never at a real
 * one: these images are published, and a real database holds health data and
 * precise GPS routes.
 *
 * Usage:
 *   node web/scripts/capture-screenshots.mjs --base http://127.0.0.1:8010 --out docs/screenshots
 */
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

import { chromium } from "@playwright/test";

function arg(name, fallback) {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 ? process.argv[index + 1] : fallback;
}

const base = arg("base", "http://127.0.0.1:8010");
const outDir = resolve(process.cwd(), arg("out", "docs/screenshots"));

const SHOTS = [
  { name: "dashboard", path: "/" },
  { name: "performance", path: "/performance" },
  { name: "reports-weekly", path: "/reports/weekly" },
  { name: "planning", path: "/planning" },
  { name: "activities", path: "/activities" },
  { name: "recovery", path: "/recovery" },
  { name: "settings", path: "/settings" },
];

await mkdir(outDir, { recursive: true });

const browser = await chromium.launch();
for (const scheme of ["light", "dark"]) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 960 },
    deviceScaleFactor: 2,
    colorScheme: scheme,
  });
  const page = await context.newPage();
  for (const shot of SHOTS) {
    await page.goto(`${base}${shot.path}`, { waitUntil: "networkidle" });
    // Charts animate in; settle before capturing so the baseline is stable.
    await page.waitForTimeout(900);
    const file = `${outDir}/${shot.name}${scheme === "dark" ? "-dark" : ""}.png`;
    await page.screenshot({ path: file });
    console.log(`captured ${file}`);
  }
  await context.close();
}
await browser.close();
