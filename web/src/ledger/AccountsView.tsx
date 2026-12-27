import { useId, useState } from "react";
import { Dialog } from "../budget/Dialog";
import { Select } from "../budget/Controls";
import { post } from "../api";
import { amount } from "./amounts";
import { Go, useLedger } from "./context";
import { Head } from "./Parts";
import { CASH_FLOW, type Account } from "./types";

/** The chart of accounts, grouped by type. */
export function AccountsView() {
  const { path, basics, reload } = useLedger();
  const [open, setOpen] = useState<{ account?: Account; isDelete?: boolean }>();
  const canSetUp = basics.can_set_up;
  return (
    <>
      <Head
        title="Chart of accounts"
        detail={canSetUp ? "Balances are for all dates." : "Balances are for all dates. Only admins can add or change accounts."}
      >
        <Go view="types" className="button button-quiet">
          Account types
        </Go>
        {canSetUp && (
          <button type="button" className="button" onClick={() => setOpen({})}>
            New account
          </button>
        )}
      </Head>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Number</th>
              <th scope="col">Name</th>
              <th scope="col">Type</th>
              <th className="number">Balance</th>
              {canSetUp && (
                <th>
                  <span className="visually-hidden">Actions</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {basics.accounts.map((account) => (
              <tr key={account.id} className={account.active ? undefined : "is-inactive"}>
                <td>{account.number}</td>
                <td>
                  <Go view="register" params={{ account: account.id }}>
                    {account.name}
                  </Go>
                  {!account.active && " (inactive)"}
                </td>
                <td>{account.type_name}</td>
                <td className="number">{amount(account.balance)}</td>
                {canSetUp && (
                  <td className="number">
                    <span className="item-actions">
                      <button type="button" className="text-button" onClick={() => setOpen({ account })}>
                        Edit<span className="visually-hidden"> {account.name}</span>
                      </button>
                      {!account.role && (
                        <button type="button" className="text-button" onClick={() => setOpen({ account, isDelete: true })}>
                          Delete<span className="visually-hidden"> {account.name}</span>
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
          title={`Delete ${open.account!.name}?`}
          action="Delete"
          onSubmit={() => post(`${path}/accounts/${open.account!.id}/delete`).then(reload)}
          onClose={() => setOpen(undefined)}
        >
          <p>This works only while the account has no transactions.</p>
        </Dialog>
      )}
      {open && !open.isDelete && <AccountDialog account={open.account} onClose={() => setOpen(undefined)} />}
    </>
  );
}

function AccountDialog({ account, onClose }: { account?: Account; onClose: () => void }) {
  const { path, basics, reload } = useLedger();
  const id = useId();
  const [number, setNumber] = useState(account?.number ?? "");
  const [name, setName] = useState(account?.name ?? "");
  const [type, setType] = useState(account?.type_id ?? basics.types.find((known) => known.active && known.base === "expense")?.id ?? 0);
  const [active, setActive] = useState(account?.active ?? true);
  const [cashFlow, setCashFlow] = useState(account?.cash_flow ?? "");
  // Money in the bank is what the statement is about, and the system knows what its own accounts are for.
  const base = basics.types.find((known) => known.id === type)?.base;
  const hasCashFlow = base !== "bank" && !account?.role;
  return (
    <Dialog
      title={account ? "Edit account" : "New account"}
      action="Save"
      onSubmit={() =>
        post(`${path}/accounts${account ? `/${account.id}` : ""}`, {
          number,
          name,
          type_id: type,
          active,
          cash_flow: (hasCashFlow && cashFlow) || null,
        }).then(reload)
      }
      onClose={onClose}
    >
      <div className="pair">
        <div className="form-row">
          <label htmlFor={`${id}number`}>Number</label>
          <input
            id={`${id}number`}
            className="input"
            required
            autoFocus
            maxLength={12}
            value={number}
            onChange={(event) => setNumber(event.target.value)}
          />
        </div>
        <div className="form-row">
          <label htmlFor={`${id}name`}>Name</label>
          <input
            id={`${id}name`}
            className="input"
            required
            maxLength={60}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </div>
      </div>
      <Select label="Type" value={type} onChange={(next) => setType(Number(next))}>
        {basics.types
          .filter((known) => known.active || known.id === type)
          .map((known) => (
            <option key={known.id} value={known.id}>
              {known.name}
            </option>
          ))}
      </Select>
      {hasCashFlow && (
        <Select label="On the cash flow statement" value={cashFlow} onChange={setCashFlow}>
          <option value="">As usual for its type</option>
          {Object.entries(CASH_FLOW).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </Select>
      )}
      {account && (
        <label className="check">
          <input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} />
          Can be chosen for new transactions
        </label>
      )}
    </Dialog>
  );
}
