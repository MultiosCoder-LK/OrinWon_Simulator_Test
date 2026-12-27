import { createContext, use, useEffect, type MouseEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import type { Basics } from "./types";

export interface Ledger {
  path: string;
  basics: Basics;
  /** Goes up after every change, so that what is on screen loads again. */
  revision: number;
  reload: () => void;
  /** Whether a form on screen has something typed that isn't saved. */
  unsaved: { current: boolean };
}

export const LedgerContext = createContext<Ledger | null>(null);

export function useLedger(): Ledger {
  return use(LedgerContext)!;
}

type Params = Record<string, string | number | null | undefined>;

/** The address of a view. Everything on screen is in the address, so Back and links work. */
export function to(view: string, params: Params = {}): string {
  const search = new URLSearchParams({ view });
  for (const [name, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(name, String(value));
  }
  return `?${search}`;
}

/** Asks before leaving a form with something that isn't saved. */
export function mayLeave(unsaved: Ledger["unsaved"]): boolean {
  return !unsaved.current || window.confirm("What you typed isn't saved. Leave anyway?");
}

/** A link to another view, which asks first when something isn't saved. */
export function Go({
  view,
  params,
  className,
  onClick,
  children,
}: {
  view: string;
  params?: Params;
  className?: string;
  onClick?: () => void;
  children: ReactNode;
}) {
  const { unsaved } = useLedger();
  function follow(event: MouseEvent) {
    const elsewhere = event.metaKey || event.ctrlKey || event.shiftKey;
    if (!elsewhere && !mayLeave(unsaved)) return event.preventDefault();
    onClick?.();
  }
  return (
    <Link to={to(view, params)} className={className} onClick={follow}>
      {children}
    </Link>
  );
}

/** Marks a form as having something to lose while `dirty`. */
export function useUnsaved(dirty: boolean): void {
  const { unsaved } = useLedger();
  useEffect(() => {
    unsaved.current = dirty;
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => {
      unsaved.current = false;
      window.removeEventListener("beforeunload", warn);
    };
  }, [dirty, unsaved]);
}

/** Reads the address, changes parts of it, and goes to other views. */
export function useView() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  return {
    get: (name: string) => params.get(name) ?? "",
    /** Changes what this view shows, without a step for Back. */
    set: (changes: Params) =>
      setParams(
        (before) => {
          const after = new URLSearchParams(before);
          for (const [name, value] of Object.entries(changes)) {
            if (value === null || value === undefined || value === "") after.delete(name);
            else after.set(name, String(value));
          }
          return after;
        },
        { replace: true },
      ),
    go: (view: string, next?: Params, replace = false) => void navigate(to(view, next), { replace }),
  };
}
