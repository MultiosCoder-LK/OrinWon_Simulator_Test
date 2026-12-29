import { Printer } from "lucide-react";
import { explain } from "../api";
import { amount, dollars } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { useLoaded } from "../useLoaded";
import { Go, usePay } from "./context";
import { span } from "./Parts";
import { describe, PARTS } from "./RunView";
import type { Part, Statement, Sums } from "./types";

const TOTALS: Record<Part, keyof Sums> = {
  pay: "gross",
  deduction: "deductions",
  tax: "taxes",
  employer_tax: "employer_taxes",
  contribution: "contributions",
};

/** One pay statement, which prints on a page of its own. */
export function StatementView({ id }: { id: string }) {
  const { path, basics } = usePay();
  const { data, error } = useLoaded<Statement>(`${path}/statements/${encodeURIComponent(id)}`);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const { run } = data;
  return (
    <article className="plan-card paystub">
      <div className="view-head">
        <div>
          <strong>{data.company}</strong>
          <h2>Pay statement{run.status === "voided" && " (voided)"}</h2>
        </div>
        <div className="view-actions paystub-actions">
          {basics.sees_everyone && (
            <Go view="run" params={{ id: run.id }} className="button button-quiet">
              {run.label}
            </Go>
          )}
          <button type="button" className="button button-quiet with-icon" onClick={() => window.print()}>
            <Printer size={18} aria-hidden />
            Print
          </button>
        </div>
      </div>
      <dl className="facts">
        <div>
          <dt>Employee</dt>
          <dd>
            {data.name} ({data.number})
          </dd>
          <dd className="lines">{data.address}</dd>
        </div>
        <div>
          <dt>{run.kind === "extra" ? "For" : "Pay period"}</dt>
          <dd>{run.kind === "extra" ? "Extra pay" : span(run)}</dd>
        </div>
        <div>
          <dt>Pay day</dt>
          <dd>{showDay(run.pay_day)}</dd>
        </div>
        <div>
          <dt>Net pay</dt>
          <dd className="paystub-net">{dollars(data.net)}</dd>
        </div>
      </dl>
      {(Object.keys(PARTS) as Part[]).map((part) => {
        const lines = data.lines.filter((line) => line.part === part);
        if (lines.length === 0) return null;
        return (
          <section key={part}>
            <h3>{PARTS[part]}</h3>
            <div className="table-frame list">
              <table>
                <thead>
                  <tr>
                    <th scope="col">What</th>
                    <th scope="col" />
                    <th className="number">This time</th>
                    <th className="number">Year to date</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((line, index) => (
                    <tr key={index}>
                      <td>{line.name}</td>
                      <td className="hint">{describe(line)}</td>
                      <td className="number">{amount(line.amount)}</td>
                      {/* A kind of pay with several rates has one total for the year. */}
                      <td className="number">
                        {lines.findIndex((other) => other.code === line.code) === index && amount(line.year ?? 0)}
                      </td>
                    </tr>
                  ))}
                  <tr className="total">
                    <td>Total</td>
                    <td />
                    <td className="number">{amount(data[TOTALS[part]])}</td>
                    <td className="number">{amount(data.year[TOTALS[part]])}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
        );
      })}
      {data.leave.length > 0 && (
        <section>
          <h3>Leave, in hours</h3>
          <div className="table-frame list">
            <table>
              <thead>
                <tr>
                  <th scope="col">Leave</th>
                  <th className="number">Earned</th>
                  <th className="number">Taken</th>
                  <th className="number">Balance on {showDay(run.last)}</th>
                </tr>
              </thead>
              <tbody>
                {data.leave.map((row) => (
                  <tr key={row.name}>
                    <td>{row.name}</td>
                    <td className="number">{amount(row.earned)}</td>
                    <td className="number">{amount(row.taken)}</td>
                    <td className="number">{amount(row.balance)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {(data.for_return.premium > 0 || data.for_return.tips > 0) && (
        <p>
          For your tax return, this year so far:{" "}
          {[
            data.for_return.tips > 0 && `${dollars(data.for_return.tips)} of tips`,
            data.for_return.premium > 0 && `${dollars(data.for_return.premium)} of qualified overtime premium`,
          ]
            .filter(Boolean)
            .join(" and ")}
          . Your W-2 has the final amounts.
        </p>
      )}
      <p className="hint">
        Net pay this year: {dollars(data.year.net)}. Employer taxes and contributions are paid on top of the gross pay.
      </p>
    </article>
  );
}
