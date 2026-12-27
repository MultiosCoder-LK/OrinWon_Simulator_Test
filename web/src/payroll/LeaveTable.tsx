import { amount } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import type { LeaveSummary, Period } from "./types";

/** What is left of a kind of leave, to show next to where it is entered. */
export function leftOf(rows: LeaveSummary[], code: string): string | undefined {
  const row = rows.find((each) => each.code === code);
  if (!row) return undefined;
  if (row.usable_from) return `Can be taken from ${showDay(row.usable_from)}.`;
  return `Balance ${amount(row.balance)} h${row.planned > 0 ? `, less ${amount(row.planned)} h entered for later` : ""}`;
}

/** The leave balances of a pay period, on its timecard. */
export function LeaveTable({ rows, period }: { rows: LeaveSummary[]; period: Period }) {
  if (rows.length === 0) return null;
  const adjusted = rows.some((row) => row.adjusted);
  const planned = rows.some((row) => row.planned);
  const notes = rows.filter((row) => row.usable_from);
  return (
    <section>
      <h3>Leave balances, in hours</h3>
      <div className="table-frame list leave-balances">
        <table>
          <thead>
            <tr>
              <th scope="col">Leave</th>
              <th className="number">Before</th>
              <th className="number">Earned</th>
              <th className="number">Taken</th>
              {adjusted && <th className="number">Adjusted</th>}
              <th className="number">Balance</th>
              {planned && <th className="number">Later</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.code}>
                <td>{row.name}</td>
                <td className="number">{amount(row.before)}</td>
                <td className="number">{amount(row.earned)}</td>
                <td className="number">{amount(row.taken)}</td>
                {adjusted && <td className="number">{amount(row.adjusted)}</td>}
                <td className="number">
                  <strong className={row.balance < 0 ? "worse" : undefined}>{amount(row.balance)}</strong>
                </td>
                {planned && <td className="number">{amount(row.planned)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint">
        Leave for hours worked or per pay period is earned on the period's last day, {showDay(period.last)}.
        {planned && " Later is what is entered for days after this period."}
        {notes.map((row) => ` ${row.name} can be taken from ${showDay(row.usable_from!)}.`)}
      </p>
    </section>
  );
}
