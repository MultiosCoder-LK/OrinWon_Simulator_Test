import { createContext, use, useEffect, type MouseEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useRights, type Level } from "../rights";
import type { Basics, Kind, PartyKind } from "./types";

export interface Ledger {
  path: string;
  basics: Basics;
  /** Goes up after every change, so that what is on screen loads again. */
  revision: number;
  reload: () => void;
  /** Whether a form on screen has something typed that isn't saved. */
  unsaved: { current: boolean };
}

const HERE = "accounting/accounting-system/";
const BOOKS: Record<Kind, string> = {
  journal: "journals",
  invoice: "invoices",
  payment: "payments",
  bill: "bills",
  bill_payment: "bill-payments",
};
const LISTS: Record<PartyKind, string> = { customer: "customers", vendor: "vendors" };
const ALL_BOOKS = Object.values(BOOKS);
const AREAS: Record<string, string[]> = {
  "": ["home"],
  home: ["home"],
  accounts: ["accounts"],
  types: ["types"],
  register: ["reports", "accounts"],
  "1099s": ["1099s"],
  "1099": ["1099s"],
  reconcile: ["reconcile"],
  reconciliation: ["reconcile"],
  report: ["reports"],
  cash: ["reports"],
  setup: ["setup"],
};

/** The tabs that a view belongs to. Access to one of them opens it. */
export function placesOf(view: string, kind?: unknown): string[] {
  const book = BOOKS[kind as Kind];
  const list = LISTS[kind as PartyKind];
  const areas =
    view === "transactions" || view === "transaction"
      ? book ? [book] : ALL_BOOKS
      : view === "new"
      ? [book ?? "journals"]
      : view === "parties" || view === "party"
      ? list ? [list] : Object.values(LISTS)
      : AREAS[view] ?? AREAS.home!;
  return areas.map((area) => HERE + area);
}

/** Whether you can do this with a kind of transaction, a kind of party or a tab. */
export function useMay(): (level: Level, ...what: string[]) => boolean {
  const { may } = useRights();
  return (level, ...what) => may(level, ...what.map((one) => HERE + (BOOKS[one as Kind] ?? LISTS[one as PartyKind] ?? one)));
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
  const { may } = useRights();
  // Something new needs full access, and a place you can't open is only its name.
  if (view === "new" && !may("full", ...placesOf(view, params?.kind))) return null;
  if (!may("read", ...placesOf(view, params?.kind))) return className ? null : <span>{children}</span>;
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
