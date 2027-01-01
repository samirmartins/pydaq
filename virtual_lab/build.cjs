const fs = require("node:fs");
const path = require("node:path");
const esbuild = require("esbuild");

const outDir = process.argv[2];
if (!outDir) {
  console.error("Usage: node build.cjs <outputDir>");
  process.exit(2);
}

const rootDir = __dirname;
const assetsDir = path.join(outDir, "assets");
fs.mkdirSync(assetsDir, { recursive: true });

const nodePaths = (process.env.NODE_PATH || "")
  .split(path.delimiter)
  .map((p) => p.trim())
  .filter(Boolean);

Promise.all([
  esbuild.build({
    entryPoints: [path.join(rootDir, "src", "main.ts")],
    bundle: true,
    format: "esm",
    target: ["es2022"],
    outfile: path.join(assetsDir, "app.js"),
    sourcemap: false,
    minify: true,
    nodePaths,
    loader: {
      ".woff2": "file",
      ".woff": "file",
      ".ttf": "file",
    },
    assetNames: "fonts/[name]",
    metafile: true,
  }),
  esbuild.build({
    entryPoints: [path.join(rootDir, "src", "worker", "pyodide_worker.ts")],
    bundle: true,
    format: "esm",
    target: ["es2022"],
    outfile: path.join(assetsDir, "pyodide_worker.js"),
    sourcemap: false,
    minify: true,
    nodePaths,
  }),
]).then(([app]) => {
  const files = Object.keys(app.metafile.outputs).map(file => path.relative(outDir, file).split(path.sep).join("/"));
  process.stdout.write(JSON.stringify(files));
}).catch((err) => {
  console.error(err);
  process.exit(1);
});
