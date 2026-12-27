import { Check } from "lucide-react";
import { Select } from "../budget/Controls";
import { explain } from "../api";
import { useLoaded } from "../useLoaded";
import { amount } from "./amounts";
import { Go, useLedger, useView } from "./context";
import { showDay } from "./days";
import { AccountOptions, Export, Head, PeriodPicker } from "./Parts";
import type { Register } from "./types";

/** Every line of one account, with the balance after each. This is where a report's numbers lead. */
export function RegisterView() {
  const { basics } = useLedger();
  const view = useView();
  const account = view.get("account") || String(basics.accounts[0]?.id ?? "");
  const period = { first: view.get("first"), last: view.get("last") };
  const known = basics.accounts.find((candidate) => String(candidate.id) === account);
  return (
    <>
      <Head title={known ? `${known.number} ${known.name}` : "Account register"} detail={known?.type_name}>
        {account && (
          <Go view="reconcile" params={{ account }} className="button button-quiet">
            Reconcile
          </Go>
        )}
        <Export from="register/export" params={{ account, ...period }} />
      </Head>
      <div className="plan-bar">
        <Select label="Account" value={account} onChange={(next) => view.set({ account: next })}>
          <AccountOptions chosen={account} />
        </Select>
        <PeriodPicker any value={period} onChange={view.set} />
      </div>
      <Lines search={new URLSearchParams(Object.entries({ account, ...period }).filter(([, value]) => value)).toString()} />
    </>
  );
}

function Lines({ search }: { search: string }) {
  const { path, revision } = useLedger();
  const { data, error } = useLoaded<Register>(`${path}/register?${search}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <div className="table-frame list" tabIndex={0} role="region" aria-label={data.name}>
      <table>
        <thead>
          <tr>
            <th scope="col">Transaction</th>
            <th scope="col">Date</th>
            <th scope="col">Name</th>
            <th scope="col">Memo</th>
            <th className="number">Debit</th>
            <th className="number">Credit</th>
            <th className="number">Balance</th>
            <th scope="col">Reconciled</th>
          </tr>
        </thead>
        <tbody>
          <tr className="total">
            <td colSpan={6}>Opening balance</td>
            <td className="number">{amount(data.opening)}</td>
            <td />
          </tr>
          {data.lines.map((line, index) => (
            <tr key={index}>
              <td>
                <Go view="transaction" params={{ id: line.id }}>
                  {line.label}
                </Go>
              </td>
              <td>{showDay(line.day)}</td>
              <td>{line.party}</td>
              <td className="memo">{line.memo}</td>
              <td className="number">{amount(line.debit)}</td>
              <td className="number">{amount(line.credit)}</td>
              <td className="number">{amount(line.balance)}</td>
              <td className="better">{line.reconciled && <Check size={18} role="img" aria-label="Yes" />}</td>
            </tr>
          ))}
          <tr className="total">
            <td colSpan={6}>Closing balance</td>
            <td className="number">{amount(data.closing)}</td>
            <td />
          </tr>
        </tbody>
      </table>
    </div>
  );
}
