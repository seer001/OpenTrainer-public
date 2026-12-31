import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const WEB_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SOURCE_ROOT = join(WEB_ROOT, "src");
const OPENAPI_GENERATOR = join(WEB_ROOT, "scripts", "generate-openapi.mjs");
const ALLOWLIST = new Map([
  [
    "https://github.com/advisories/GHSA-qwww-vcr4-c8h2",
    {
      expires: "2026-10-31",
      reason: "RSC action handling is not used by this BrowserRouter-only static SPA.",
    },
  ],
  [
    "https://github.com/advisories/GHSA-52cp-r559-cp3m",
    {
      expires: "2026-09-30",
      reason: "The affected YAML parser is build-only and receives locally generated JSON.",
      buildOnly: true,
    },
  ],
  [
    "https://github.com/advisories/GHSA-mh99-v99m-4gvg",
    {
      expires: "2026-09-30",
      reason: "The affected glob parser is build-only and receives locally generated schema paths.",
      buildOnly: true,
    },
  ],
]);
const RSC_APIS = [
  "RSCStaticRouter",
  "RSCHydratedRouter",
  "ServerRouter",
  "createCallServer",
  "createFromReadableStream",
  "createStaticHandler",
  "getRSCStream",
  "routeRSCServerRequest",
];

function sourceFiles(directory) {
  return readdirSync(directory).flatMap((name) => {
    const candidate = join(directory, name);
    if (statSync(candidate).isDirectory()) return sourceFiles(candidate);
    return [".ts", ".tsx"].includes(extname(candidate)) ? [candidate] : [];
  });
}

for (const file of sourceFiles(SOURCE_ROOT)) {
  const source = readFileSync(file, "utf8");
  const token = RSC_APIS.find((name) => source.includes(name));
  if (token) {
    console.error(`production audit exception invalid: ${file} uses ${token}`);
    process.exit(1);
  }
}

const generatorSource = readFileSync(OPENAPI_GENERATOR, "utf8");
const localOpenapiContract = generatorSource.includes("scripts/export_openapi.py")
  && generatorSource.includes('const documentPath = join(tempRoot, "openapi.json")')
  && !generatorSource.includes("OPENAPI_INPUT");

const includeDevelopment = process.argv.includes("--all");
const audit = spawnSync(
  "npm",
  includeDevelopment ? ["audit", "--json"] : ["audit", "--omit=dev", "--json"],
  { cwd: WEB_ROOT, encoding: "utf8" },
);
let report;
try {
  report = JSON.parse(audit.stdout);
} catch {
  console.error(audit.stderr || audit.stdout || "npm audit returned no JSON report");
  process.exit(2);
}
if (!report.vulnerabilities || !report.metadata?.vulnerabilities) {
  console.error(report.message || "npm audit report is incomplete");
  process.exit(2);
}

const today = new Date().toISOString().slice(0, 10);
const advisories = Object.values(report.vulnerabilities).flatMap((vulnerability) =>
  vulnerability.via.filter((item) => typeof item === "object"),
);
const blocking = [];
const accepted = [];
for (const advisory of advisories) {
  if (!["high", "critical"].includes(advisory.severity)) continue;
  const exception = ALLOWLIST.get(advisory.url);
  if (
    !exception
    || today > exception.expires
    || (exception.buildOnly && (!includeDevelopment || !localOpenapiContract))
  ) {
    blocking.push(advisory);
  } else {
    accepted.push({ advisory, exception });
  }
}

for (const { advisory, exception } of accepted) {
  console.warn(
    `accepted until ${exception.expires}: ${advisory.url} — ${exception.reason}`,
  );
}
if (blocking.length) {
  for (const advisory of blocking) {
    console.error(
      `blocking ${advisory.severity} advisory: ${advisory.url} (${advisory.title})`,
    );
  }
  process.exit(1);
}

const counts = report.metadata.vulnerabilities;
console.log(
  `${includeDevelopment ? "full" : "production"} dependency audit passed: critical=${counts.critical}, high=${counts.high}, ` +
    `moderate=${counts.moderate}, accepted_high=${accepted.length}`,
);
