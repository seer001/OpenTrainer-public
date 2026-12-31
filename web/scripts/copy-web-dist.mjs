import { access, cp, mkdir, rm } from "node:fs/promises";
import { constants } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const projectRoot = resolve(webRoot, "..");
const source = join(webRoot, "dist");

function destinationArgument(argv) {
  const equals = argv.find((value) => value.startsWith("--destination="));
  if (equals) return equals.slice("--destination=".length);
  const index = argv.indexOf("--destination");
  return index >= 0 ? argv[index + 1] : undefined;
}

const destinationValue = destinationArgument(process.argv.slice(2));
if (!destinationValue) {
  throw new Error(
    "Missing required --destination. Refusing to copy a generated frontend into the source tree implicitly.",
  );
}
const destination = resolve(projectRoot, destinationValue);

await access(join(source, "index.html"), constants.R_OK);

await rm(destination, { recursive: true, force: true });
await mkdir(destination, { recursive: true });
await cp(source, destination, { recursive: true });
