import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const projectRoot = resolve(webRoot, "..");
const generatedPath = process.env.OPENAPI_OUTPUT
  ? resolve(projectRoot, process.env.OPENAPI_OUTPUT)
  : join(webRoot, "src/api/generated.ts");
const python = process.env.OPENAPI_PYTHON
  ? resolve(process.env.OPENAPI_PYTHON)
  : join(projectRoot, ".venv/bin/python");
const tempRoot = mkdtempSync(join(tmpdir(), "opentrainer-openapi-"));
const documentPath = join(tempRoot, "openapi.json");

try {
  const document = execFileSync(python, [join(projectRoot, "scripts/export_openapi.py")], {
    cwd: projectRoot,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: join(projectRoot, "src") },
  });
  writeFileSync(documentPath, document);
  const cli = join(webRoot, "node_modules/.bin/openapi-typescript");
  execFileSync(cli, [documentPath, "-o", generatedPath], { cwd: webRoot, stdio: "inherit" });
  const generated = readFileSync(generatedPath, "utf8");
  if (!generated.includes("export interface paths")) {
    throw new Error("OpenAPI generator did not produce a paths type");
  }
} finally {
  rmSync(tempRoot, { recursive: true, force: true });
}
