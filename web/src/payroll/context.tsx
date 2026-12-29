import { createContext, use, type ReactNode } from "react";
import { Link } from "react-router";
import { placesOf as booksOf, to } from "../ledger/context";
import { useRights } from "../rights";
import type { Basics, Tool } from "./types";

export interface Pay {
  tool: Tool;
  path: string;
  basics: Basics;
  /** Goes up after every change, so that what is on screen loads again. */
  revision: number;
  reload: () => void;
}

export const PayContext = createContext<Pay | null>(null);

export function usePay(): Pay {
  return use(PayContext)!;
}

type Params = Record<string, string | number | null | undefined>;

const PLACES: Record<Tool, string> = { time: "/payroll/timekeeping", payroll: "/payroll/payroll", people: "/hr/populus" };

/** The tab that each view belongs to, where it has another name. */
const AREAS: Record<Tool, Record<string, string>> = {
  time: { home: "timecards", card: "timecards", "leave-person": "leave", employee: "employees", period: "periods" },
  payroll: { home: "runs", run: "runs", employee: "employees", return: "quarters", w2: "w2s", period: "periods" },
  people: { home: "people", person: "people", hire: "people", chart: "people" },
};

export function placeOf(tool: Tool, view: string): string {
  return `${PLACES[tool].slice(1)}/${AREAS[tool][view || "home"] ?? view}`;
}

/** Whether a link to this view leads anywhere. Someone's own time, pay and record are always there with "own". */
function useOpens(): (tool: Tool, view: string) => boolean {
  const { may, level } = useRights();
  return (tool, view) => {
    const page = PLACES[tool].slice(1);
    if (view === "statement" || view === "w2" || !view || view === "home") return level(page) !== "none" || may("read", placeOf(tool, view));
    return may(view === "hire" ? "full" : "read", placeOf(tool, view));
  };
}

/** A link to another view, of this tool or another one. */
export function Go({
  view,
  params,
  tool,
  className,
  children,
}: {
  view: string;
  params?: Params;
  tool?: Tool;
  className?: string;
  children: ReactNode;
}) {
  const here = usePay().tool;
  if (!useOpens()(tool ?? here, view)) return className ? null : <span>{children}</span>;
  return (
    <Link to={`${tool ? PLACES[tool] : ""}${to(view, params)}`} className={className}>
      {children}
    </Link>
  );
}

/** A link to something in the accounting system. */
export function Book({ view, params, children }: { view: string; params?: Params; children: ReactNode }) {
  const { may } = useRights();
  if (!may("read", ...booksOf(view, params?.kind))) return <span>{children}</span>;
  return <Link to={`/accounting/accounting-system${to(view, params)}`}>{children}</Link>;
}
