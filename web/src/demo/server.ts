// The page's side of the server in worker.ts. `ask` takes the place of the browser's fetch.
import type { FromServer, ToServer } from "./messages";

export type State = { at: "starting"; stage: string } | { at: "ready"; kept: boolean } | { at: "failed"; reason: string };

let state: State = { at: "starting", stage: "Downloading" };
const listeners = new Set<() => void>();
const waiting = new Map<number, { resolve: (response: Response) => void; reject: (reason: unknown) => void }>();
let latest = 0;
let gone = () => {};

const worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
const tell = (message: ToServer, move: Transferable[] = []) => worker.postMessage(message, move);
worker.onmessage = ({ data }: MessageEvent<FromServer>) => {
  if (data.kind === "answer") {
    const body = data.status === 204 ? null : data.body;
    waiting.get(data.id)?.resolve(new Response(body, { status: data.status, headers: data.headers }));
    waiting.delete(data.id);
  } else if (data.kind === "gone") gone();
  else if (data.kind === "stage") show({ at: "starting", stage: data.stage });
  else if (data.kind === "ready") show({ at: "ready", kept: data.kept });
  else stop(data.reason);
};
worker.onerror = (event) => stop(event.message || "The demo's files couldn't be loaded.");
tell({ kind: "start", runtime: new URL("runtime/", document.baseURI).href });

function show(next: State): void {
  state = next;
  for (const listener of listeners) listener();
}

function stop(reason: string): void {
  for (const { reject } of waiting.values()) reject(new Error(reason));
  waiting.clear();
  show({ at: "failed", reason });
}

export const watch = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
export const current = () => state;

export async function ask(path: string, options: RequestInit = {}): Promise<Response> {
  // Lets the browser turn whatever is sent into bytes.
  const body = await new Response(options.body).arrayBuffer();
  const { signal } = options;
  signal?.throwIfAborted();
  const id = ++latest;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    signal?.addEventListener("abort", () => {
      if (!waiting.delete(id)) return;
      tell({ kind: "cancel", id });
      reject(signal.reason);
    });
    const headers = Object.fromEntries(new Headers(options.headers));
    tell({ kind: "ask", id, method: options.method ?? "GET", path, headers, body }, [body]);
  });
}

/** Throws the visitor's copy away and starts with a new one. */
export async function startOver(): Promise<void> {
  await new Promise<void>((resolve) => {
    gone = resolve;
    tell({ kind: "reset" });
  });
  window.location.hash = "";
  window.location.reload();
}

/** Saves a file that the server makes, or opens it in `tab`. */
export async function download(path: string, tab?: Window | null): Promise<void> {
  const response = await ask(path);
  if (!response.ok) {
    const { detail } = (await response.json().catch(() => ({}))) as { detail?: unknown };
    throw new Error(typeof detail === "string" ? detail : "The file couldn't be made.");
  }
  const address = URL.createObjectURL(await response.blob());
  if (tab) {
    tab.location.href = address;
    return;
  }
  const link = document.createElement("a");
  link.href = address;
  const about = response.headers.get("Content-Disposition") ?? "";
  // The first has the whole name. The second is for old browsers, without accents.
  const name = /filename\*=UTF-8''([^;]+)/i.exec(about)?.[1];
  link.download = name ? decodeURIComponent(name) : (/filename="([^"]+)"/.exec(about)?.[1] ?? "");
  link.click();
  setTimeout(() => URL.revokeObjectURL(address), 60_000);
}

// Links to files lead to the server, which the browser itself can't reach.
document.addEventListener("click", (event) => {
  const link = (event.target as Element).closest?.<HTMLAnchorElement>('a[href^="/api/"]');
  if (!link) return;
  event.preventDefault();
  // Opened right away, because browsers block a tab that comes later.
  const tab = link.target === "_blank" ? window.open("", "_blank") : null;
  download(link.getAttribute("href")!, tab).catch((error: Error) => {
    tab?.close();
    window.alert(error.message);
  });
});
