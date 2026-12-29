// OrinWon's server and database, running beside the page in the visitor's browser.
import { PGlite } from "@electric-sql/pglite";
import type { loadPyodide } from "pyodide";
import type { PyProxy } from "pyodide/ffi";
import type { FromServer, Question, ToServer } from "./messages";
import { startPython } from "./python";

/** What a worker has instead of a window. TypeScript knows only one of the two in a project. */
const scope = self as unknown as {
  postMessage: (message: FromServer, move: Transferable[]) => void;
  onmessage: (event: MessageEvent<ToServer>) => void;
};
const say = (message: FromServer, move: Transferable[] = []) => scope.postMessage(message, move);

const PREFIX = "orinwon-demo-";
/** The example is dated around the day it was made, so an old copy makes way for a new one. */
const KEEP_DAYS = 7;

let db: PGlite;
let answer: PyProxy & ((question: PyProxy, body: Uint8Array) => Promise<PyProxy>);
let toPython: (value: unknown) => PyProxy;
/** Where the copy is kept, or empty when it lasts only as long as the page. */
let kept = "";
const cancelled = new Set<number>();

// Everything happens one after the other, because Python and the database do one thing at a time.
let line: Promise<unknown> = Promise.resolve();
scope.onmessage = ({ data }: MessageEvent<ToServer>) => {
  if (data.kind === "cancel") cancelled.add(data.id);
  else if (data.kind === "start") line = line.then(() => start(data.runtime)).catch(fail);
  else if (data.kind === "reset") line = line.then(reset).catch(fail);
  else line = line.then(() => handle(data)).catch(fail);
};

function fail(error: unknown): void {
  console.error(error);
  say({ kind: "failed", reason: error instanceof Error ? error.message.trim().split("\n").at(-1)! : String(error) });
}

async function start(runtime: string): Promise<void> {
  say({ kind: "stage", stage: "Downloading" });
  const get = async (name: string) => {
    // Asks each time whether there is a newer version, so that the parts always belong together.
    const response = await fetch(runtime + name, { cache: "no-cache" });
    if (!response.ok) throw new Error(`${name} couldn't be downloaded.`);
    return response.arrayBuffer();
  };
  const [{ loadPyodide: load }, source] = await Promise.all([
    import(/* @vite-ignore */ `${runtime}pyodide.mjs`) as Promise<{ loadPyodide: typeof loadPyodide }>,
    get("orinwon.tgz"),
  ]);
  db = await openDatabase(source);
  const python = await startPython({ load, runtime, source, db });
  say({ kind: "stage", stage: "Starting" });
  // The website has the shared tax data file too, next to the page.
  python.globals.set("tax_data", new URL("../tax-data.json", runtime).href);
  answer = await python.runPythonAsync(`
from demo.server import start
from pyodide.ffi import to_js
demo = await start(tax_data)

async def answer(question, body):
    found = await demo.answer(question["method"], question["path"], question["headers"], body.to_bytes())
    return to_js([found.status, found.headers, found.body])
answer`);
  toPython = (value) => python.toPy(value) as PyProxy;
  if (kept) await db.syncToFs();
  say({ kind: "ready", kept: Boolean(kept) });
}

/** The visitor's own copy, or one in memory when the browser keeps nothing or another tab has it open. */
async function openDatabase(source: ArrayBuffer): Promise<PGlite> {
  try {
    if (!(await claim())) return await PGlite.create();
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", source)).slice(0, 6);
    const name = PREFIX + Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("");
    await forget((other) => !other.endsWith(name));
    let found = await PGlite.create(`idb://${name}`);
    if (await isOld(found)) {
      await found.close();
      await forget();
      found = await PGlite.create(`idb://${name}`);
    }
    kept = name;
    return found;
  } catch (error) {
    console.warn("This browser can't keep the demo's data.", error);
    return PGlite.create();
  }
}

/** Two tabs writing the same files would break them, so only one gets to. */
function claim(): Promise<boolean> {
  return new Promise((resolve) => {
    // The tab's previous page can take a moment to let go after a reload.
    const signal = AbortSignal.timeout(3000);
    navigator.locks
      .request("orinwon-demo", { signal }, () => {
        resolve(true);
        return new Promise(() => {});
      })
      .catch(() => resolve(false));
  });
}

async function isOld(found: PGlite): Promise<boolean> {
  const { rows } = await found.query<{ made: boolean }>("SELECT to_regclass('demo_ready') IS NOT NULL AS made");
  if (!rows[0]?.made) {
    // New, or its page was closed before the example was complete.
    const tables = await found.query("SELECT 1 FROM pg_tables WHERE schemaname = 'public' LIMIT 1");
    return tables.rows.length > 0;
  }
  const { rows: fresh } = await found.query(`SELECT 1 FROM demo_ready WHERE at > now() - interval '${KEEP_DAYS} days'`);
  return fresh.length === 0;
}

async function forget(which: (name: string) => boolean = () => true): Promise<void> {
  for (const { name } of await indexedDB.databases()) {
    if (!name?.includes(PREFIX) || !which(name)) continue;
    await new Promise<void>((resolve, reject) => {
      const request = indexedDB.deleteDatabase(name);
      request.onsuccess = () => resolve();
      request.onerror = () => reject(request.error);
    });
  }
}

async function reset(): Promise<void> {
  if (kept) {
    await db.close();
    await forget();
  }
  say({ kind: "gone" });
}

async function handle({ id, method, path, headers, body }: Question): Promise<void> {
  if (cancelled.delete(id)) return;
  const question = toPython({ method, path, headers });
  const found = await answer(question, new Uint8Array(body));
  question.destroy();
  const [status, given, content] = found as unknown as [number, [string, string][], Uint8Array<ArrayBuffer>];
  say({ kind: "answer", id, status, headers: given, body: content.buffer }, [content.buffer]);
  cancelled.delete(id);
  // Kept before the next request, so that what is stored is always whole.
  if (kept && method !== "GET") await db.syncToFs();
}
