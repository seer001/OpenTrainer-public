import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const manifestUrl = new URL("../e2e/visual-baseline-manifest.json", import.meta.url);

test("visual baseline manifest is the complete light/dark responsive matrix", async () => {
  const manifest = JSON.parse(await readFile(manifestUrl, "utf8"));
  assert.equal(manifest.schema_version, 1);
  assert.equal(manifest.baseline_kind, "structural_visual_contract");
  assert.deepEqual(manifest.capture, {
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
  const actualIds = manifest.scenarios.map((scenario) => scenario.id);
  assert.equal(new Set(actualIds).size, expectedIds.length);
  assert.deepEqual(actualIds.toSorted(), expectedIds.toSorted());

  for (const scenario of manifest.scenarios) {
    assert.equal(scenario.viewport.width, Number(scenario.id.split("-").at(-1)));
    assert.equal(scenario.theme, scenario.id.split("-")[2]);
    assert.ok(["light", "dark"].includes(scenario.theme));
    assert.equal(
      scenario.contract.layout,
      scenario.viewport.width < 768 ? "mobile" : scenario.viewport.width < 1200 ? "tablet" : "desktop",
    );
    assert.equal(scenario.contract.horizontal_overflow, 0);
    assert.ok(scenario.contract.topbar_height.min > 0);
    assert.ok(scenario.contract.topbar_height.max >= scenario.contract.topbar_height.min);
    assert.deepEqual(
      Object.keys(scenario.contract.tokens).toSorted(),
      ["--bg", "--border", "--surface", "--text"],
    );
  }
});
