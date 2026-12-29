import { ask } from "./demo/server";
import type { Level } from "./rights";

export interface User {
  email: string;
  username: string | null;
  is_admin: boolean;
}

export interface Session {
  user: User | null;
  admin_email: string;
  email_ready: boolean;
}

export interface PageCard {
  slug: string;
  name: string;
  summary: string;
  tags: string[];
  ready: boolean;
  /** The name of a screen in ToolPage.tsx, or empty for a page that is a form and a result. */
  screen: string;
  /** What you can do in it, and in each of its tabs. */
  level: Level;
  areas: Record<string, Level>;
}

export interface Section {
  slug: string;
  name: string;
  summary: string;
  icon: string;
  pages: PageCard[];
}

/** One input of a page. Its Python side is a Field in orinwon/pages.py. */
export type PageField = { name: string; label: string; start: string; hint: string } & (
  | { kind: "text" | "day" }
  | { kind: "number"; prefix: string; suffix: string }
  | { kind: "choice"; options: string[] }
);

/** One piece of a page's result. Its Python side is a Block in orinwon/pages.py. */
export type Block =
  | { kind: "text"; text: string }
  | { kind: "figures"; values: { label: string; value: string }[] }
  | { kind: "table"; title: string; columns: string[]; rows: string[][] };

/** The server answered, but with an error. `message` is fit to show. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export const NO_ANSWER = "The demo isn't responding. Reload the page, then try again.";

/** What to tell the person about anything that went wrong. */
export function explain(error: unknown): string {
  return error instanceof ApiError ? error.message : NO_ANSWER;
}

let loggedOut = () => {};

/** Sets what happens when the server says the login has ended. */
export function onLoggedOut(callback: () => void): void {
  loggedOut = callback;
}

export function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return request(path, { signal });
}

export function post<T = void>(path: string, body: unknown = {}, signal?: AbortSignal): Promise<T> {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
}

/** Sends a file as it is. What `about` says goes along as a header, which no log or history keeps like an address. */
export function upload<T>(path: string, file: File, signal?: AbortSignal, about?: object): Promise<T> {
  return request(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/octet-stream",
      ...(about && { "X-Document": encodeURIComponent(JSON.stringify(about)) }),
    },
    body: file,
    signal,
  });
}

async function request<T>(path: string, options: RequestInit): Promise<T> {
  const response = await ask(path, options);
  if (response.status === 204) return undefined as T;
  if (response.ok) return (await response.json()) as T;
  if (response.status === 401) loggedOut();
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown };
  throw new ApiError(response.status, typeof body.detail === "string" ? body.detail : NO_ANSWER);
}
