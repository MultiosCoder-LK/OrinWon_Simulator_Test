import { useId, useState } from "react";
import { Dialog } from "../budget/Dialog";
import { post } from "../api";
import { useSubmit } from "../useSubmit";
import { amount, dollars } from "./amounts";
import { Go, useLedger, useMay, useView } from "./context";
import { Results } from "./ListView";
import { Head } from "./Parts";
import { VendorTax } from "./VendorTax";
import { PARTIES, type Party, type PartyKind } from "./types";

export function PartiesView({ kind }: { kind: PartyKind }) {
  const { basics } = useLedger();
  const view = useView();
  const may = useMay();
  const [text, setText] = useState("");
  const [showsAll, setShowsAll] = useState(false);
  const { name, plural } = PARTIES[kind];
  const wanted = text.trim().toLowerCase();
  const everyone = basics.parties.filter((party) => party.kind === kind);
  const shown = everyone.filter(
    (party) => (showsAll || party.active) && `${party.name} ${party.email}`.toLowerCase().includes(wanted),
  );
  return (
    <>
      <Head title={plural}>
        <button data-writes type="button" className="button" onClick={() => view.set({ add: 1 })}>
          New {name.toLowerCase()}
        </button>
      </Head>
      <div className="plan-bar">
        <label className="pick grow">
          <span className="pick-label">Search</span>
          <input
            type="search"
            className="input"
            placeholder="Name or email address"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        {everyone.some((party) => !party.active) && (
          <label className="check">
            <input type="checkbox" checked={showsAll} onChange={(event) => setShowsAll(event.target.checked)} />
            Show inactive
          </label>
        )}
      </div>
      {shown.length === 0 ? (
        <p className="empty">{everyone.length === 0 ? `No ${plural.toLowerCase()} yet.` : "Nobody matches."}</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
                <th scope="col">Phone</th>
                <th scope="col">Terms</th>
                <th className="number">{kind === "customer" ? "Owes you" : "You owe"}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((party) => (
                <tr key={party.id}>
                  <td>
                    <Go view="party" params={{ id: party.id }}>
                      {party.name}
                    </Go>
                    {!party.active && " (inactive)"}
                  </td>
                  <td>{party.email}</td>
                  <td>{party.phone}</td>
                  <td>{terms(party.terms_days)}</td>
                  <td className="number">{amount(party.balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {view.get("add") && may("full", kind) && (
        <PartyDialog kind={kind} onSaved={(id) => view.go("party", { id })} onClose={() => view.set({ add: null })} />
      )}
    </>
  );
}

function terms(days: number): string {
  return days === 0 ? "On receipt" : `${days} days`;
}

/** One customer or vendor, with everything that happened with them. */
export function PartyView({ id }: { id: string }) {
  const { path, basics, reload } = useLedger();
  const view = useView();
  const may = useMay();
  const [editing, setEditing] = useState(false);
  const { busy, error, submit } = useSubmit();
  const party = basics.parties.find((known) => String(known.id) === id);
  if (!party || !may("read", party.kind)) return <p className="empty">They aren't in the list any more, or you don't have access to them.</p>;
  const isCustomer = party.kind === "customer";

  return (
    <article className={may("full", party.kind) ? "record" : "record read-only"}>
      <Head title={party.name} detail={`${PARTIES[party.kind].name}${party.active ? "" : ", inactive"}`}>
        <Go view="new" params={{ kind: isCustomer ? "invoice" : "bill", party: id }} className="button">
          {isCustomer ? "New invoice" : "Enter bill"}
        </Go>
        <Go view="new" params={{ kind: isCustomer ? "payment" : "bill_payment", party: id }} className="button button-quiet">
          {isCustomer ? "Receive payment" : "Pay bills"}
        </Go>
        <button data-writes type="button" className="button button-quiet" onClick={() => setEditing(true)}>
          Edit
        </button>
        <button data-writes
          type="button"
          className="button button-quiet"
          disabled={busy}
          onClick={() =>
            void submit(async () => {
              if (!window.confirm(`Delete ${party.name}?`)) return;
              await post(`${path}/parties/${id}/delete`);
              reload();
              view.go("parties", { kind: party.kind }, true);
            })
          }
        >
          Delete
        </button>
      </Head>
      <p className="error" role="alert">
        {error}
      </p>
      <section className="plan-card">
        <dl className="facts">
          <div>
            <dt>{isCustomer ? "Owes you" : "You owe"}</dt>
            <dd>
              <strong>{dollars(party.balance)}</strong>
            </dd>
          </div>
          <div>
            <dt>Terms</dt>
            <dd>{terms(party.terms_days)}</dd>
          </div>
          {(["email", "phone", "address"] as const).map(
            (field) =>
              party[field] && (
                <div key={field}>
                  <dt>{field[0]!.toUpperCase() + field.slice(1)}</dt>
                  <dd className="lines">{party[field]}</dd>
                </div>
              ),
          )}
        </dl>
      </section>
      {!isCustomer && <VendorTax id={party.id} />}
      {may("read", "invoice", "payment", "bill", "bill_payment", "journal") && (
        <>
          <h3>Transactions</h3>
          <Results filters={{ party: id }} page={Number(view.get("page")) || 1} onPage={(page) => view.set({ page })} />
        </>
      )}
      {editing && <PartyDialog kind={party.kind} party={party} onClose={() => setEditing(false)} />}
    </article>
  );
}

export function PartyDialog({
  kind,
  party,
  onSaved,
  onClose,
}: {
  kind: PartyKind;
  party?: Party;
  onSaved?: (id: number) => void;
  onClose: () => void;
}) {
  const { path, reload } = useLedger();
  const id = useId();
  const [typed, setTyped] = useState({
    name: party?.name ?? "",
    email: party?.email ?? "",
    phone: party?.phone ?? "",
    address: party?.address ?? "",
    terms_days: String(party?.terms_days ?? 30),
    active: party?.active ?? true,
  });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const { name } = PARTIES[kind];
  return (
    <Dialog
      title={party ? `Edit ${name.toLowerCase()}` : `New ${name.toLowerCase()}`}
      action="Save"
      onSubmit={async () => {
        const saved = await post<{ id: number }>(`${path}/parties${party ? `/${party.id}` : ""}`, {
          ...typed,
          kind,
          terms_days: Number(typed.terms_days),
        });
        reload();
        onSaved?.(saved.id);
      }}
      onClose={onClose}
    >
      <div className="form-row">
        <label htmlFor={`${id}name`}>Name</label>
        <input
          id={`${id}name`}
          className="input"
          required
          autoFocus
          maxLength={100}
          value={typed.name}
          onChange={(event) => change({ name: event.target.value })}
        />
      </div>
      <div className="pair">
        <div className="form-row">
          <label htmlFor={`${id}email`}>Email</label>
          <input
            id={`${id}email`}
            className="input"
            maxLength={200}
            value={typed.email}
            onChange={(event) => change({ email: event.target.value })}
          />
        </div>
        <div className="form-row">
          <label htmlFor={`${id}phone`}>Phone</label>
          <input
            id={`${id}phone`}
            className="input"
            maxLength={200}
            value={typed.phone}
            onChange={(event) => change({ phone: event.target.value })}
          />
        </div>
      </div>
      <div className="form-row">
        <label htmlFor={`${id}address`}>Address</label>
        <textarea
          id={`${id}address`}
          className="input"
          rows={3}
          maxLength={1000}
          value={typed.address}
          onChange={(event) => change({ address: event.target.value })}
        />
      </div>
      <div className="form-row">
        <label htmlFor={`${id}terms`}>Days to pay</label>
        <input
          id={`${id}terms`}
          className="input"
          type="number"
          min={0}
          max={365}
          required
          value={typed.terms_days}
          onChange={(event) => change({ terms_days: event.target.value })}
        />
      </div>
      {party && (
        <label className="check">
          <input type="checkbox" checked={typed.active} onChange={(event) => change({ active: event.target.checked })} />
          Can be chosen for new transactions
        </label>
      )}
    </Dialog>
  );
}
