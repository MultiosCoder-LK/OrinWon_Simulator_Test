import { createContext, use, type ReactNode } from "react";
import { Link } from "react-router";
import { to } from "../ledger/context";
import { showDay } from "../ledger/days";
import type { Basics, FormRow, FormStatus } from "./types";

export interface Travel {
  path: string;
  basics: Basics;
  /** Goes up after every change, so that what is on screen loads again. */
  revision: number;
  reload: () => void;
}

export const TravelContext = createContext<Travel | null>(null);

export function useTravel(): Travel {
  return use(TravelContext)!;
}

export function placeOf(area: string): string {
  return `travel/travel-expense/${area}`;
}

export function Go({
  view,
  params,
  className,
  children,
}: {
  view: string;
  params?: Record<string, string | number | null | undefined>;
  className?: string;
  children: ReactNode;
}) {
  return (
    <Link to={to(view, params)} className={className}>
      {children}
    </Link>
  );
}

const STATUSES: Record<FormStatus, string> = {
  draft: "Draft",
  returned: "Sent back",
  manager: "With manager",
  payable: "With Accounts Payable",
  approved: "Approved",
  to_pay: "Approved, to be paid",
  paid: "Paid",
};

export function Status({ of }: { of: FormStatus }) {
  return <span className={`pill travel-${of}`}>{STATUSES[of]}</span>;
}

export function dates(row: { starts: string | null; ends: string | null }): string {
  if (!row.starts) return "";
  if (!row.ends || row.ends === row.starts) return showDay(row.starts);
  return `${showDay(row.starts).replace(row.starts.slice(0, 4) === row.ends.slice(0, 4) ? /, \d+$/ : /$^/, "")} – ${showDay(row.ends)}`;
}

/** Trips or reports as a table. */
export function FormTable({ rows, withEmployee }: { rows: FormRow[]; withEmployee?: boolean }) {
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">Number</th>
            <th scope="col">Name</th>
            {withEmployee && <th scope="col">Employee</th>}
            <th scope="col">Dates</th>
            <th scope="col">Status</th>
            <th scope="col" className="number">
              Total
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>
                <Go view="form" params={{ id: row.id }}>
                  {row.name}
                </Go>
              </td>
              <td className="wrap">{row.title}</td>
              {withEmployee && <td>{row.employee}</td>}
              <td>{dates(row)}</td>
              <td>
                <Status of={row.status} />
              </td>
              <td className="number">{new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(row.total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
