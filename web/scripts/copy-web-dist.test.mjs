import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const webRoot = resolve(fileURLToPath(new URL("..", import.meta.url)));
const script = join(webRoot, "scripts/copy-web-dist.mjs");

test("copy-web-dist refuses an implicit source-tree destination", () => {
  const result = spawnSync(process.execPath, [script], {
    cwd: webRoot,
    encoding: "utf8",
  });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /required --destination/);
});

test("copy-web-dist writes only to the requested destination", () => {
  const temporary = mkdtempSync(join(tmpdir(), "opentrainer-copy-web-"));
  const destination = join(temporary, "package-web");
  try {
    execFileSync(process.execPath, [script, "--destination", destination], {
      cwd: webRoot,
    });
    assert.equal(existsSync(join(destination, "index.html")), true);
    assert.match(readFileSync(join(destination, "index.html"), "utf8"), /id="root"/);
  } finally {
    rmSync(temporary, { recursive: true, force: true });
  }
});
