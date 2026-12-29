import { useId, useState } from "react";
import { Dialog } from "../budget/Dialog";
import { explain, post } from "../api";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { amount, dollars } from "./amounts";
import { Go, useLedger, useView } from "./context";
import { showDay } from "./days";
import { AccountOptions, Export, Head, PartyOptions } from "./Parts";
import type { OutsideLine, OwnLine, Reconciliation } from "./types";

const cents = (value: number) => Math.round(value * 100);
const total = (lines: { amount: number }[]) => lines.reduce((sum, line) => sum + cents(line.amount), 0);

/** One account next to one statement: what fell off on each side, and what is matched. */
export function ReconciliationView({ id }: { id: string }) {
  const { path, basics, revision, reload } = useLedger();
  const view = useView();
  const base = `${path}/reconciliations/${encodeURIComponent(id)}`;
  const { data, error } = useLoaded<Reconciliation>(base, revision);
  const [asking, setAsking] = useState<"closing" | "delete" | "reopen">();
  const [note, setNote] = useState("");
  const { busy, error: refused, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;

  const isMatched = view.get("tab") === "matched";
  const fellOff = data.only_in_ledger.length + data.only_on_statement.length;
  const run = (action: string, body: unknown = {}) => {
    setNote("");
    return submit(() => post(`${base}/${action}`, body).then(reload));
  };

  return (
    <div className="record">
      <Head
        title={
          <>
            {data.name}{" "}
            <span className={`pill pill-${data.finished ? "paid" : "partial"}`}>
              {data.finished ? "Reconciled" : "In progress"}
            </span>
          </>
        }
        detail={
          <>
            Statement from {showDay(data.first)} to {showDay(data.last)}.
            {data.finished && ` Finished by ${data.finished_by}.`}{" "}
            <Go view="reconcile" params={{ account: data.account }}>
              All for this account
            </Go>
          </>
        }
      >
        <Export from={`reconciliations/${data.id}/export`} params={{}} />
        {!data.finished && (
          <>
            <button data-writes type="button" className="button button-quiet" onClick={() => setAsking("delete")}>
              Delete
            </button>
            <button data-writes type="button" className="button" disabled={busy || !data.can_finish} onClick={() => void run("finish")}>
              Finish
            </button>
          </>
        )}
        {data.finished && data.is_latest && basics.can_set_up && (
          <button data-writes type="button" className="button button-quiet" onClick={() => setAsking("reopen")}>
            Reopen
          </button>
        )}
      </Head>
      <p className="error" role="alert">
        {refused}
      </p>
      {data.drift !== 0 && (
        <p className="scenario-bar">
          The ledger before {showDay(data.drift_before)} changed by {dollars(data.drift)} after this account was first
          reconciled. The unexplained amount below includes that.
        </p>
      )}

      <section className="plan-card" aria-label="Summary">
        <dl className="bridge">
          <dt>Balance in your ledger on {showDay(data.last)}</dt>
          <dd>{amount(data.balance)}</dd>
          <dt>
            {data.has_statement ? "Take off what is only in your ledger" : "Take off what isn't ticked"} (
            {data.only_in_ledger.length})
          </dt>
          <dd>{amount(-data.only_in_ledger_total)}</dd>
          {data.has_statement && (
            <>
              <dt>Add what is only on the statement ({data.only_on_statement.length})</dt>
              <dd>{amount(data.only_on_statement_total)}</dd>
            </>
          )}
          <dt className="bridge-total">Balance the statement should have</dt>
          <dd className="bridge-total">{amount(data.expected)}</dd>
          <dt>
            Balance on the statement{" "}
            {!data.finished && (
              <button data-writes type="button" className="text-button" onClick={() => setAsking("closing")}>
                Change<span className="visually-hidden"> the statement balance</span>
              </button>
            )}
          </dt>
          <dd>{amount(data.closing)}</dd>
          <dt className="bridge-total">Unexplained</dt>
          <dd className={`bridge-total ${data.unexplained === 0 ? "better" : "worse"}`}>
            {data.unexplained === 0 ? "None" : amount(data.unexplained)}
          </dd>
        </dl>
        {!data.finished && <p className="hint">{nextStep(data)}</p>}
      </section>

      <div className="subtabs" role="group" aria-label="Lines">
        <button type="button" aria-pressed={!isMatched} onClick={() => view.set({ tab: null })}>
          {data.has_statement ? "Fell off" : "Not ticked"} ({fellOff})
        </button>
        <button type="button" aria-pressed={isMatched} onClick={() => view.set({ tab: "matched" })}>
          {data.has_statement ? "Matched" : "Ticked"} ({data.matched.length})
        </button>
      </div>
      {isMatched ? (
        <Matched data={data} busy={busy} onUnmatch={(line) => void run("unmatch", { line })} />
      ) : (
        <FellOff
          data={data}
          busy={busy}
          note={note}
          onMatch={(statement_line, lines) => void run("match", { statement_line, lines })}
          onMatchAll={() =>
            void submit(async () => {
              const { matched } = await post<{ matched: number }>(`${base}/match-all`);
              setNote(matched ? `Matched ${matched} more.` : "Nothing else has the same amount on a close enough day.");
              reload();
            })
          }
        />
      )}

      {asking === "closing" && <ClosingDialog base={base} closing={data.closing} onClose={() => setAsking(undefined)} />}
      {asking === "delete" && (
        <Dialog
          title="Delete this reconciliation?"
          action="Delete"
          onSubmit={async () => {
            await post(`${base}/delete`);
            view.go("reconcile", { account: data.account }, true);
            reload();
          }}
          onClose={() => setAsking(undefined)}
        >
          <p>The statement and its matches go. Your ledger stays as it is, including what you added from the statement.</p>
        </Dialog>
      )}
      {asking === "reopen" && (
        <Dialog
          title="Reopen this reconciliation?"
          action="Reopen"
          onSubmit={() => post(`${base}/reopen`).then(reload)}
          onClose={() => setAsking(undefined)}
        >
          <p>Its transactions can be changed and voided again until you finish it.</p>
        </Dialog>
      )}
    </div>
  );
}

function nextStep(data: Reconciliation): string {
  if (data.can_finish) {
    return data.only_in_ledger.length > 0
      ? "Everything on the statement is in your ledger, so you can finish. What is only in your ledger carries over to the next statement."
      : "Both sides agree, so you can finish.";
  }
  if (!data.has_statement) return `Tick what you see on the statement. There is ${dollars(Math.abs(data.difference))} to go.`;
  if (data.only_on_statement.length > 0) {
    return "To finish, match what is only on the statement or add it to your ledger. If an amount was typed wrong, open the transaction and correct it.";
  }
  return "Every line is matched, but the balances still differ. Check the balance you typed, and whether the file has every line of the statement.";
}

function FellOff({
  data,
  busy,
  note,
  onMatch,
  onMatchAll,
}: {
  data: Reconciliation;
  busy: boolean;
  note: string;
  onMatch: (statementLine: number | null, lines: number[]) => void;
  onMatchAll: () => void;
}) {
  const [chosen, setChosen] = useState<number[]>([]);
  const [outside, setOutside] = useState<number>();
  const [adding, setAdding] = useState<OutsideLine>();
  // What was matched or changed since is no longer chosen.
  const own = data.only_in_ledger.filter((line) => chosen.includes(line.id));
  const other = data.only_on_statement.find((line) => line.id === outside);
  const canChange = !data.finished;
  const withFile = data.has_statement;
  const gap = other ? cents(other.amount) - total(own) : 0;
  const canMatch = own.length > 0 && (withFile ? other !== undefined && gap === 0 : true);

  function status(): string {
    if (!withFile) return own.length ? `${own.length} chosen, ${dollars(total(own) / 100)}` : "Choose what is on the statement.";
    if (!other && !own.length) return note || "Choose one line of the statement and the lines of your ledger that belong to it.";
    if (!other) return `${dollars(total(own) / 100)} chosen in your ledger. Now choose the line of the statement.`;
    if (!own.length) return `${dollars(other.amount)} chosen on the statement. Now choose the lines of your ledger.`;
    return gap ? `The two sides differ by ${dollars(Math.abs(gap) / 100)}.` : "The two sides agree.";
  }

  return (
    <>
      {canChange && (
        <div className="match-bar">
          <p role="status" className={other && own.length ? (gap ? "worse" : "better") : undefined}>
            {status()}
          </p>
          {withFile && (
            <button data-writes type="button" className="button button-quiet" disabled={busy} onClick={onMatchAll}>
              Match automatically
            </button>
          )}
          <button data-writes
            type="button"
            className="button"
            disabled={busy || !canMatch}
            onClick={() => {
              onMatch(other?.id ?? null, own.map((line) => line.id));
              setChosen([]);
              setOutside(undefined);
            }}
          >
            {withFile ? "Match" : "Tick off"}
          </button>
        </div>
      )}
      <div className={withFile ? "sides" : undefined}>
        <section className="side-of">
          <h3>In your ledger, not on the statement</h3>
          {data.only_in_ledger.length === 0 ? (
            <p className="empty">Nothing. Everything in your ledger is on the statement.</p>
          ) : (
            <div className="table-frame list">
              <table>
                <thead>
                  <tr>
                    {canChange && (
                      <th>
                        {withFile ? (
                          <span className="visually-hidden">Choose</span>
                        ) : (
                          <input
                            type="checkbox"
                            aria-label="Choose all"
                            checked={own.length === data.only_in_ledger.length}
                            onChange={(event) =>
                              setChosen(event.target.checked ? data.only_in_ledger.map((line) => line.id) : [])
                            }
                          />
                        )}
                      </th>
                    )}
                    <th scope="col">Date</th>
                    <th scope="col">Transaction</th>
                    <th className="number">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {data.only_in_ledger.map((line) => (
                    <tr key={line.id}>
                      {canChange && (
                        <td>
                          <input
                            type="checkbox"
                            aria-label={`Choose ${line.label}, ${amount(line.amount)}`}
                            checked={chosen.includes(line.id)}
                            onChange={(event) =>
                              setChosen((before) =>
                                event.target.checked ? [...before, line.id] : before.filter((known) => known !== line.id),
                              )
                            }
                          />
                        </td>
                      )}
                      <td>{showDay(line.day)}</td>
                      <td className="about">
                        <Own line={line} />
                      </td>
                      <td className="number">{amount(line.amount)}</td>
                    </tr>
                  ))}
                  <tr className="total">
                    {canChange && <td />}
                    <td colSpan={2}>Total</td>
                    <td className="number">{amount(data.only_in_ledger_total)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </section>
        {withFile && (
          <section className="side-of">
            <h3>On the statement, not in your ledger</h3>
            {data.only_on_statement.length === 0 ? (
              <p className="empty">Nothing. Everything on the statement is in your ledger.</p>
            ) : (
              <div className="table-frame list">
                <table>
                  <thead>
                    <tr>
                      {canChange && (
                        <th>
                          <span className="visually-hidden">Choose</span>
                        </th>
                      )}
                      <th scope="col">Date</th>
                      <th scope="col">Description</th>
                      <th className="number">Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.only_on_statement.map((line) => (
                      <tr key={line.id}>
                        {canChange && (
                          <td>
                            <input
                              type="checkbox"
                              aria-label={`Choose ${line.description || "the line"}, ${amount(line.amount)}`}
                              checked={outside === line.id}
                              onChange={(event) => setOutside(event.target.checked ? line.id : undefined)}
                            />
                          </td>
                        )}
                        <td>{showDay(line.day)}</td>
                        <td className="about">
                          {line.description || <span className="hint">No description</span>}
                          {canChange && (
                            <button data-writes type="button" className="text-button" onClick={() => setAdding(line)}>
                              Add to ledger<span className="visually-hidden">: {line.description}</span>
                            </button>
                          )}
                        </td>
                        <td className="number">{amount(line.amount)}</td>
                      </tr>
                    ))}
                    <tr className="total">
                      {canChange && <td />}
                      <td colSpan={2}>Total</td>
                      <td className="number">{amount(data.only_on_statement_total)}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
      </div>
      {adding && <AddDialog data={data} line={adding} onClose={() => setAdding(undefined)} />}
    </>
  );
}

function Own({ line }: { line: OwnLine }) {
  return (
    <>
      <Go view="transaction" params={{ id: line.transaction_id }}>
        {line.label}
      </Go>
      <span className="hint">{[line.party, line.memo, line.reference].filter(Boolean).join(", ")}</span>
    </>
  );
}

function Matched({ data, busy, onUnmatch }: { data: Reconciliation; busy: boolean; onUnmatch: (line: number) => void }) {
  if (data.matched.length === 0) return <p className="empty">Nothing yet.</p>;
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            {data.has_statement && <th scope="col">Statement</th>}
            <th scope="col">Your ledger</th>
            <th className="number">Amount</th>
            {!data.finished && (
              <th>
                <span className="visually-hidden">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {data.matched.map(({ statement, lines }) => (
            <tr key={lines[0]!.id}>
              {data.has_statement && (
                <td className="about">
                  {statement && (
                    <>
                      {showDay(statement.day)}
                      <span className="hint">{statement.description}</span>
                    </>
                  )}
                </td>
              )}
              <td className="about">
                {lines.map((line) => (
                  <div key={line.id}>
                    {showDay(line.day)} <Own line={line} />
                  </div>
                ))}
              </td>
              <td className="number">{amount(total(lines) / 100)}</td>
              {!data.finished && (
                <td className="number">
                  <button data-writes type="button" className="text-button" disabled={busy} onClick={() => onUnmatch(lines[0]!.id)}>
                    {data.has_statement ? "Unmatch" : "Untick"}
                    <span className="visually-hidden"> {lines[0]!.label}</span>
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ClosingDialog({ base, closing, onClose }: { base: string; closing: number; onClose: () => void }) {
  const { reload } = useLedger();
  const [typed, setTyped] = useState(closing.toFixed(2));
  const id = useId();
  return (
    <Dialog
      title="Statement balance"
      action="Save"
      onSubmit={() => post(`${base}/closing`, { closing: typed }).then(reload)}
      onClose={onClose}
    >
      <div className="form-row">
        <label htmlFor={id}>Balance the statement ends with</label>
        <input
          id={id}
          className="input"
          inputMode="decimal"
          autoComplete="off"
          autoFocus
          required
          maxLength={40}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
      </div>
    </Dialog>
  );
}

/** Posts what only the statement has, such as a bank fee, as a journal entry. */
function AddDialog({ data, line, onClose }: { data: Reconciliation; line: OutsideLine; onClose: () => void }) {
  const { path, reload } = useLedger();
  const [account, setAccount] = useState("");
  const [party, setParty] = useState("");
  const [memo, setMemo] = useState(line.description.slice(0, 200));
  return (
    <Dialog
      title="Add to your ledger"
      action="Add and match"
      onSubmit={() =>
        post(`${path}/reconciliations/${data.id}/add`, {
          statement_line: line.id,
          account: Number(account),
          party: party ? Number(party) : null,
          memo,
        }).then(reload)
      }
      onClose={onClose}
    >
      <p>
        This makes a journal entry of <strong>{dollars(line.amount)}</strong> in {data.name} on {showDay(line.day)}.
      </p>
      <label className="pick">
        <span className="pick-label">What it was for</span>
        <select className="input" required autoFocus value={account} onChange={(event) => setAccount(event.target.value)}>
          <option value="">Choose an account</option>
          <AccountOptions chosen={account} allow={(known) => known.id !== data.account} />
        </select>
      </label>
      <label className="pick">
        <span className="pick-label">Customer or vendor, if there is one</span>
        <select className="input" value={party} onChange={(event) => setParty(event.target.value)}>
          <option value="" />
          <optgroup label="Customers">
            <PartyOptions chosen={party} kind="customer" />
          </optgroup>
          <optgroup label="Vendors">
            <PartyOptions chosen={party} kind="vendor" />
          </optgroup>
        </select>
      </label>
      <label className="pick">
        <span className="pick-label">Memo</span>
        <input className="input" maxLength={200} value={memo} onChange={(event) => setMemo(event.target.value)} />
      </label>
      <p className="hint">If this pays an invoice or a bill, enter it as a payment instead, then match it here.</p>
    </Dialog>
  );
}
