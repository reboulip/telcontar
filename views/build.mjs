// One self-contained HTML file per view, committed in the Python package: `npm run build`.
// A view is a folder with an index.html. CI rebuilds and fails on any difference.
import { copyFileSync, existsSync, mkdirSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";

const here = dirname(fileURLToPath(import.meta.url));
const target = join(here, "..", "telcontar", "web", "views");
const pages = readdirSync(here).filter(
  (name) => !["node_modules", "shared", "test", "dist"].includes(name) &&
    existsSync(join(here, name, "index.html")),
);

mkdirSync(target, { recursive: true });
for (const page of pages) {
  const outDir = join(here, "dist", page);
  await build({
    configFile: join(here, "vite.config.js"),
    root: join(here, page),
    logLevel: "warn",
    build: { outDir, emptyOutDir: true },
  });
  copyFileSync(join(outDir, "index.html"), join(target, `${page}.html`));
}
