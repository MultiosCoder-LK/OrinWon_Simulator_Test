import { createContext, use, type ReactNode } from "react";
import { Link } from "react-router";
import { to } from "../ledger/context";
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
  return (
    <Link to={`${tool ? PLACES[tool] : ""}${to(view, params)}`} className={className}>
      {children}
    </Link>
  );
}

/** A link to something in the accounting system. */
export function Book({ view, params, children }: { view: string; params?: Params; children: ReactNode }) {
  return <Link to={`/accounting/accounting-system${to(view, params)}`}>{children}</Link>;
}
