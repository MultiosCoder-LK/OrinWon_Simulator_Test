import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, dollars } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { Go, usePay } from "./context";
import { EntryLink, Field, Pick, span } from "./Parts";
import { Welcome } from "./TimeView";
import type { Run, RunRow } from "./types";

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
  const year = basics.today.slice(0, 4);
  const done = runs.filter((run) => run.status === "final" && run.pay_day.startsWith(year));
  const sum = (add: (run: RunRow) => number) => done.reduce((total, run) => total + Math.round(add(run) * 100), 0) / 100;
  return (
    <>
      <Head title="Pay runs">
        <button type="button" className="button button-quiet" onClick={() => setStarting("extra")}>
          Bonus or extra pay
        </button>
        <button type="button" className="button" onClick={() => setStarting("regular")}>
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
                  <td>{run.kind === "extra" ? "Extra pay" : span(run)}</td>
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

function StartDialog({ kind, runs, onClose }: { kind: Run["kind"]; runs: RunRow[]; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const view = useView();
  const { periods, today } = basics;
  const runOf = (first: string) => runs.find((run) => run.kind === "regular" && run.status !== "voided" && run.first === first);
  // The latest period that is over and has no pay run.
  const usual = periods.find((period) => period.last < today && !runOf(period.first)) ?? periods[0]!;
  const [first, setFirst] = useState(usual.first);
  const [payDay, setPayDay] = useState(kind === "extra" ? today : usual.pay_day);
  const taken = kind === "regular" ? runOf(first) : undefined;
  return (
    <Dialog
      title={kind === "extra" ? "Bonus or extra pay" : "Start payroll"}
      action={taken ? `Open ${taken.label}` : "Start"}
      onSubmit={async () => {
        if (taken) return view.go("run", { id: taken.id });
        const made = await post<{ id: number }>(`${path}/runs`, { kind, first: kind === "extra" ? null : first, pay_day: payDay });
        reload();
        view.go("run", { id: made.id });
      }}
      onClose={onClose}
    >
      {kind === "extra" ? (
        <p>For pay outside a pay period. You add who gets what next. Deductions of a fixed amount per paycheck aren't taken.</p>
      ) : (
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
      )}
      {taken ? (
        <p className="hint">This pay period has a pay run already.</p>
      ) : (
        <Field label="Pay day" type="date" required value={payDay} onChange={setPayDay} hint="Its year decides which tax tables count." />
      )}
    </Dialog>
  );
}
