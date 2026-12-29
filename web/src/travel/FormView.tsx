import { Check as CheckMark } from "lucide-react";
import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { dollars } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Lines, stamp } from "../payroll/Parts";
import { Link } from "react-router";
import { placesOf, to } from "../ledger/context";
import { useRights } from "../rights";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { dates, Go, Status, useTravel } from "./context";
import { CostDialog } from "./CostDialog";
import { ExpenseDialog } from "./ExpenseDialog";
import { RowNotes } from "./Files";
import { FormDialog } from "./FormsView";
import type { Cost, Expense, FormDetail } from "./types";

type Asking = "" | "edit" | "delete" | "back" | "undo" | "report" | "expense" | "waiting" | "cost";

/** One trip or expense report, from the first draft until it is paid. */
export function FormView({ id }: { id: string }) {
  const { path, revision, reload } = useTravel();
  const { data: form, error } = useLoaded<FormDetail>(`${path}/forms/${id}`, revision);
  const [asking, setAsking] = useState<Asking>("");
  const view = useView();
  const { busy, error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!form) return null;
  const isReport = form.kind === "report";
  const what = isReport ? "report" : "trip";
  const act = (action: string, body = {}) => submit(() => post(`${path}/forms/${id}/${action}`, body).then(reload));
  const facts: [string, React.ReactNode][] = [
    ["Employee", form.employee],
    ["Dates", dates(form)],
    ["Business purpose", form.purpose],
    [isReport ? "Total" : "Expected cost", dollars(form.total)],
    ["To be paid back", isReport && form.total !== form.owed ? dollars(form.owed) : ""],
    ["Bill", form.posted.bill && <Booked entry={form.posted.bill} />],
    ["Paid by the company", form.posted.entry && <Booked entry={form.posted.entry} />],
    [
      isReport ? "Trip" : "Expense report",
      form.related.length > 0 &&
        form.related.map((row) => (
          <Go key={row.id} view="form" params={{ id: row.id }}>
            {row.name} {row.title}, {dollars(row.total)}
          </Go>
        )),
    ],
  ];
  return (
    <div className="record">
      <header className="view-head">
        <div>
          <p className="hint">{form.name}</p>
          <h2>
            {form.title} <Status of={form.status} />
          </h2>
        </div>
        <div className="view-actions">
          {form.can_edit && (
            <>
              <button type="button" className="button button-quiet" onClick={() => setAsking("delete")}>
                Delete
              </button>
              <button type="button" className="button button-quiet" onClick={() => setAsking("edit")}>
                Change details
              </button>
              <button type="button" className="button" disabled={busy} onClick={() => act("submit")}>
                Submit for approval
              </button>
            </>
          )}
          {form.can_take_back && (
            <button type="button" className="button button-quiet" disabled={busy} onClick={() => act("take-back")}>
              Take back
            </button>
          )}
          {form.can_report && (
            <button type="button" className="button button-quiet" onClick={() => setAsking("report")}>
              Start its expense report
            </button>
          )}
          {form.can_undo && (
            <button type="button" className="button button-quiet" onClick={() => setAsking("undo")}>
              Undo approval
            </button>
          )}
        </div>
      </header>
      <p className="error" role="alert">
        {problem}
      </p>
      <Progress form={form} />
      {form.can_decide && (
        <section className="scenario-bar">
          <p>
            <strong>Your decision.</strong> {form.employee} asks for {dollars(form.total)}
            {isReport ? "." : " for this trip."}
          </p>
          <button type="button" className="button button-quiet" onClick={() => setAsking("back")}>
            Send back
          </button>
          <button type="button" className="button" disabled={busy} onClick={() => act("decide", { version: form.version })}>
            Approve
          </button>
        </section>
      )}
      <section className="plan-card">
        <dl className="facts">
          {facts.map(
            ([name, value]) =>
              value && (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{value}</dd>
                </div>
              ),
          )}
        </dl>
      </section>
      {isReport ? <Expenses form={form} onAsk={setAsking} /> : <Costs form={form} onAsk={setAsking} />}
      <section className="plan-card">
        <h3>History</h3>
        <ol className="travel-history">
          {form.steps.map((step, index) => (
            <li key={index}>
              <span>
                <strong>{step.action}</strong>
                {step.stage && ` as ${step.stage === "manager" ? "manager" : "Accounts Payable"}`} by {step.who}
              </span>
              <span className="hint">{stamp(step.at)}</span>
              {step.note && <span className="travel-note">{step.note}</span>}
            </li>
          ))}
        </ol>
      </section>
      {asking === "edit" && (
        <FormDialog
          kind={form.kind}
          start={{ id: form.id, title: form.title, purpose: form.purpose, starts: form.starts ?? "", ends: form.ends ?? "" }}
          onClose={() => setAsking("")}
        />
      )}
      {asking === "report" && (
        <FormDialog
          kind="report"
          start={{ title: form.title, purpose: form.purpose, starts: form.starts ?? "", ends: form.ends ?? "", trip: form.id }}
          onClose={() => setAsking("")}
        />
      )}
      {asking === "delete" && (
        <Dialog
          title={`Delete this ${what}?`}
          action="Delete"
          onSubmit={() =>
            post(`${path}/forms/${id}/delete`).then(() => {
              view.go(isReport ? "reports" : "trips", undefined, true);
              reload();
            })
          }
          onClose={() => setAsking("")}
        >
          <p>{isReport ? "Its expenses and receipts stay, and wait on your home page for another report." : "Its costs and quotes are deleted with it."}</p>
        </Dialog>
      )}
      {(asking === "back" || asking === "undo") && (
        <NoteDialog
          title={asking === "back" ? "Send it back" : "Undo the approval"}
          action={asking === "back" ? "Send back" : "Undo"}
          label={asking === "back" ? "What has to change?" : "Why?"}
          hint={asking === "undo" ? "Its bill and entry in accounting are voided, and it waits for Accounts Payable again." : ""}
          onSubmit={(note) =>
            post(`${path}/forms/${id}/${asking === "back" ? "decide" : "undo"}`, { version: form.version, approve: false, note }).then(reload)
          }
          onClose={() => setAsking("")}
        />
      )}
      {asking === "expense" && <ExpenseDialog form={form.id} onClose={() => setAsking("")} />}
      {asking === "waiting" && <WaitingDialog form={form} onClose={() => setAsking("")} />}
      {asking === "cost" && <CostDialog trip={form.id} onClose={() => setAsking("")} />}
    </div>
  );
}

function Booked({ entry }: { entry: { id: number; kind: string; label: string; total: number; left?: number } }) {
  const { may } = useRights();
  const text = `${entry.label}, ${dollars(entry.total)}`;
  const left = entry.left === undefined ? "" : entry.left > 0 ? `, ${dollars(entry.left)} left to pay` : ", paid";
  if (!may("read", ...placesOf("transaction", entry.kind))) return <>{text + left}</>;
  return (
    <>
      <Link to={`/accounting/accounting-system${to("transaction", { id: entry.id })}`}>{text}</Link>
      {left}
    </>
  );
}

/** Where it is on its way: submitted, the manager, Accounts Payable, and for a report paid. */
function Progress({ form }: { form: FormDetail }) {
  const isReport = form.kind === "report";
  const names = ["Submitted", form.manager ? `Manager, ${form.manager}` : "Manager", "Accounts Payable", ...(isReport ? ["Paid"] : [])];
  const done = { draft: 0, returned: 0, manager: 1, payable: 2, approved: 3 }[form.raw_status] + Number(form.status === "paid");
  return (
    <div>
      <ol className="travel-progress">
        {names.map((name, index) => (
          <li key={name} className={index < done ? "done" : index === done && done > 0 ? "now" : undefined}>
            <span aria-hidden>{index < done ? <CheckMark size={15} strokeWidth={3} /> : index + 1}</span>
            {name}
            <span className="visually-hidden">{index < done ? ", done" : ""}</span>
          </li>
        ))}
      </ol>
      {form.waits_for && <p className="hint">Waits for {form.waits_for}.</p>}
      {form.raw_status === "returned" && <p className="worse">Sent back: {[...form.steps].reverse().find((step) => step.action === "Sent back")?.note}</p>}
    </div>
  );
}

function NoteDialog({
  title,
  action,
  label,
  hint,
  onSubmit,
  onClose,
}: {
  title: string;
  action: string;
  label: string;
  hint: string;
  onSubmit: (note: string) => Promise<unknown>;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  return (
    <Dialog title={title} action={action} ready={note.trim() !== ""} onSubmit={() => onSubmit(note)} onClose={onClose}>
      <Lines label={label} value={note} onChange={setNote} />
      {hint && <p className="hint">{hint}</p>}
    </Dialog>
  );
}

// Reports

const PAID_BY = { employee: "Own money", card: "Company card" };

function Expenses({ form, onAsk }: { form: FormDetail; onAsk: (what: Asking) => void }) {
  const { path, reload } = useTravel();
  const [open, setOpen] = useState<Expense>();
  const { busy, error, submit } = useSubmit();
  const take = (id: number) => submit(() => post(`${path}/expenses-move`, { expenses: [id], form: null }).then(reload));
  const remove = (id: number) => submit(() => post(`${path}/expenses/${id}/delete`).then(reload));
  return (
    <section className="plan-card">
      <div className="view-head">
        <h3>Expenses</h3>
        {form.can_edit && (
          <div className="view-actions">
            {form.mine && (
              <button type="button" className="button button-quiet" onClick={() => onAsk("waiting")}>
                Add waiting ones
              </button>
            )}
            <button type="button" className="button" onClick={() => onAsk("expense")}>
              Add an expense
            </button>
          </div>
        )}
      </div>
      <p className="error" role="alert">
        {error}
      </p>
      {form.expenses.length === 0 && <p className="hint">Nothing yet. Add what you spent, with a photo of each receipt.</p>}
      <ul className="travel-rows">
        {form.expenses.map((row) => (
          <li key={row.id}>
            <div>
              <strong>{row.merchant || row.category}</strong>
              <span className="hint">
                {[
                  showDay(row.day), row.category, row.city, row.miles && `${row.miles} miles`,
                  row.foreign_amount && `${row.foreign_amount.toFixed(2)} ${row.currency} at ${row.exchange}`, PAID_BY[row.paid_by],
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
              {row.note && <span>{row.note}</span>}
              <RowNotes files={row.receipts} stops={row.stops} warnings={row.warnings} />
              {form.can_edit && (
                <span className="item-actions">
                  <button type="button" className="text-button" onClick={() => setOpen(row)}>
                    Change
                  </button>
                  <button type="button" className="text-button" disabled={busy} onClick={() => take(row.id)}>
                    Take off the report
                  </button>
                  <button type="button" className="text-button" disabled={busy} onClick={() => remove(row.id)}>
                    Delete
                  </button>
                </span>
              )}
            </div>
            <strong className="travel-end">{dollars(row.amount)}</strong>
          </li>
        ))}
      </ul>
      {open && <ExpenseDialog expense={open} form={form.id} onClose={() => setOpen(undefined)} />}
    </section>
  );
}

function WaitingDialog({ form, onClose }: { form: FormDetail; onClose: () => void }) {
  const { path, revision, reload } = useTravel();
  const { data } = useLoaded<{ expenses: Expense[] }>(`${path}/home`, revision);
  const [left, setLeft] = useState<number[]>([]);
  if (!data) return null;
  const chosen = data.expenses.map((row) => row.id).filter((id) => !left.includes(id));
  return (
    <Dialog
      title="Add waiting expenses"
      action={`Add ${chosen.length}`}
      ready={chosen.length > 0}
      onSubmit={() => post(`${path}/expenses-move`, { expenses: chosen, form: form.id }).then(reload)}
      onClose={onClose}
    >
      {data.expenses.length === 0 && <p>None are waiting.</p>}
      {data.expenses.map((row) => (
        <label key={row.id} className="check">
          <input
            type="checkbox"
            checked={!left.includes(row.id)}
            onChange={(event) => setLeft(event.target.checked ? left.filter((id) => id !== row.id) : [...left, row.id])}
          />
          {showDay(row.day)}, {row.merchant || row.category}, {dollars(row.amount)}
        </label>
      ))}
    </Dialog>
  );
}

// Trips

function Costs({ form, onAsk }: { form: FormDetail; onAsk: (what: Asking) => void }) {
  const { path, reload } = useTravel();
  const [open, setOpen] = useState<Cost>();
  const { busy, error, submit } = useSubmit();
  return (
    <section className="plan-card">
      <div className="view-head">
        <h3>What it will cost</h3>
        {form.can_edit && (
          <div className="view-actions">
            <button type="button" className="button" onClick={() => onAsk("cost")}>
              Add a cost
            </button>
          </div>
        )}
      </div>
      <p className="error" role="alert">
        {error}
      </p>
      {form.costs.length === 0 && <p className="hint">Nothing yet. Add the flight, the hotel and so on, and upload the quote for each.</p>}
      <ul className="travel-rows">
        {form.costs.map((row) => (
          <li key={row.id}>
            <div>
              <strong>{row.category}</strong>
              {row.vendor && <span className="hint">{row.vendor}</span>}
              {row.note && <span>{row.note}</span>}
              <RowNotes files={row.quotes} stops={row.stops} warnings={row.warnings} />
              {form.can_edit && (
                <span className="item-actions">
                  <button type="button" className="text-button" onClick={() => setOpen(row)}>
                    Change
                  </button>
                  <button
                    type="button"
                    className="text-button"
                    disabled={busy}
                    onClick={() => submit(() => post(`${path}/costs/${row.id}/delete`).then(reload))}
                  >
                    Delete
                  </button>
                </span>
              )}
            </div>
            <strong className="travel-end">{dollars(row.amount)}</strong>
          </li>
        ))}
      </ul>
      {open && <CostDialog trip={form.id} cost={open} onClose={() => setOpen(undefined)} />}
    </section>
  );
}
