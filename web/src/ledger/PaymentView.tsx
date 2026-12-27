import { useEffect, useState } from "react";
import { explain, post } from "../api";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { amount, plain, toCents } from "./amounts";
import { Go, useLedger, useUnsaved, useView } from "./context";
import { showDay } from "./days";
import { AccountOptions, DayInput, Head, PartyOptions, StatusPill } from "./Parts";
import { KINDS, PARTIES, type TransactionRow } from "./types";

/** Money from a customer or to a vendor, and which invoices or bills it pays. */
export function PaymentView({ kind }: { kind: "payment" | "bill_payment" }) {
  const { path, basics, reload, unsaved } = useLedger();
  const view = useView();
  const partyKind = KINDS[kind].party!;
  const document = kind === "payment" ? "invoice" : "bill";
  const types = kind === "payment" ? ["bank"] : ["bank", "credit_card"];
  const firstBank = basics.accounts.find((account) => account.active && account.type === "bank");

  const [party, setParty] = useState(view.get("party"));
  const [day, setDay] = useState(basics.today);
  const [account, setAccount] = useState(firstBank ? String(firstBank.id) : "");
  const [reference, setReference] = useState("");
  const [memo, setMemo] = useState("");
  const [paid, setPaid] = useState<Record<number, string>>({});
  const { busy, error, submit } = useSubmit();
  useUnsaved(Object.values(paid).some(Boolean));
  const total = Object.values(paid).reduce((sum, typed) => sum + toCents(typed), 0);

  async function save() {
    const saved = await post<{ id: number }>(`${path}/payments/${kind}`, {
      day,
      party: party ? Number(party) : null,
      account: account ? Number(account) : null,
      reference,
      memo,
      paid: Object.entries(paid)
        .filter(([, typed]) => typed.trim())
        .map(([id, typed]) => ({ document: Number(id), amount: typed })),
    });
    unsaved.current = false;
    reload();
    view.go("transaction", { id: saved.id }, true);
  }

  return (
    <form
      className="record"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(save);
      }}
    >
      <Head title={`New ${KINDS[kind].name.toLowerCase()}`}>
        <Go view="transactions" params={{ kind }} className="button button-quiet">
          Cancel
        </Go>
        <button className="button" disabled={busy}>
          Save payment
        </button>
      </Head>
      <p className="hint">
        This records a payment that {kind === "payment" ? "you received" : "you made"} elsewhere. It doesn't move any money.
      </p>
      <p className="error" role="alert">
        {error}
      </p>
      <section className="plan-card fields">
        <label className="pick wide">
          <span className="pick-label">{PARTIES[partyKind].name}</span>
          <select
            className="input"
            required
            value={party}
            onChange={(event) => {
              setParty(event.target.value);
              setPaid({});
            }}
          >
            <option value="">Choose</option>
            <PartyOptions chosen={party} kind={partyKind} />
          </select>
        </label>
        <DayInput label="Date" value={day} onChange={setDay} />
        <label className="pick wide">
          <span className="pick-label">{kind === "payment" ? "Paid into" : "Paid from"}</span>
          <select className="input" required value={account} onChange={(event) => setAccount(event.target.value)}>
            <option value="">Choose</option>
            <AccountOptions chosen={account} allow={(known) => types.includes(known.type)} />
          </select>
        </label>
        <label className="pick">
          <span className="pick-label">Reference</span>
          <input
            className="input"
            placeholder="Check number"
            maxLength={200}
            value={reference}
            onChange={(event) => setReference(event.target.value)}
          />
        </label>
        <label className="pick wide">
          <span className="pick-label">Memo</span>
          <input className="input" maxLength={200} value={memo} onChange={(event) => setMemo(event.target.value)} />
        </label>
      </section>
      {party ? (
        <Unpaid key={party} party={party} document={document} paid={paid} onChange={setPaid} />
      ) : (
        <p className="empty">Choose a {partyKind} to see what is unpaid.</p>
      )}
      <dl className="sums" aria-live="polite">
        <dt>Payment</dt>
        <dd>
          <strong>{amount(total / 100)}</strong>
        </dd>
      </dl>
    </form>
  );
}

function Unpaid({
  party,
  document,
  paid,
  onChange,
}: {
  party: string;
  document: "invoice" | "bill";
  paid: Record<number, string>;
  onChange: (paid: Record<number, string>) => void;
}) {
  const { path, revision } = useLedger();
  const view = useView();
  const { data: rows, error } = useLoaded<TransactionRow[]>(`${path}/unpaid?party=${party}&kind=${document}`, revision);
  const wanted = view.get("pay");

  // Coming from an invoice or bill, that one is chosen already.
  useEffect(() => {
    const row = rows?.find((known) => String(known.id) === wanted);
    if (row) onChange({ [row.id]: plain(row.open) });
  }, [rows, wanted, onChange]);

  if (error) return <p>{explain(error)}</p>;
  if (!rows) return null;
  if (rows.length === 0) return <p className="empty">Nothing is unpaid.</p>;

  const all = rows.every((row) => toCents(paid[row.id] ?? "") === Math.round(row.open * 100));
  return (
    <div className="table-frame entry-lines">
      <table>
        <thead>
          <tr>
            <th scope="col">
              <input
                type="checkbox"
                aria-label="Pay all in full"
                checked={all}
                onChange={() => onChange(all ? {} : Object.fromEntries(rows.map((row) => [row.id, plain(row.open)])))}
              />
            </th>
            <th scope="col">Number</th>
            <th scope="col">Due</th>
            <th scope="col">Memo</th>
            <th scope="col">Status</th>
            <th className="number">Still to pay</th>
            <th className="number">Payment</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>
                <input
                  type="checkbox"
                  aria-label={`Pay ${row.label}`}
                  checked={Boolean(paid[row.id])}
                  onChange={(event) => onChange({ ...paid, [row.id]: event.target.checked ? plain(row.open) : "" })}
                />
              </td>
              <td>
                <Go view="transaction" params={{ id: row.id }}>
                  {row.label}
                </Go>
              </td>
              <td>{showDay(row.due)}</td>
              <td className="memo">{row.reference || row.memo}</td>
              <td>
                <StatusPill status={row.status} />
              </td>
              <td className="number">{amount(row.open)}</td>
              <td className="number">
                <input
                  className="input"
                  inputMode="decimal"
                  autoComplete="off"
                  maxLength={40}
                  aria-label={`Payment for ${row.label}`}
                  value={paid[row.id] ?? ""}
                  onChange={(event) => onChange({ ...paid, [row.id]: event.target.value })}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
