// Runs OrinWon's tests on what the demo runs on: Python and PostgreSQL made for the browser.
// `npm test` runs every file, several at a time and each with a database of its own.
// `npm test -- test_ledger.py -k journal` runs one file, and passes the rest on to pytest.
import { spawn } from "node:child_process";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { availableParallelism } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { prepare, root } from "./runtime.mjs";

const runtime = join(root, "web", "node_modules", ".cache", "test-runtime") + "/";
const tests = join(root, "tests");
const [first, ...rest] = process.argv.slice(2);

if (first === "--part") process.exit(await run(rest));

await prepare({ to: runtime, withTests: true });
if (first) process.exit(await part([first, ...rest]));

// The largest files first, so that no long one is left for the end.
const size = (name) => statSync(join(tests, name)).size;
const files = readdirSync(tests).filter((name) => /^test_.*\.py$/.test(name));
files.sort((a, b) => size(b) - size(a));
// A large file runs in parts, side by side.
const waiting = files.flatMap((name) => {
  const parts = Math.ceil(size(name) / 20_000);
  return Array.from({ length: parts }, (_, place) => (parts > 1 ? [name, `--part-of=${place + 1}/${parts}`] : [name]));
});
let failed = 0;
async function take() {
  for (let options = waiting.shift(); options; options = waiting.shift()) {
    const code = await part(options);
    failed ||= code;
  }
}
await Promise.all(Array.from({ length: Math.min(8, Math.max(1, availableParallelism() - 2)) }, take));
console.log(failed ? "Some tests failed." : "Every test passed.");
process.exit(failed);

/** Runs pytest in a process of its own, and prints what it said when it is done. */
function part(options) {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [fileURLToPath(import.meta.url), "--part", ...options]);
    let said = "";
    child.stdout.on("data", (text) => (said += text));
    child.stderr.on("data", (text) => (said += text));
    child.on("close", (code) => {
      console.log(`${options.join(" ")}\n${said}`);
      resolve(code ?? 1);
    });
  });
}

async function run([file, ...options]) {
  const { PGlite } = await import("@electric-sql/pglite");
  const { loadPyodide } = await import("pyodide");
  const { startPython } = await import("../src/demo/python.ts");
  const source = new Uint8Array(readFileSync(join(runtime, "orinwon.tgz"))).buffer;
  const python = await startPython({ load: loadPyodide, runtime, source, db: await PGlite.create() });
  python.mountNodeFS("/orinwon/tests", tests);
  python.globals.set("options", python.toPy([`tests/${file}`, ...options]));
  return python.runPythonAsync(`
import os, sys, pytest
sys.dont_write_bytecode = True
os.chdir("/orinwon")
int(pytest.main(["-q", "-p", "no:cacheprovider", "-W", "ignore::pytest.PytestRemovedIn10Warning", *options]))
`);
}
