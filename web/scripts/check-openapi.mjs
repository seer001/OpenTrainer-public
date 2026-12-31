import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const scriptPath = fileURLToPath(import.meta.url);
const webRoot = resolve(dirname(scriptPath), "..");
const generatedPath = join(webRoot, "src/api/generated.ts");

export function assertGeneratedMatch(expectedPath, candidatePath) {
  if (!existsSync(expectedPath)) {
    throw new Error(`Missing checked-in OpenAPI types: ${expectedPath}`);
  }
  const expected = readFileSync(expectedPath, "utf8");
  const candidate = readFileSync(candidatePath, "utf8");
  if (expected !== candidate) {
    throw new Error(
      `OpenAPI types are stale. Run npm run generate:openapi and include the generated file: ${expectedPath}`,
    );
  }
}

export function checkOpenapi() {
  const tempRoot = mkdtempSync(join(tmpdir(), "opentrainer-openapi-check-"));
  const candidatePath = join(tempRoot, "generated.ts");
  try {
    execFileSync(process.execPath, [join(webRoot, "scripts/generate-openapi.mjs")], {
      cwd: webRoot,
      env: { ...process.env, OPENAPI_OUTPUT: candidatePath },
      stdio: "inherit",
    });
    assertGeneratedMatch(generatedPath, candidatePath);
  } finally {
    rmSync(tempRoot, { recursive: true, force: true });
  }
}

if (process.argv[1] && resolve(process.argv[1]) === scriptPath) {
  try {
    checkOpenapi();
  } catch (error) {
    console.error(error instanceof Error ? error.message : error);
    process.exitCode = 1;
  }
}
