import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

// JSX is compiled by Vite's own transformer: no Babel preset needed.
export default defineConfig({
  oxc: { jsx: { runtime: "automatic", importSource: "preact" } },
  plugins: [viteSingleFile()],
  server: { fs: { allow: [".."] } },
  test: { environment: "happy-dom" },
});
