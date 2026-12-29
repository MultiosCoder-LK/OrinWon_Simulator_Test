import { Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { explain, post, upload } from "../api";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { amount, dollars, lineCents, plain, taxCents, toCents } from "./amounts";
import { mayLeave, useLedger, useMay, useUnsaved, useView } from "./context";
import { addDays } from "./days";
import { PartyDialog } from "./PartiesView";
import { AccountOptions, DayInput, Head, PartyOptions } from "./Parts";
import { KINDS, PARTIES, type Account, type Transaction } from "./types";

type EntryKind = "journal" | "invoice" | "bill";

/** A new journal entry, invoice or bill, or one to change. */
export function EntryView({ kind }: { kind: EntryKind }) {
  const { path } = useLedger();
  const view = useView();
  const source = view.get("id") || view.get("copy") || view.get("reverse");
  return source ? <Loaded kind={kind} path={`${path}/transactions/${encodeURIComponent(source)}`} /> : <EntryForm kind={kind} />;
}

function Loaded({ kind, path }: { kind: EntryKind; path: string }) {
  const { data, error } = useLoaded<Transaction>(path);
  if (error) return <p>{explain(error)}</p>;
  return data ? <EntryForm kind={kind} source={data} /> : null;
}

interface TypedLine {
  key: number;
  account: string;
  party: string;
  memo: string;
  debit: string;
  credit: string;
  quantity: string;
  rate: string;
  amount: string;
}

let lastKey = 0;
function blank(more: Partial<TypedLine> = {}): TypedLine {
  const empty = { account: "", party: "", memo: "", debit: "", credit: "", quantity: "", rate: "", amount: "" };
  return { key: ++lastKey, ...empty, ...more };
}

function isBlank({ key: _, ...line }: TypedLine): boolean {
  return Object.values(line).every((value) => !value.trim());
}

function linesOf(source: Transaction, reversed: boolean): TypedLine[] {
  return source.lines
    .filter((line) => line.part === "line")
    .map((line) =>
      blank({
        account: String(line.account),
        party: line.party ? String(line.party) : "",
        memo: line.memo,
        debit: plain(reversed ? line.credit : line.debit),
        credit: plain(reversed ? line.debit : line.credit),
        quantity: plain(line.quantity, 4),
        rate: plain(line.rate, 4),
        amount: plain(line.amount),
      }),
    );
}

interface FileLines {
  lines: { account: number | null; debit: number | null; credit: number | null; memo: string }[];
  unknown: string[];
  difference: number;
}

function EntryForm({ kind, source }: { kind: EntryKind; source?: Transaction }) {
  const { path, basics, reload, unsaved } = useLedger();
  const may = useMay();
  const view = useView();
  const isEdit = Boolean(view.get("id"));
  const reversed = Boolean(view.get("reverse"));
  const { name, party: partyKind } = KINDS[kind];

  const [day, setDay] = useState(isEdit ? source!.day : basics.today);
  const [party, setParty] = useState(source?.party_id ? String(source.party_id) : view.get("party"));
  // Follows the customer's or vendor's terms until someone changes it.
  const [due, setDue] = useState(isEdit ? (source!.due ?? "") : "");
  const [reference, setReference] = useState(isEdit ? source!.reference : "");
  const [memo, setMemo] = useState(reversed ? `Reverses ${source!.label}` : (source?.memo ?? ""));
  const [taxRate, setTaxRate] = useState(plain(source?.tax_rate ?? null, 4));
  const [lines, setLines] = useState<TypedLine[]>(() =>
    source ? [...linesOf(source, reversed), blank()] : [blank(), blank(), blank()],
  );
  const [dirty, setDirty] = useState(false);
  const [adding, setAdding] = useState(false);
  const [unknown, setUnknown] = useState<string[]>([]);
  const { busy, error, submit } = useSubmit();
  const file = useRef<HTMLInputElement>(null);
  useUnsaved(dirty);

  const terms = basics.parties.find((known) => String(known.id) === party)?.terms_days;
  const dueDay = due || (terms !== undefined && day ? addDays(day, terms) : "");

  function change(index: number, changes: Partial<TypedLine>) {
    setDirty(true);
    setLines((before) => {
      const after = before.map((line, place) => (place === index ? { ...line, ...changes } : line));
      // There is always an empty line to go on with.
      return isBlank(after.at(-1)!) ? after : [...after, blank()];
    });
  }

  const sum = (each: (line: TypedLine) => number) => lines.reduce((total, line) => total + each(line), 0);
  const debits = sum((line) => toCents(line.debit));
  const credits = sum((line) => toCents(line.credit));
  const gap = Math.abs(debits - credits) / 100;
  const [higher, lower] = debits > credits ? ["Debits", "credits"] : ["Credits", "debits"];
  // An entry whose two sides differ can't be saved, here or on the server.
  const unbalanced = kind === "journal" && gap > 0;
  const subtotal = sum((line) =>
    kind === "invoice" ? (isBlank(line) ? 0 : lineCents(line.quantity, line.rate)) : toCents(line.amount),
  );
  const tax = kind === "invoice" ? taxCents(subtotal, taxRate) : 0;

  async function save(another: boolean) {
    const saved = await post<{ id: number }>(`${path}/entries/${kind}`, {
      id: isEdit ? source!.id : null,
      version: isEdit ? source!.version : null,
      day,
      due: partyKind ? dueDay || null : null,
      party: party ? Number(party) : null,
      reference,
      memo,
      tax_rate: taxRate,
      lines: lines
        .filter((line) => !isBlank(line))
        .map(({ key: _, account, party: name, ...line }) => ({
          ...line,
          account: account ? Number(account) : null,
          party: name ? Number(name) : null,
        })),
    });
    unsaved.current = false;
    setDirty(false);
    reload();
    if (!another) return view.go("transaction", { id: saved.id }, true);
    setLines([blank(), blank(), blank()]);
    setReference("");
    setMemo("");
    setDue("");
    setUnknown([]);
    if (partyKind) setParty("");
  }

  async function readFile(chosen: File) {
    const found = await upload<FileLines>(`${path}/journal/read`, chosen);
    setDirty(true);
    setUnknown(found.unknown);
    setLines((before) => [
      ...before.filter((line) => !isBlank(line)),
      ...found.lines.map((line) =>
        blank({
          account: line.account ? String(line.account) : "",
          memo: line.memo,
          debit: plain(line.debit),
          credit: plain(line.credit),
        }),
      ),
      blank(),
    ]);
  }

  /** What a line of an invoice or bill can go to. The system fills in the other side. */
  const allowed = (account: Account) => kind === "journal" || !account.role || account.role === "sales_tax";
  const input = (line: TypedLine, index: number, field: "debit" | "credit" | "quantity" | "rate" | "amount", label: string) => (
    <td className="number">
      <input
        className="input"
        inputMode="decimal"
        autoComplete="off"
        maxLength={40}
        aria-label={`${label}, line ${index + 1}`}
        placeholder={field === "quantity" ? "1" : undefined}
        value={line[field]}
        onChange={(event) => change(index, { [field]: event.target.value })}
      />
    </td>
  );

  return (
    <form
      className="record"
      onSubmit={(event) => {
        event.preventDefault();
        const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
        void submit(() => save(button?.value === "another"));
      }}
    >
      <Head
        title={isEdit ? `Edit ${name.toLowerCase()} ${source!.label}` : `New ${name.toLowerCase()}`}
        detail={kind === "journal" && "It can be saved once debits and credits are equal."}
      >
        {kind === "journal" && !isEdit && (
          <>
            <input
              ref={file}
              type="file"
              hidden
              accept=".xlsx,.csv,.txt"
              onChange={(event) => {
                const chosen = event.target.files?.[0];
                event.target.value = "";
                if (chosen) void submit(() => readFile(chosen));
              }}
            />
            <button type="button" className="button button-quiet with-icon" disabled={busy} onClick={() => file.current?.click()}>
              <Upload size={18} aria-hidden />
              Lines from Excel or CSV
            </button>
          </>
        )}
        <button
          type="button"
          className="button button-quiet"
          onClick={() => {
            if (!mayLeave(unsaved)) return;
            if (source) view.go("transaction", { id: source.id }, true);
            else view.go("transactions", { kind }, true);
          }}
        >
          Cancel
        </button>
        {!isEdit && (
          <button className="button button-quiet" value="another" disabled={busy || unbalanced}>
            Save and new
          </button>
        )}
        <button className="button" disabled={busy || unbalanced}>
          Save
        </button>
      </Head>
      <p className="error" role="alert">
        {error}
      </p>
      {unknown.length > 0 && (
        <p className="scenario-bar">
          Choose an account for these lines of your file: {unknown.join(", ")}. Their names are in the memo.
        </p>
      )}

      <section className="plan-card fields" onChange={() => setDirty(true)}>
        {partyKind && (
          <div className="pick wide">
            <label htmlFor="entry-party">{PARTIES[partyKind].name}</label>
            <div className="with-button">
              <select id="entry-party" className="input" value={party} required onChange={(event) => setParty(event.target.value)}>
                <option value="">Choose</option>
                <PartyOptions chosen={party} kind={partyKind} />
              </select>
              {may("full", partyKind) && (
                <button type="button" className="button button-quiet" onClick={() => setAdding(true)}>
                  Add
                </button>
              )}
            </div>
          </div>
        )}
        <DayInput label="Date" value={day} onChange={setDay} />
        {partyKind && <DayInput label="Due" value={dueDay} onChange={setDue} />}
        <label className="pick">
          <span className="pick-label">{kind === "bill" ? "Vendor's invoice number" : "Reference"}</span>
          <input className="input" maxLength={200} value={reference} onChange={(event) => setReference(event.target.value)} />
        </label>
        <label className="pick wide">
          <span className="pick-label">Memo</span>
          <input className="input" maxLength={200} value={memo} onChange={(event) => setMemo(event.target.value)} />
        </label>
      </section>

      <div className="table-frame entry-lines">
        <table>
          <thead>
            <tr>
              <th scope="col">Account</th>
              <th scope="col">{kind === "journal" ? "Memo" : "Description"}</th>
              {kind === "journal" && (
                <>
                  <th scope="col">Customer or vendor</th>
                  <th className="number">Debit</th>
                  <th className="number">Credit</th>
                </>
              )}
              {kind === "invoice" && (
                <>
                  <th className="number">Quantity</th>
                  <th className="number">Rate</th>
                </>
              )}
              {kind !== "journal" && <th className="number">Amount</th>}
              <th>
                <span className="visually-hidden">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line, index) => (
              <tr key={line.key}>
                <td>
                  <select
                    className="input"
                    aria-label={`Account, line ${index + 1}`}
                    value={line.account}
                    onChange={(event) => change(index, { account: event.target.value })}
                  >
                    <option value="" />
                    <AccountOptions chosen={line.account} allow={allowed} />
                  </select>
                </td>
                <td className="memo">
                  <input
                    className="input"
                    maxLength={200}
                    aria-label={`${kind === "journal" ? "Memo" : "Description"}, line ${index + 1}`}
                    value={line.memo}
                    onChange={(event) => change(index, { memo: event.target.value })}
                  />
                </td>
                {kind === "journal" && (
                  <>
                    <td>
                      <select
                        className="input"
                        aria-label={`Customer or vendor, line ${index + 1}`}
                        value={line.party}
                        onChange={(event) => change(index, { party: event.target.value })}
                      >
                        <option value="" />
                        <optgroup label="Customers">
                          <PartyOptions chosen={line.party} kind="customer" />
                        </optgroup>
                        <optgroup label="Vendors">
                          <PartyOptions chosen={line.party} kind="vendor" />
                        </optgroup>
                      </select>
                    </td>
                    {input(line, index, "debit", "Debit")}
                    {input(line, index, "credit", "Credit")}
                  </>
                )}
                {kind === "invoice" && (
                  <>
                    {input(line, index, "quantity", "Quantity")}
                    {input(line, index, "rate", "Rate")}
                    <td className="number">{isBlank(line) ? "" : amount(lineCents(line.quantity, line.rate) / 100)}</td>
                  </>
                )}
                {kind === "bill" && input(line, index, "amount", "Amount")}
                <td>
                  {lines.length > 1 && (
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={`Remove line ${index + 1}`}
                      onClick={() => {
                        setDirty(true);
                        setLines((before) => before.filter((other) => other.key !== line.key));
                      }}
                    >
                      <Trash2 size={17} aria-hidden />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {kind === "journal" ? (
        <dl className="sums" aria-live="polite">
          <dt>Debits</dt>
          <dd>{amount(debits / 100)}</dd>
          <dt>Credits</dt>
          <dd>{amount(credits / 100)}</dd>
          <dt>Difference</dt>
          <dd className={unbalanced ? "worse" : "better"}>{unbalanced ? amount(gap) : "None"}</dd>
          {(unbalanced || debits > 0) && (
            <dd className={`balance-note ${unbalanced ? "worse" : "better"}`}>
              {unbalanced
                ? `${higher} are ${dollars(gap)} higher. Add ${dollars(gap)} in ${lower} or correct a line to save.`
                : "Debits and credits are equal."}
            </dd>
          )}
        </dl>
      ) : (
        <dl className="sums" aria-live="polite">
          {kind === "invoice" && (
            <>
              <dt>Subtotal</dt>
              <dd>{amount(subtotal / 100)}</dd>
              <dt>
                <label htmlFor="entry-tax">Sales tax %</label>
              </dt>
              <dd>
                <input
                  id="entry-tax"
                  className="input"
                  inputMode="decimal"
                  placeholder="0"
                  maxLength={12}
                  value={taxRate}
                  onChange={(event) => {
                    setDirty(true);
                    setTaxRate(event.target.value);
                  }}
                />
                {amount(tax / 100)}
              </dd>
            </>
          )}
          <dt>Total</dt>
          <dd>
            <strong>{amount((subtotal + tax) / 100)}</strong>
          </dd>
        </dl>
      )}
      {adding && partyKind && (
        <PartyDialog
          kind={partyKind}
          onSaved={(id) => {
            setParty(String(id));
            setDirty(true);
          }}
          onClose={() => setAdding(false)}
        />
      )}
    </form>
  );
}
