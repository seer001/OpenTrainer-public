import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { assertGeneratedMatch } from "./check-openapi.mjs";

test("OpenAPI gate compares generated content even when the expected file is untracked", () => {
  const root = mkdtempSync(join(tmpdir(), "opentrainer-openapi-test-"));
  const expectedPath = join(root, "generated.ts");
  const candidatePath = join(root, "candidate.ts");
  try {
    writeFileSync(expectedPath, "export interface paths {}\n");
    writeFileSync(candidatePath, readFileSync(expectedPath));
    assert.doesNotThrow(() => assertGeneratedMatch(expectedPath, candidatePath));

    writeFileSync(candidatePath, "export interface paths { stale: true }\n");
    assert.throws(() => assertGeneratedMatch(expectedPath, candidatePath), /stale/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
