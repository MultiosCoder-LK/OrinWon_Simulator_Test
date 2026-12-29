import { explain, post } from "../api";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { useRights } from "../rights";
import { Book, placeOf, usePay } from "./context";
import type { Accounts } from "./types";

const COSTS = ["expense", "cost_of_sales", "other_expense"];

/** Where each kind of posting goes. An admin can point it at another account. */
export function AccountsView() {
  const { path, revision, reload } = usePay();
  const { may } = useRights();
  const { data, error } = useLoaded<Accounts>(`${path}/accounts`, revision);
  const { busy, error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head
        title="Ledger accounts"
        detail="Accounts are created the first time they are needed. You can choose another one, which counts from then on."
      />
      <p className="error" role="alert">
        {problem}
      </p>
      {data.mapped.length === 0 ? (
        <p className="empty">None yet. Exporting time or finishing a pay run creates them.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">What is posted</th>
                <th scope="col">Goes to</th>
                <th scope="col" />
              </tr>
            </thead>
            <tbody>
              {data.mapped.map((row) => {
                const fits = COSTS.includes(row.type) ? COSTS : [row.type];
                return (
                  <tr key={row.key}>
                    <td>{row.for}</td>
                    <td>
                      <select
                        className="input"
                        aria-label={`Account for ${row.for}`}
                        disabled={busy || !may("full", placeOf("payroll", "accounts"))}
                        value={row.account_id}
                        onChange={(event) =>
                          void submit(() =>
                            post(`${path}/accounts`, { key: row.key, account_id: Number(event.target.value) }).then(reload),
                          )
                        }
                      >
                        {data.accounts
                          .filter((account) => account.id === row.account_id || fits.includes(account.type))
                          .map((account) => (
                            <option key={account.id} value={account.id}>
                              {account.number} {account.name}
                            </option>
                          ))}
                      </select>
                    </td>
                    <td>
                      <Book view="register" params={{ account: row.account_id }}>
                        Transactions
                      </Book>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
