// Puts everything the demo's server needs into public/runtime: Python for the browser, the packages it
// uses, and OrinWon's own code. Run by `npm run build` and `npm run dev`.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const web = join(dirname(fileURLToPath(import.meta.url)), "..");
export const root = join(web, "..");
export const runtime = join(web, "public", "runtime");
const pyodide = join(web, "node_modules", "pyodide");
const downloads = join(web, "node_modules", ".cache", "wheels");
const wanted = JSON.parse(readFileSync(join(root, "demo", "packages.json"), "utf8"));

/** Downloads a file once, and refuses it if it isn't the one that was tested. */
async function download(url, sha256) {
  mkdirSync(downloads, { recursive: true });
  const path = join(downloads, basename(url));
  if (!existsSync(path)) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${url} answered ${response.status}`);
    writeFileSync(path, Buffer.from(await response.arrayBuffer()));
  }
  const found = createHash("sha256").update(readFileSync(path)).digest("hex");
  if (found !== sha256) {
    rmSync(path);
    throw new Error(`${basename(url)} isn't the expected file.`);
  }
  return path;
}

/** `withTests` adds what only the tests use, which never belongs on the website. */
export async function prepare({ to = runtime, withTests = false } = {}) {
  rmSync(to, { recursive: true, force: true });
  mkdirSync(to, { recursive: true });
  for (const name of ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip"]) {
    copyFileSync(join(pyodide, name), join(to, name));
  }

  const lock = JSON.parse(readFileSync(join(pyodide, "pyodide-lock.json"), "utf8"));
  const { version } = JSON.parse(readFileSync(join(pyodide, "package.json"), "utf8"));
  const packages = {};
  for (const name of wanted.pyodide) {
    const found = lock.packages[name];
    const file = await download(`https://cdn.jsdelivr.net/pyodide/v${version}/full/${found.file_name}`, found.sha256);
    copyFileSync(file, join(to, found.file_name));
    // Leaves out optional companions, such as the templates that FastAPI can use and OrinWon doesn't.
    packages[name] = { ...found, depends: found.depends.filter((other) => wanted.pyodide.includes(other)) };
  }
  for (const [name, { url, sha256 }] of Object.entries({ ...wanted.pypi, ...(withTests ? wanted.tests : {}) })) {
    const file = await download(url, sha256);
    copyFileSync(file, join(to, basename(file)));
    packages[name.replace("_", "-")] = {
      name, version: basename(file).split("-")[1], file_name: basename(file), install_dir: "site", sha256,
      package_type: "package", imports: [name], depends: [], unvendored_tests: false,
    };
  }
  writeFileSync(join(to, "pyodide-lock.json"), JSON.stringify({ info: lock.info, packages }));

  execFileSync("tar", ["--exclude", "__pycache__", "--exclude", ".DS_Store", "-czf", join(to, "orinwon.tgz"),
    "orinwon", "sections", "database", "sample", "demo"], { cwd: root, env: { ...process.env, COPYFILE_DISABLE: "1" } });
  return Object.keys(packages);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) await prepare();
