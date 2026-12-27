// Connects Python and PostgreSQL. The worker uses this in a browser, and scripts/test.mjs in Node.
import type { PGlite } from "@electric-sql/pglite";
import type { loadPyodide, PyodideAPI } from "pyodide";

interface Parts {
  load: typeof loadPyodide;
  /** Where public/runtime is, ending in a slash. */
  runtime: string;
  /** What is in orinwon.tgz. */
  source: ArrayBuffer;
  db: PGlite;
}

/** Python with OrinWon's code in /orinwon, and the stand-in for psycopg connected to `db`. */
export async function startPython({ load, runtime, source, db }: Parts): Promise<PyodideAPI> {
  const python = await load({ indexURL: runtime, packageBaseUrl: runtime, lockFileURL: `${runtime}pyodide-lock.json` });
  await python.loadPackage(Object.keys(python.lockfile.packages), { messageCallback: () => {} });
  python.unpackArchive(source, "gztar", { extractDir: "/orinwon" });
  python.registerJsModule("pglite_bridge", { send: (message: Uint8Array) => db.execProtocolRawSync(message) });
  python.runPython('import sys; sys.path[:0] = ["/orinwon", "/orinwon/demo/driver"]');
  // Dates and times are the visitor's own, as they are on a computer that runs OrinWon.
  await db.query("SELECT set_config('TimeZone', $1, false)", [Intl.DateTimeFormat().resolvedOptions().timeZone]);
  return python;
}
