import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, dollars } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { EntryLink, Field, Pick, span } from "./Parts";
import { Welcome } from "./TimeView";
import type { RetroRow, Run, RunRow } from "./types";

const STATUSES: Record<Run["status"], string> = { draft: "Draft", final: "Finished", voided: "Voided" };

export function RunPill({ status }: { status: Run["status"] }) {
  return <span className={`pill pill-${status}`}>{STATUSES[status]}</span>;
}

/** Every pay run, and the year so far. */
export function RunsView() {
  const { path, basics, revision } = usePay();
  const { data: runs, error } = useLoaded<RunRow[]>(`${path}/runs`, revision);
  const [starting, setStarting] = useState<Run["kind"]>();
  if (basics.is_empty) return <Welcome />;
  if (error) return <p>{explain(error)}</p>;
  if (!runs) return null;
  const codes = new Map(basics.calendars.map((row) => [row.id, row.code]));
  const year = basics.today.slice(0, 4);
  const done = runs.filter((run) => run.status === "final" && run.pay_day.startsWith(year));
  const sum = (add: (run: RunRow) => number) => done.reduce((total, run) => total + Math.round(add(run) * 100), 0) / 100;
  return (
    <>
      <Head title="Pay runs">
        <button data-writes type="button" className="button button-quiet" onClick={() => setStarting("extra")}>
          Bonus or extra pay
        </button>
        <button data-writes type="button" className="button" onClick={() => setStarting("regular")}>
          Start payroll
        </button>
      </Head>
      {done.length > 0 && (
        <dl className="tiles">
          {(
            [
              ["Gross pay", (run) => run.totals.gross],
              ["Net pay", (run) => run.totals.net],
              ["Taxes withheld", (run) => run.totals.taxes],
              ["Total cost", (run) => run.totals.gross + run.totals.employer_taxes + run.totals.contributions],
            ] as [string, (run: RunRow) => number][]
          ).map(([name, add]) => (
            <div key={name} className="tile">
              <dt>{name}</dt>
              <dd>{dollars(sum(add))}</dd>
              <dd className="tile-change">Paid in {year}</dd>
            </div>
          ))}
        </dl>
      )}
      <WaitingRetro />
      {runs.length === 0 ? (
        <p className="empty">
          No pay runs yet. Export the hours in <Go tool="time" view="home">Timekeeping</Go> first, then start payroll for the same
          period.
        </p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Pay run</th>
                <th scope="col">For</th>
                <th scope="col">Pay day</th>
                <th scope="col">Status</th>
                <th className="number">People</th>
                <th className="number">Gross pay</th>
                <th className="number">Net pay</th>
                <th scope="col">Ledger</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id} className={run.status === "voided" ? "is-voided" : undefined}>
                  <td>
                    <Go view="run" params={{ id: run.id }}>
                      {run.label}
                    </Go>
                  </td>
                  <td>{run.kind === "extra" ? "Extra pay" : span(run)}
                    {codes.size > 1 && run.calendar_id !== null && <span className="hint"> {codes.get(run.calendar_id)}</span>}
                  </td>
                  <td>{showDay(run.pay_day)}</td>
                  <td>
                    <RunPill status={run.status} />
                  </td>
                  <td className="number">{run.people}</td>
                  <td className="number">{amount(run.totals.gross)}</td>
                  <td className="number">{amount(run.totals.net)}</td>
                  <td>
                    <EntryLink entry={run.entry} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {starting && <StartDialog kind={starting} runs={runs} onClose={() => setStarting(undefined)} />}
    </>
  );
}

/** Retro pay that isn't paid yet, and whether the next regular paycheck or a separate one pays it. */
function WaitingRetro() {
  const { path, revision, reload } = usePay();
  const { data } = useLoaded<RetroRow[]>(`${path}/retro`, revision);
  const { busy, error, submit } = useSubmit();
  if (!data?.length) return null;
  return (
    <section>
      <div className="section-head">
        <h3>Retro pay to be paid</h3>
      </div>
      <p className="error" role="alert">
        {error}
      </p>
      <div className="table-frame list">
        <table>
          <thead>
            <tr>
              <th scope="col">Employee</th>
              <th scope="col">For</th>
              <th className="number">Pay periods</th>
              <th className="number">Amount</th>
              <th scope="col">Paid with</th>
              <th scope="col" />
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.employee_id}>
                <td>
                  <Go tool="people" view="person" params={{ id: row.employee_id }}>
                    {row.name}
                  </Go>
                </td>
                <td>{span(row)}</td>
                <td className="number">{row.periods}</td>
                <td className="number">{amount(row.amount)}</td>
                <td>
                  {row.run_id ? (
                    <>
                      Separate check in{" "}
                      <Go view="run" params={{ id: row.run_id }}>
                        PR{row.number}
                      </Go>
                    </>
                  ) : (
                    "Next regular paycheck"
                  )}
                </td>
                <td>
                  {row.amount > 0 && (
                    <button data-writes
                      type="button"
                      className="text-button"
                      disabled={busy}
                      onClick={() =>
                        void submit(() => post(`${path}/retro/${row.employee_id}`, { how: row.run_id ? "next" : "separate" }).then(reload))
                      }
                    >
                      {row.run_id ? "Use the next paycheck" : "Use a separate check"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function StartDialog({ kind, runs, onClose }: { kind: Run["kind"]; runs: RunRow[]; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const view = useView();
  const { today } = basics;
  const [calendar, setCalendar] = useState(basics.calendars[0]!.id);
  const periodsOf = (id: number) => basics.calendars.find((row) => row.id === id)!.periods;
  const periods = periodsOf(calendar);
  const runOf = (first: string, id = calendar) =>
    runs.find((run) => run.kind === "regular" && run.status !== "voided" && run.first === first && run.calendar_id === id);
  // The latest period that is over and has no pay run.
  const usualOf = (id: number) => periodsOf(id).find((period) => period.last < today && !runOf(period.first, id)) ?? periodsOf(id)[0]!;
  const usual = usualOf(calendar);
  const [first, setFirst] = useState(usual.first);
  const [payDay, setPayDay] = useState(kind === "extra" ? today : usual.pay_day);
  const taken = kind === "regular" ? runOf(first) : undefined;
  return (
    <Dialog
      title={kind === "extra" ? "Bonus or extra pay" : "Start payroll"}
      action={taken ? `Open ${taken.label}` : "Start"}
      onSubmit={async () => {
        if (taken) return view.go("run", { id: taken.id });
        const made = await post<{ id: number }>(`${path}/runs`, { kind, calendar, first: kind === "extra" ? null : first, pay_day: payDay });
        reload();
        view.go("run", { id: made.id });
      }}
      onClose={onClose}
    >
      {kind === "extra" ? (
        <p>For pay outside a pay period. You add who gets what next. Deductions of a fixed amount per paycheck aren't taken.</p>
      ) : (
        <>
        {basics.calendars.filter((row) => row.active).length > 1 && (
          <Pick
            label="Pay period code"
            value={calendar}
            onChange={(next) => {
              const period = usualOf(Number(next));
              setCalendar(Number(next));
              setFirst(period.first);
              setPayDay(period.pay_day);
            }}
          >
            {basics.calendars
              .filter((row) => row.active)
              .map((row) => (
                <option key={row.id} value={row.id}>
                  {row.code} {row.name}
                </option>
              ))}
          </Pick>
        )}
        <Pick
          label="Pay period"
          value={first}
          onChange={(next) => {
            setFirst(next);
            setPayDay(periods.find((period) => period.first === next)!.pay_day);
          }}
        >
          {periods.map((period) => {
            const run = runOf(period.first);
            return (
              <option key={period.first} value={period.first}>
                {span(period)}
                {run && ` (${run.label}, ${STATUSES[run.status].toLowerCase()})`}
              </option>
            );
          })}
        </Pick>
        </>
      )}
      {taken ? (
        <p className="hint">This pay period has a pay run already.</p>
      ) : (
        <Field label="Pay day" type="date" required value={payDay} onChange={setPayDay} hint="Its year decides which tax tables count." />
      )}
    </Dialog>
  );
}
