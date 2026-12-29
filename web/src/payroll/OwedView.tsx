import { useState } from "react";
import { explain, post } from "../api";
import { amount, dollars, toCents } from "../ledger/amounts";
import { DayInput, Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Book, usePay } from "./context";
import type { Owed } from "./types";

/** Taxes, deductions and contributions that still have to go to someone. */
export function OwedView() {
  const { path, basics, revision, reload } = usePay();
  const { data, error } = useLoaded<Owed[]>(`${path}/owed`, revision);
  const [typed, setTyped] = useState<Record<number, string>>({});
  const [day, setDay] = useState(basics.today);
  const [reference, setReference] = useState("");
  const [posted, setPosted] = useState<number>();
  const { busy, error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const total = Object.values(typed).reduce((sum, text) => sum + toCents(text), 0) / 100;
  return (
    <form
      className="record"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(async () => {
          const made = await post<{ id: number }>(`${path}/owed`, { day, reference, amounts: typed });
          setPosted(made.id);
          setTyped({});
          setReference("");
          reload();
        });
      }}
    >
      <Head
        title="Taxes and deductions to pay"
        detail="What was withheld or added and not paid yet. Recording a payment posts it to the ledger. It doesn't send any money."
      />
      {data.length === 0 ? (
        <p className="empty">Nothing yet. The first finished pay run fills this in.</p>
      ) : (
        <>
          <div className="table-frame list entry-lines">
            <table>
              <thead>
                <tr>
                  <th scope="col">Account</th>
                  <th className="number">To pay</th>
                  <th className="number">Paid now</th>
                  <th scope="col" />
                </tr>
              </thead>
              <tbody>
                {data.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <Book view="register" params={{ account: row.id }}>
                        {row.number} {row.name}
                      </Book>
                    </td>
                    <td className="number">{amount(row.balance)}</td>
                    <td className="number">
                      <input
                        className="input"
                        inputMode="decimal"
                        aria-label={`Paid now for ${row.name}`}
                        disabled={row.balance <= 0}
                        value={typed[row.id] ?? ""}
                        onChange={(event) => setTyped({ ...typed, [row.id]: event.target.value })}
                      />
                    </td>
                    <td>
                      {row.balance > 0 && (
                        <button data-writes
                          type="button"
                          className="text-button"
                          onClick={() => setTyped({ ...typed, [row.id]: row.balance.toFixed(2) })}
                        >
                          All
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                <tr className="total">
                  <td>Total</td>
                  <td className="number">{amount(data.reduce((sum, row) => sum + Math.round(row.balance * 100), 0) / 100)}</td>
                  <td className="number">{amount(total)}</td>
                  <td />
                </tr>
              </tbody>
            </table>
          </div>
          <div className="plan-bar">
            <DayInput label="Paid on" value={day} onChange={setDay} />
            <label className="pick grow">
              <span className="pick-label">Reference</span>
              <input
                className="input"
                maxLength={200}
                placeholder="Confirmation number"
                value={reference}
                onChange={(event) => setReference(event.target.value)}
              />
            </label>
            <button data-writes className="button" disabled={busy || !total || !day}>
              Record {total ? dollars(total) : "payment"}
            </button>
          </div>
        </>
      )}
      <p className="error" role="alert">
        {problem}
      </p>
      {posted && (
        <p className="saved" role="status">
          Recorded.{" "}
          <Book view="transaction" params={{ id: posted }}>
            See the journal entry
          </Book>
        </p>
      )}
    </form>
  );
}
