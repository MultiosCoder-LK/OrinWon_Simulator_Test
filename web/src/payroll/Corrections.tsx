import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { Downloads, EntryLink, EntryTable, hours, hoursIn, Problems, stamp } from "./Parts";
import type { Cards, TimeChange, Timecard } from "./types";

/** Minutes as hours, with a sign that shows which way they changed. */
function change(minutes: number): string {
  return minutes > 0 ? `+${hours(minutes)}` : minutes < 0 ? `−${hours(-minutes)}` : "";
}

/** What a period's corrected timecards add to what was exported, or take off, and the button to post it. */
export function WaitingCorrections({
  waiting,
  first,
  calendar,
  onPosted,
}: {
  waiting: NonNullable<Cards["waiting"]>;
  first: string;
  calendar: number;
  onPosted: (accounts: string[]) => void;
}) {
  const { path, basics, reload } = usePay();
  const [posting, setPosting] = useState(false);
  const { busy, error, submit } = useSubmit();
  const labor = new Map(basics.labor.map((item) => [item.id, item.name]));
  const toApprove = waiting.people.filter((person) => !person.approved).length;
  return (
    <section className="plan-card">
      <h3>Corrections to post</h3>
      <div className="steps">
        <p>
          {waiting.people.map((person) => person.name).join(", ")} had time corrected after the export. Posting adds the difference to the
          ledger as an entry of its own, and the next pay run picks it up.
        </p>
        {toApprove > 0 && (
          <button data-writes
            type="button"
            className="button button-quiet"
            disabled={busy}
            onClick={() => void submit(() => post(`${path}/approve-all`, { first, calendar }).then(reload))}
          >
            Approve {toApprove} timecard{toApprove === 1 ? "" : "s"}
          </button>
        )}
        <button data-writes type="button" className="button" disabled={waiting.problems.length > 0} onClick={() => setPosting(true)}>
          Post corrections
        </button>
      </div>
      <p className="error" role="alert">
        {error}
      </p>
      <Problems title="Before you can post" items={waiting.problems} />
      {waiting.lines.length === 0 ? (
        <p className="hint">The hours are the same as those that were exported.</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Employee</th>
                <th scope="col">Labor account</th>
                <th scope="col">Kind of pay</th>
                <th className="number">Hours</th>
                <th className="number">Difference in pay</th>
              </tr>
            </thead>
            <tbody>
              {waiting.lines.map((line, index) => (
                <tr key={index}>
                  <td>
                    <Go view="card" params={{ id: line.employee_id, first }}>
                      {line.name}
                    </Go>
                  </td>
                  <td>{labor.get(line.labor_id)}</td>
                  <td>{basics.codes[line.code]}</td>
                  <td className="number">{change(line.minutes)}</td>
                  <td className="number">{amount(line.amount)}</td>
                </tr>
              ))}
              <tr className="total">
                <td>Total</td>
                <td />
                <td />
                <td className="number">{change(hoursIn(waiting.lines, (line) => line.minutes))}</td>
                <td className="number">
                  {amount(waiting.lines.reduce((sum, line) => sum + Math.round(line.amount * 100), 0) / 100)}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
      {posting && (
        <Dialog
          title="Post these corrections?"
          action="Post"
          wide
          onSubmit={async () => {
            const done = await post<{ accounts: string[] }>(`${path}/corrections`, { first, calendar });
            onPosted(done.accounts);
            reload();
          }}
          onClose={() => setPosting(false)}
        >
          <p>
            This journal entry will be posted on {showDay(basics.today)}. The entry of the export and finished pay runs stay as they are.
          </p>
          {waiting.preview.length > 0 && <EntryTable lines={waiting.preview} />}
        </Dialog>
      )}
    </section>
  );
}

/** Exported, corrected and paid hours side by side. */
export function PaidAndCorrected({ rows }: { rows: NonNullable<Timecard["correction"]>["rows"] }) {
  const { basics } = usePay();
  const labor = new Map(basics.labor.map((item) => [item.id, item.name]));
  const total = (of: (row: (typeof rows)[number]) => number) => rows.reduce((sum, row) => sum + of(row), 0);
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">Labor account</th>
            <th scope="col">Kind of pay</th>
            <th className="number">First export</th>
            <th className="number">Posted corrections</th>
            <th className="number">Hours now</th>
            <th className="number">Hours paid</th>
            <th className="number">Paid</th>
            <th className="number">Still to pay</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              <td>{labor.get(row.labor_id)}</td>
              <td>{basics.codes[row.code]}</td>
              <td className="number">{hours(row.exported)}</td>
              <td className="number">{change(row.corrected)}</td>
              <td className="number">{hours(row.now)}</td>
              <td className="number">{hours(row.paid)}</td>
              <td className="number">{amount(row.paid_amount)}</td>
              <td className="number">{amount(row.left_amount)}</td>
            </tr>
          ))}
          <tr className="total">
            <td>Total</td>
            <td />
            <td className="number">{hours(hoursIn(rows, (row) => row.exported))}</td>
            <td className="number">{change(hoursIn(rows, (row) => row.corrected))}</td>
            <td className="number">{hours(hoursIn(rows, (row) => row.now))}</td>
            <td className="number">{hours(hoursIn(rows, (row) => row.paid))}</td>
            <td className="number">{amount(total((row) => Math.round(row.paid_amount * 100)) / 100)}</td>
            <td className="number">{amount(total((row) => Math.round(row.left_amount * 100)) / 100)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

/** One shift per line. A line may break before the labor account, but not inside the times. */
function shifts(text: string): string {
  return text.replaceAll(", ", "\n").replaceAll(" AM", "\u00a0AM").replaceAll(" PM", "\u00a0PM").replaceAll("–", "\u2060–\u2060");
}

/** Each change with who made it, why, and where its difference went. */
export function ChangeList({ changes, withNames = false }: { changes: TimeChange[]; withNames?: boolean }) {
  return (
    <div className="table-frame list changes">
      <table>
        <thead>
          <tr>
            {withNames && <th scope="col">Employee</th>}
            <th scope="col">Day</th>
            <th scope="col">Before</th>
            <th scope="col">After</th>
            <th scope="col">Reason</th>
            <th scope="col">Corrected by</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {changes.map((one) => (
            <tr key={one.id}>
              {withNames && (
                <td>
                  <Go view="card" params={{ id: one.employee_id, first: one.first }}>
                    {one.name}
                  </Go>
                </td>
              )}
              <td>{showDay(one.day)}</td>
              <td className="shifts">{shifts(one.before)}</td>
              <td className="shifts">{shifts(one.after)}</td>
              <td className="about">{one.reason}</td>
              <td>
                {one.who}
                <br />
                <span className="hint">{stamp(one.at)}</span>
              </td>
              <td>
                {one.runs.length > 0 ? (
                  <span className="pill pill-paid">In {one.runs.join(", ")}</span>
                ) : one.posted ? (
                  <span className="pill pill-partial">{one.entry ? "For the next run" : "No difference"}</span>
                ) : (
                  <span className="pill pill-draft">Not posted</span>
                )}
                {one.entry && (
                  <>
                    <br />
                    <EntryLink entry={one.entry} />
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The history of all corrections. */
export function CorrectionsView() {
  const { path, revision } = usePay();
  const { data, error } = useLoaded<TimeChange[]>(`${path}/corrections`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head title="Time corrections" detail="Every change of time after it was exported. Nothing here can be edited or deleted.">
        {data.length > 0 && <Downloads from="corrections/file" params={{}} />}
      </Head>
      {data.length === 0 ? (
        <p className="empty">
          No exported time was corrected yet. To correct some, open the timecard under <Go view="home">Timecards</Go> and choose Correct
          next to the day.
        </p>
      ) : (
        <ChangeList changes={data} withNames />
      )}
    </>
  );
}
