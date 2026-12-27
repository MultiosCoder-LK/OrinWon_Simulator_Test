import { explain } from "../api";
import { useLoaded } from "../useLoaded";
import { amount } from "./amounts";
import { Go, useLedger, useView } from "./context";
import { showDay } from "./days";
import { Head } from "./Parts";
import type { CashLine } from "./types";

/** The transactions behind one line of the cash flow statement. */
export function CashView() {
  const { path, revision } = useLedger();
  const view = useView();
  const period = { first: view.get("first"), last: view.get("last") };
  const { data, error } = useLoaded<CashLine>(
    `${path}/cash?${new URLSearchParams({ line: view.get("line"), ...period })}`,
    revision,
  );
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head title={data.name} detail={data.period}>
        <Go view="report" params={{ name: "cash", ...period }} className="button button-quiet">
          Cash flow statement
        </Go>
      </Head>
      <div className="table-frame list" tabIndex={0} role="region" aria-label={data.name}>
        <table>
          <thead>
            <tr>
              <th scope="col">Transaction</th>
              <th scope="col">Date</th>
              <th scope="col">Name</th>
              <th scope="col">Memo</th>
              <th className="number">Cash in or (out)</th>
            </tr>
          </thead>
          <tbody>
            {data.rows.map((row) => (
              <tr key={row.id}>
                <td>
                  <Go view="transaction" params={{ id: row.id }}>
                    {row.label}
                  </Go>
                </td>
                <td>{showDay(row.day)}</td>
                <td>{row.party}</td>
                <td className="memo">{row.memo}</td>
                <td className="number">{amount(row.amount)}</td>
              </tr>
            ))}
            <tr className="total">
              <td colSpan={4}>Total</td>
              <td className="number">{amount(data.total)}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </>
  );
}
