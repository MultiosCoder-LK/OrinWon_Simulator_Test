import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { dollars, plain } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { Check, Field, Pick } from "../payroll/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { useTravel } from "./context";
import type { Setup } from "./types";

export function SetupView() {
  const { path, revision } = useTravel();
  const { data, error } = useLoaded<Setup>(`${path}/setup`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head title="Setup" detail="The rules for trips and expenses, and the accounts they go to." />
      <Rules key={revision} setup={data} />
      <Categories setup={data} />
      <Mileage setup={data} />
    </>
  );
}

function Rules({ setup }: { setup: Setup }) {
  const { path, reload } = useTravel();
  const { settings } = setup;
  const [typed, setTyped] = useState({
    receipt_from: plain(settings.receipt_from) || "0",
    late_days: String(settings.late_days),
    quote_from: plain(settings.quote_from) || "0",
    card_account_id: String(settings.card_account_id ?? ""),
  });
  const [saved, setSaved] = useState(false);
  const { busy, error, submit } = useSubmit();
  const change = (changes: Partial<typeof typed>) => (setSaved(false), setTyped((before) => ({ ...before, ...changes })));
  const accounts = (
    <>
      <option value="">Choose an account</option>
      {setup.accounts
        .filter((one) => !one.spending)
        .map((one) => (
          <option key={one.id} value={one.id}>
            {one.label}
          </option>
        ))}
    </>
  );
  return (
    <form
      className="plan-card"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(async () => {
          const body = {
            ...typed, late_days: Number(typed.late_days), card_account_id: Number(typed.card_account_id) || null,
          };
          await post(`${path}/setup/settings`, body);
          setSaved(true);
          reload();
        });
      }}
    >
      <h3>Rules</h3>
      <div className="fields">
        <Field
          label="Receipt needed from"
          inputMode="decimal"
          required
          hint="The IRS asks for one from $75."
          value={typed.receipt_from}
          onChange={(receipt_from) => change({ receipt_from })}
        />
        <Field
          label="Mark as late after days"
          type="number"
          min={1}
          required
          hint="The IRS calls 60 days reasonable."
          value={typed.late_days}
          onChange={(late_days) => change({ late_days })}
        />
        <Field
          label="Quote needed from"
          inputMode="decimal"
          required
          hint="For each cost of a trip."
          value={typed.quote_from}
          onChange={(quote_from) => change({ quote_from })}
        />
        <Pick label="Company cards are paid from" value={typed.card_account_id} onChange={(card_account_id) => change({ card_account_id })}>
          {accounts}
        </Pick>
      </div>
      <p className="error" role="alert">
        {error}
      </p>
      <div className="group-actions">
        <button data-writes className="button" disabled={busy}>
          Save
        </button>
        <span className="saved" role="status">
          {saved && "Saved."}
        </span>
      </div>
    </form>
  );
}

function Categories({ setup }: { setup: Setup }) {
  const [open, setOpen] = useState<Setup["categories"][number] | "new">();
  const accounts = new Map(setup.accounts.map((one) => [one.id, one.label]));
  return (
    <section className="plan-card">
      <div className="view-head">
        <h3>Kinds of expenses</h3>
        <button data-writes type="button" className="button button-quiet" onClick={() => setOpen("new")}>
          Add a kind
        </button>
      </div>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col">Account</th>
              <th scope="col" className="number">
                Usual limit
              </th>
              <th scope="col">
                <span className="visually-hidden">Change</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {setup.categories.map((row) => (
              <tr key={row.id} className={row.active ? undefined : "is-inactive"}>
                <td>
                  {row.name}
                  {!row.active && " (inactive)"}
                </td>
                <td>{row.account_id ? accounts.get(row.account_id) : <span className="worse">Choose one</span>}</td>
                <td className="number">{row.most ? dollars(row.most) : ""}</td>
                <td className="number">
                  <button data-writes type="button" className="text-button" onClick={() => setOpen(row)}>
                    Change
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && <CategoryDialog row={open === "new" ? undefined : open} setup={setup} onClose={() => setOpen(undefined)} />}
    </section>
  );
}

function CategoryDialog({ row, setup, onClose }: { row?: Setup["categories"][number]; setup: Setup; onClose: () => void }) {
  const { path, reload } = useTravel();
  const [typed, setTyped] = useState({
    name: row?.name ?? "",
    account_id: String(row?.account_id ?? ""),
    most: plain(row?.most ?? null),
    active: row?.active ?? true,
  });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  return (
    <Dialog
      title={row ? `Change ${row.name}` : "Add a kind of expense"}
      action="Save"
      onSubmit={() =>
        post(`${path}/setup/categories${row ? `/${row.id}` : ""}`, { ...typed, account_id: Number(typed.account_id) || null }).then(reload)
      }
      onClose={onClose}
    >
      <Field label="Name" required maxLength={60} value={typed.name} onChange={(name) => change({ name })} />
      <Pick label="Account" value={typed.account_id} onChange={(account_id) => change({ account_id })}>
        <option value="">Choose an account</option>
        {setup.accounts
          .filter((one) => one.spending)
          .map((one) => (
            <option key={one.id} value={one.id}>
              {one.label}
            </option>
          ))}
      </Pick>
      <Field
        label="Usual limit (optional)"
        inputMode="decimal"
        hint="One expense above it is marked for the approvers."
        value={typed.most}
        onChange={(most) => change({ most })}
      />
      <Check label="Active" checked={typed.active} onChange={(active) => change({ active })} />
    </Dialog>
  );
}

function Mileage({ setup }: { setup: Setup }) {
  const { path, basics, reload } = useTravel();
  const [adding, setAdding] = useState(false);
  const [starts, setStarts] = useState(basics.today);
  const [rate, setRate] = useState("");
  return (
    <section className="plan-card">
      <div className="view-head">
        <div>
          <h3>Dollars for a mile</h3>
          <p className="hint">These are the IRS's business rates. More than that counts as pay.</p>
        </div>
        <button data-writes type="button" className="button button-quiet" onClick={() => setAdding(true)}>
          Add a rate
        </button>
      </div>
      <dl className="facts">
        {setup.mileage.map((row) => (
          <div key={row.starts}>
            <dt>From {showDay(row.starts)}</dt>
            <dd>${row.rate}</dd>
          </div>
        ))}
      </dl>
      {adding && (
        <Dialog
          title="Add a rate"
          action="Save"
          onSubmit={() => post(`${path}/setup/mileage`, { starts, rate }).then(reload)}
          onClose={() => setAdding(false)}
        >
          <Field label="From" type="date" required value={starts} onChange={setStarts} />
          <Field label="Dollars for a mile" inputMode="decimal" required placeholder="0.765" value={rate} onChange={setRate} />
        </Dialog>
      )}
    </section>
  );
}
