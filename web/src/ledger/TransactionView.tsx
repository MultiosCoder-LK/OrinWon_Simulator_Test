import { Printer } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Dialog } from "../budget/Dialog";
import { explain, post } from "../api";
import { useLoaded } from "../useLoaded";
import { amount, dollars } from "./amounts";
import { Go, useLedger, useMay, useView } from "./context";
import { showDay } from "./days";
import { Head, Menu, PartyLink, StatusPill } from "./Parts";
import { KINDS, type Transaction } from "./types";

const PAID_BY = { invoice: "payment", bill: "bill_payment" } as const;
const SOURCES = {
  time: "Timekeeping posted this. Undo the export there to change it.",
  payroll: "Payroll posted this. Void the pay run there to change it.",
  travel: "Travel & Expense posted this when the report was approved. Undo the approval there to change it.",
};
type Tab = "lines" | "ledger" | "related" | "history";

/** One transaction: its details, what it did to the ledger, its payments and its history. */
export function TransactionView({ id }: { id: string }) {
  const { path, revision, reload } = useLedger();
  const view = useView();
  const may = useMay();
  const [voiding, setVoiding] = useState(false);
  const { data: entry, error } = useLoaded<Transaction>(`${path}/transactions/${encodeURIComponent(id)}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!entry) return null;

  const { kind } = entry;
  const isDocument = kind === "invoice" || kind === "bill";
  const isPayment = kind === "payment" || kind === "bill_payment";
  const mayChange = may("full", kind);
  const canChange = mayChange && entry.status !== "voided" && !entry.locked && !entry.reconciled && !entry.source;
  const tabs: Partial<Record<Tab, string>> = {
    ...(isDocument && { lines: "Lines" }),
    ...(!isDocument && !isPayment && { ledger: "Lines" }),
    ...((isDocument || isPayment) && { related: isPayment ? "Paid with this" : "Payments", ledger: "Ledger impact" }),
    history: "History",
  };
  const wanted = view.get("tab") as Tab;
  const tab = tabs[wanted] ? wanted : (Object.keys(tabs)[0] as Tab);

  return (
    <article className="record">
      <Head
        title={
          <>
            {KINDS[kind].name} {entry.label} <StatusPill status={entry.status} />
          </>
        }
        detail={
          entry.locked && entry.status !== "voided"
            ? "This is in closed months, so it can't change. An admin can reopen them in Setup."
            : entry.source && entry.status !== "voided"
            ? SOURCES[entry.source]
            : entry.reconciled && (
                <>
                  This can't change, because it is in the finished{" "}
                  <Go view="reconciliation" params={{ id: entry.reconciled.id }}>
                    reconciliation of {entry.reconciled.name} through {showDay(entry.reconciled.last)}
                  </Go>
                  . An admin can reopen that.
                </>
              )
        }
      >
        {isDocument && entry.open > 0 && (
          <Go view="new" params={{ kind: PAID_BY[kind], party: entry.party_id, pay: entry.id }} className="button">
            {kind === "invoice" ? "Receive payment" : "Pay bill"}
          </Go>
        )}
        {canChange && !isPayment && (
          <Go view="new" params={{ kind, id: entry.id }} className="button button-quiet">
            Edit
          </Go>
        )}
        {kind === "invoice" && (
          <button type="button" className="button button-quiet with-icon" onClick={() => window.print()}>
            <Printer size={18} aria-hidden />
            Print
          </button>
        )}
        {mayChange && (!isPayment || canChange) && (
          <Menu label="More" className="button button-quiet">
            {!isPayment && (
              <Go view="new" params={{ kind, copy: entry.id }}>
                Make a copy
              </Go>
            )}
            {kind === "journal" && entry.status !== "voided" && (
              <Go view="new" params={{ kind, reverse: entry.id }}>
                Reverse
              </Go>
            )}
            {canChange && (
              <button data-writes type="button" onClick={() => setVoiding(true)}>
                Void
              </button>
            )}
          </Menu>
        )}
      </Head>

      <section className="plan-card">
        <dl className="facts">
          {entry.party_id && (
            <Fact name={KINDS[kind].party === "vendor" ? "Vendor" : "Customer"}>
              <PartyLink id={entry.party_id} name={entry.party} />
            </Fact>
          )}
          <Fact name="Date">{showDay(entry.day)}</Fact>
          {entry.due && <Fact name="Due">{showDay(entry.due)}</Fact>}
          {entry.reference && <Fact name="Reference">{entry.reference}</Fact>}
          {entry.memo && <Fact name="Memo">{entry.memo}</Fact>}
          <Fact name="Total">
            <strong>{dollars(entry.total)}</strong>
          </Fact>
          {isDocument && entry.status !== "voided" && (
            <Fact name="Still to pay">
              <strong>{dollars(entry.open)}</strong>
            </Fact>
          )}
        </dl>
      </section>

      <div className="subtabs" role="group" aria-label="Details">
        {(Object.entries(tabs) as [Tab, string][]).map(([key, name]) => (
          <button key={key} type="button" aria-pressed={key === tab} onClick={() => view.set({ tab: key })}>
            {name}
          </button>
        ))}
      </div>
      {tab === "lines" && <Lines entry={entry} />}
      {tab === "ledger" && <Impact entry={entry} />}
      {tab === "related" && <Related entry={entry} />}
      {tab === "history" && <History entry={entry} />}

      {kind === "invoice" && <PrintedInvoice entry={entry} />}
      {voiding && (
        <Dialog
          title={`Void ${entry.label}?`}
          action="Void"
          onSubmit={() => post(`${path}/transactions/${entry.id}/void`, { version: entry.version }).then(reload)}
          onClose={() => setVoiding(false)}
        >
          <p>
            It stops counting in every balance and report, and stays on record with its number. A voided transaction can't be
            brought back.
          </p>
        </Dialog>
      )}
    </article>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Lines({ entry }: { entry: Transaction }) {
  const isInvoice = entry.kind === "invoice";
  const tax = entry.lines.find((line) => line.part === "tax");
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">Account</th>
            <th scope="col">Description</th>
            {isInvoice && <th className="number">Quantity</th>}
            {isInvoice && <th className="number">Rate</th>}
            <th className="number">Amount</th>
          </tr>
        </thead>
        <tbody>
          {entry.lines
            .filter((line) => line.part === "line")
            .map((line, index) => (
              <tr key={index}>
                <td>{line.name}</td>
                <td className="memo">{line.memo}</td>
                {isInvoice && <td className="number">{line.quantity}</td>}
                {isInvoice && <td className="number">{rate(line.rate)}</td>}
                <td className="number">{amount(line.amount)}</td>
              </tr>
            ))}
          {tax && (
            <tr>
              <td>{tax.name}</td>
              <td>Sales tax, {entry.tax_rate}%</td>
              <td />
              <td />
              <td className="number">{amount(tax.amount)}</td>
            </tr>
          )}
          <tr className="total">
            <td>Total</td>
            <td />
            {isInvoice && <td />}
            {isInvoice && <td />}
            <td className="number">{amount(entry.total)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

/** Rates can have up to four decimals. */
function rate(value: number | null): string {
  return (value ?? 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
}

function Impact({ entry }: { entry: Transaction }) {
  return (
    <>
      {entry.status === "voided" && <p className="hint">These lines no longer count, because this is voided.</p>}
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Account</th>
              <th scope="col">Name</th>
              <th scope="col">Memo</th>
              <th className="number">Debit</th>
              <th className="number">Credit</th>
            </tr>
          </thead>
          <tbody>
            {entry.lines.map((line, index) => (
              <tr key={index}>
                <td>
                  <Go view="register" params={{ account: line.account }}>
                    {line.name}
                  </Go>
                </td>
                <td>
                  <PartyLink id={line.party} name={line.party_name} />
                </td>
                <td className="memo">{line.memo}</td>
                <td className="number">{amount(line.debit)}</td>
                <td className="number">{amount(line.credit)}</td>
              </tr>
            ))}
            <tr className="total">
              <td>Total</td>
              <td />
              <td />
              <td className="number">{amount(entry.lines.reduce((sum, line) => sum + Math.round((line.debit ?? 0) * 100), 0) / 100)}</td>
              <td className="number">{amount(entry.lines.reduce((sum, line) => sum + Math.round((line.credit ?? 0) * 100), 0) / 100)}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </>
  );
}

function Related({ entry }: { entry: Transaction }) {
  if (entry.related.length === 0) return <p className="empty">No payments yet.</p>;
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">Number</th>
            <th scope="col">Kind</th>
            <th scope="col">Date</th>
            <th className="number">Amount paid</th>
          </tr>
        </thead>
        <tbody>
          {entry.related.map((other) => (
            <tr key={other.id} className={other.voided ? "is-voided" : undefined}>
              <td>
                <Go view="transaction" params={{ id: other.id }}>
                  {other.label}
                </Go>
              </td>
              <td>
                {other.kind_name}
                {other.voided && " (voided)"}
              </td>
              <td>{showDay(other.day)}</td>
              <td className="number">{amount(other.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const TIME = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short" });

function History({ entry }: { entry: Transaction }) {
  return (
    <ol className="history plan-card">
      {entry.notes.map((note, index) => (
        <li key={index}>
          <p>
            <strong>{note.action}</strong> by {note.who}
            <span className="hint"> {TIME.format(new Date(note.at))}</span>
          </p>
          {note.changes.map(([field, old, now]) => (
            <dl key={field}>
              <dt>{field}</dt>
              <dd className="old">{old || "Blank"}</dd>
              <dd>{now || "Blank"}</dd>
            </dl>
          ))}
        </li>
      ))}
    </ol>
  );
}

/** What comes out of the printer in place of the screen. */
function PrintedInvoice({ entry }: { entry: Transaction }) {
  const lines = entry.lines.filter((line) => line.part === "line");
  const tax = entry.lines.find((line) => line.part === "tax")?.amount ?? 0;
  return (
    <div className="printed">
      <header>
        <strong>{entry.company}</strong>
        <h1>Invoice {entry.label}</h1>
      </header>
      <div className="printed-facts">
        <p>
          <span>Bill to</span>
          {entry.party_details?.name}
          {"\n"}
          {entry.party_details?.address}
        </p>
        <p>
          <span>Date</span>
          {showDay(entry.day)}
        </p>
        <p>
          <span>Due</span>
          {showDay(entry.due)}
        </p>
        {entry.reference && (
          <p>
            <span>Reference</span>
            {entry.reference}
          </p>
        )}
      </div>
      <table>
        <thead>
          <tr>
            <th>Description</th>
            <th>Quantity</th>
            <th>Rate</th>
            <th>Amount</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              <td>{line.memo || line.name.replace(/^\S+ /, "")}</td>
              <td>{line.quantity}</td>
              <td>{rate(line.rate)}</td>
              <td>{amount(line.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <dl>
        {tax !== 0 && (
          <>
            <dt>Subtotal</dt>
            <dd>{dollars(Math.round((entry.total - tax) * 100) / 100)}</dd>
            <dt>Sales tax, {entry.tax_rate}%</dt>
            <dd>{dollars(tax)}</dd>
          </>
        )}
        <dt>Total</dt>
        <dd>{dollars(entry.total)}</dd>
        {entry.open !== entry.total && entry.status !== "voided" && (
          <>
            <dt>Still to pay</dt>
            <dd>{dollars(entry.open)}</dd>
          </>
        )}
      </dl>
      {entry.status === "voided" && <p>This invoice is voided.</p>}
      {entry.memo && <p>{entry.memo}</p>}
    </div>
  );
}
