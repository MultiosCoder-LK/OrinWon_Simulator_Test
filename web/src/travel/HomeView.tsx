import { ClipboardCheck, Plane, Receipt, ReceiptText } from "lucide-react";
import { useState } from "react";
import { explain } from "../api";
import { dollars } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { useLoaded } from "../useLoaded";
import { dates, Go, Status, useTravel } from "./context";
import { ExpenseDialog } from "./ExpenseDialog";
import { FormDialog } from "./FormsView";
import type { Expense, FormRow } from "./types";

interface Home {
  reports: FormRow[];
  trips: FormRow[];
  expenses: Expense[];
  approvals: FormRow[];
}

/** What someone usually comes for, and what waits for them. */
export function HomeView() {
  const { path, basics, revision } = useTravel();
  const { data, error } = useLoaded<Home>(`${path}/home`, revision);
  const [open, setOpen] = useState<"" | "trip" | "report" | "expense" | Expense>("");
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const mayAdd = basics.me !== null || basics.employees.length > 0;
  const owed = data.reports.filter((row) => row.status === "to_pay").reduce((sum, row) => sum + row.owed, 0);
  return (
    <>
      <div className="travel-starts">
        {mayAdd && (
          <>
            <button type="button" onClick={() => setOpen("trip")}>
              <Plane size={26} strokeWidth={1.6} aria-hidden />
              <strong>Plan a trip</strong>
              <span>What it will cost, with the quotes</span>
            </button>
            {basics.me !== null && (
              <button type="button" onClick={() => setOpen("expense")}>
                <Receipt size={26} strokeWidth={1.6} aria-hidden />
                <strong>Add an expense</strong>
                <span>With a photo of the receipt</span>
              </button>
            )}
            <button type="button" onClick={() => setOpen("report")}>
              <ReceiptText size={26} strokeWidth={1.6} aria-hidden />
              <strong>New expense report</strong>
              <span>To be paid back</span>
            </button>
          </>
        )}
        <Go view="approvals">
          <ClipboardCheck size={26} strokeWidth={1.6} aria-hidden />
          <strong>
            Approvals <span className={data.approvals.length ? "travel-count" : "travel-count travel-none"}>{data.approvals.length}</span>
          </strong>
          <span>{data.approvals.length ? "Waiting for you" : "Nothing waits for you"}</span>
        </Go>
      </div>
      <div className="sides">
        <section className="plan-card">
          <h3>Your expense reports</h3>
          {owed > 0 && <p className="hint">{dollars(owed)} approved and on its way to you.</p>}
          <Rows rows={data.reports} none="No open reports." />
        </section>
        <section className="plan-card">
          <h3>Your trips</h3>
          <Rows rows={data.trips} none="No trips yet." />
        </section>
        <section className="plan-card travel-wide">
          <h3>Expenses that aren't on a report yet</h3>
          {data.expenses.length === 0 && <p className="hint">None. New ones wait here.</p>}
          <ul className="travel-rows">
            {data.expenses.map((row) => (
              <li key={row.id}>
                <div>
                  <button type="button" className="text-button" onClick={() => setOpen(row)}>
                    {row.merchant || row.category}
                  </button>
                  <span className="hint">
                    {showDay(row.day)}, {row.category}
                  </span>
                </div>
                <strong>{dollars(row.amount)}</strong>
              </li>
            ))}
          </ul>
        </section>
      </div>
      {(open === "trip" || open === "report") && <FormDialog kind={open} onClose={() => setOpen("")} />}
      {open === "expense" && <ExpenseDialog onClose={() => setOpen("")} />}
      {typeof open === "object" && <ExpenseDialog expense={open} onClose={() => setOpen("")} />}
    </>
  );
}

function Rows({ rows, none }: { rows: FormRow[]; none: string }) {
  if (rows.length === 0) return <p className="hint">{none}</p>;
  return (
    <ul className="travel-rows">
      {rows.map((row) => (
        <li key={row.id}>
          <div>
            <Go view="form" params={{ id: row.id }}>
              {row.title}
            </Go>
            <span className="hint">{[row.name, dates(row)].filter(Boolean).join(", ")}</span>
          </div>
          <div className="travel-end">
            <strong>{dollars(row.total)}</strong>
            <Status of={row.status} />
          </div>
        </li>
      ))}
    </ul>
  );
}
