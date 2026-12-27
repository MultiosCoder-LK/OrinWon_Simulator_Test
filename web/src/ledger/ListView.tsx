import { useEffect, useState } from "react";
import { Select } from "../budget/Controls";
import { explain } from "../api";
import { useLoaded } from "../useLoaded";
import { amount } from "./amounts";
import { Go, useLedger, useView } from "./context";
import { showDay } from "./days";
import { Export, Head, PartyLink, PeriodPicker, StatusPill } from "./Parts";
import { KINDS, type Kind, type TransactionList, type TransactionRow } from "./types";

const DOCUMENT = { "": "All", unpaid: "Unpaid", overdue: "Overdue", paid: "Paid", voided: "Voided" };
const OTHER = { "": "All", posted: "Posted", voided: "Voided" };

/** Transactions of one kind or all, with filters that stay in the address. */
export function ListView() {
  const view = useView();
  const kind = view.get("kind") as Kind | "";
  const known = kind in KINDS ? KINDS[kind as Kind] : undefined;
  const [text, setText] = useState(view.get("q"));
  const { set } = view;

  // Another list starts with its own search.
  const inAddress = view.get("q");
  useEffect(() => setText(inAddress), [inAddress, kind]);
  useEffect(() => {
    if (text === inAddress) return;
    const timer = setTimeout(() => set({ q: text, page: null }), 250);
    return () => clearTimeout(timer);
    // `set` is new each time, and must not start the wait again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text]);

  const statuses = kind === "invoice" || kind === "bill" ? DOCUMENT : kind ? OTHER : { ...DOCUMENT, ...OTHER };
  const filters = {
    kind,
    status: view.get("status"),
    q: inAddress,
    first: view.get("first"),
    last: view.get("last"),
    party: view.get("party"),
  };
  return (
    <>
      <Head title={known?.plural ?? "Transactions"}>
        <Export from="transactions-export" params={filters} />
        {known && (
          <Go view="new" params={{ kind }} className="button">
            New {known.name.toLowerCase()}
          </Go>
        )}
      </Head>
      <div className="plan-bar">
        <label className="pick grow">
          <span className="pick-label">Search</span>
          <input
            type="search"
            className="input"
            placeholder="Number, name, reference or memo"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <Select label="Status" value={filters.status} onChange={(status) => set({ status, page: null })}>
          {Object.entries(statuses).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Select>
        <PeriodPicker
          any
          value={{ first: filters.first, last: filters.last }}
          onChange={(period) => set({ ...period, page: null })}
        />
      </div>
      <Results filters={filters} page={Number(view.get("page")) || 1} onPage={(page) => set({ page })} />
    </>
  );
}

export function Results({
  filters,
  page,
  onPage,
}: {
  filters: Record<string, string>;
  page: number;
  onPage: (page: number) => void;
}) {
  const { path, revision } = useLedger();
  const search = new URLSearchParams(Object.entries(filters).filter(([, value]) => value));
  search.set("page", String(page));
  const { data, error } = useLoaded<TransactionList>(`${path}/transactions?${search}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  if (data.count === 0) return <p className="empty">Nothing here yet.</p>;
  const pages = Math.ceil(data.count / data.page_size);
  return (
    <>
      <TransactionTable rows={data.rows} showsKind={!filters.kind} showsParty={!filters.party} />
      <footer className="list-foot">
        <span>
          {data.count.toLocaleString("en-US")} in this list, {amount(data.total)} in total
          {data.open > 0 && `, ${amount(data.open)} still to pay`}
        </span>
        {pages > 1 && (
          <span className="pages">
            <button type="button" className="button button-quiet" disabled={page <= 1} onClick={() => onPage(page - 1)}>
              Newer
            </button>
            Page {page} of {pages}
            <button type="button" className="button button-quiet" disabled={page >= pages} onClick={() => onPage(page + 1)}>
              Older
            </button>
          </span>
        )}
      </footer>
    </>
  );
}

export function TransactionTable({
  rows,
  showsKind = true,
  showsParty = true,
}: {
  rows: TransactionRow[];
  showsKind?: boolean;
  showsParty?: boolean;
}) {
  const showsDue = rows.some((row) => row.due);
  return (
    <div className="table-frame list" tabIndex={0} role="region" aria-label="Transactions">
      <table>
        <thead>
          <tr>
            <th scope="col">Number</th>
            {showsKind && <th scope="col">Kind</th>}
            <th scope="col">Date</th>
            {showsParty && <th scope="col">Name</th>}
            <th scope="col">Memo</th>
            {showsDue && <th scope="col">Due</th>}
            <th scope="col">Status</th>
            <th scope="col" className="number">
              Total
            </th>
            {showsDue && (
              <th scope="col" className="number">
                Still to pay
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className={row.status === "voided" ? "is-voided" : undefined}>
              <td>
                <Go view="transaction" params={{ id: row.id }}>
                  {row.label}
                </Go>
              </td>
              {showsKind && <td>{KINDS[row.kind].name}</td>}
              <td>{showDay(row.day)}</td>
              {showsParty && (
                <td>
                  <PartyLink id={row.party_id} name={row.party} />
                </td>
              )}
              <td className="memo">{row.memo || row.reference}</td>
              {showsDue && <td>{showDay(row.due)}</td>}
              <td>
                <StatusPill status={row.status} />
              </td>
              <td className="number">{amount(row.total)}</td>
              {showsDue && <td className="number">{row.open ? amount(row.open) : ""}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
