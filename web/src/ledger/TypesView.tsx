import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";
import { Dialog } from "../budget/Dialog";
import { NameField, Select } from "../budget/Controls";
import { post } from "../api";
import { useSubmit } from "../useSubmit";
import { Go, useLedger, useMay } from "./context";
import { Head } from "./Parts";
import type { AccountType } from "./types";

/** The types that accounts can have, and where each puts them on the statements. */
export function TypesView() {
  const { path, basics, reload } = useLedger();
  const { types } = basics;
  const canSetUp = useMay()("full", "types");
  const [open, setOpen] = useState<{ type?: AccountType; isDelete?: boolean }>();
  const { busy, error, submit } = useSubmit();

  function move(index: number, by: 1 | -1) {
    const ids = types.map((type) => type.id);
    [ids[index], ids[index + by]] = [ids[index + by]!, ids[index]!];
    return submit(() => post(`${path}/types/order`, { ids }).then(reload));
  }

  return (
    <>
      <Head
        title="Account types"
        detail={
          canSetUp
            ? "Types group accounts in lists and on the statements. The ones you add get a total of their own there."
            : "Types group accounts in lists and on the statements."
        }
      >
        <Go view="accounts" className="button button-quiet">
          Chart of accounts
        </Go>
        {canSetUp && (
          <button type="button" className="button" onClick={() => setOpen({})}>
            New type
          </button>
        )}
      </Head>
      <p className="error" role="alert">
        {error}
      </p>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              {canSetUp && <th scope="col">Order</th>}
              <th scope="col">Name</th>
              <th scope="col">Place on the statements</th>
              <th scope="col">Normal balance</th>
              <th className="number">Accounts</th>
              {canSetUp && (
                <th>
                  <span className="visually-hidden">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {types.map((type, index) => (
              <tr key={type.id} className={type.active ? undefined : "is-inactive"}>
                {canSetUp && (
                  <td>
                    <span className="movers">
                      <button
                        type="button"
                        className="icon-button"
                        aria-label={`Move ${type.name} up`}
                        disabled={busy || index === 0}
                        onClick={() => void move(index, -1)}
                      >
                        <ArrowUp size={17} aria-hidden />
                      </button>
                      <button
                        type="button"
                        className="icon-button"
                        aria-label={`Move ${type.name} down`}
                        disabled={busy || index === types.length - 1}
                        onClick={() => void move(index, 1)}
                      >
                        <ArrowDown size={17} aria-hidden />
                      </button>
                    </span>
                  </td>
                )}
                <td>
                  {type.name}
                  {!type.active && " (retired)"}
                </td>
                <td>{type.place}</td>
                <td>{type.side}</td>
                <td className="number">{type.accounts}</td>
                {canSetUp && (
                  <td className="number">
                    <span className="item-actions">
                      <button type="button" className="text-button" onClick={() => setOpen({ type })}>
                        Edit<span className="visually-hidden"> {type.name}</span>
                      </button>
                      {!type.standard && type.accounts === 0 && (
                        <button type="button" className="text-button" onClick={() => setOpen({ type, isDelete: true })}>
                          Delete<span className="visually-hidden"> {type.name}</span>
                        </button>
                      )}
                    </span>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open?.isDelete && (
        <Dialog
          title={`Delete ${open.type!.name}?`}
          action="Delete"
          onSubmit={() => post(`${path}/types/${open.type!.id}/delete`).then(reload)}
          onClose={() => setOpen(undefined)}
        >
          <p>No account has this type, so nothing else changes.</p>
        </Dialog>
      )}
      {open && !open.isDelete && <TypeDialog type={open.type} onClose={() => setOpen(undefined)} />}
    </>
  );
}

function TypeDialog({ type, onClose }: { type?: AccountType; onClose: () => void }) {
  const { path, basics, reload } = useLedger();
  const [name, setName] = useState(type?.name ?? "");
  const [base, setBase] = useState(type?.base ?? "expense");
  const [active, setActive] = useState(type?.active ?? true);
  // The system posts to these two by itself.
  const isControl = base === "receivable" || base === "payable";
  return (
    <Dialog
      title={type ? "Edit account type" : "New account type"}
      action="Save"
      onSubmit={() => post(`${path}/types${type ? `/${type.id}` : ""}`, { name, base, active }).then(reload)}
      onClose={onClose}
    >
      <NameField value={name} onChange={setName} placeholder="Payroll costs" />
      {type?.standard ? (
        <p className="hint">This is a standard type, so its place on the statements stays the same: {type.place}.</p>
      ) : (
        <>
          <Select label="Place on the statements" value={base} onChange={setBase}>
            {Object.entries(basics.bases).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
          <p className="hint">
            This also decides whether the normal balance is a debit or a credit. It can't change once they have transactions.
          </p>
        </>
      )}
      {type && !isControl && (
        <label className="check">
          <input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} />
          Can be chosen for accounts
        </label>
      )}
    </Dialog>
  );
}
