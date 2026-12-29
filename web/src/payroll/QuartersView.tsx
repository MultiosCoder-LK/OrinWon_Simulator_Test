import { useState } from "react";
import { explain, post } from "../api";
import { Select } from "../budget/Controls";
import { Dialog } from "../budget/Dialog";
import { amount, dollars } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { Go, usePay } from "./context";
import { Pick, Problems } from "./Parts";
import type { Filed, QuarterList, Schedule } from "./types";

export function FiledPill({ filed, due }: { filed: Filed | null; due: string }) {
  const { today } = usePay().basics;
  if (filed?.changed) return <span className="pill pill-overdue">Changed since filed</span>;
  if (filed) return <span className="pill pill-paid">Filed {showDay(filed.day)}</span>;
  if (due < today) return <span className="pill pill-overdue">Overdue</span>;
  return <span className="pill pill-draft">Not filed</span>;
}

/** The returns of a quarter: Form 941, and one for each state. */
export function QuartersView() {
  const { path, revision } = usePay();
  const view = useView();
  const [choosing, setChoosing] = useState(false);
  const year = view.get("year");
  const quarter = view.get("quarter");
  const query = year && quarter ? `?${new URLSearchParams({ year, quarter })}` : "";
  const { data, error } = useLoaded<QuarterList>(`${path}/quarters${query}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const choice = `${data.year}/${data.quarter}`;
  const choices = data.quarters.some((one) => `${one.year}/${one.quarter}` === choice) ? data.quarters : [data, ...data.quarters];
  return (
    <>
      <Head
        title="Quarterly taxes"
        detail="Worked out from finished pay runs, by pay day. You file these yourself with the IRS and each state. Nothing is sent from here."
      >
        <button data-writes type="button" className="button button-quiet" onClick={() => setChoosing(true)}>
          Deposit schedule
        </button>
      </Head>
      <div className="plan-bar">
        <Select
          label="Quarter"
          value={choice}
          onChange={(next) => {
            const [toYear, toQuarter] = next.split("/");
            view.set({ year: toYear!, quarter: toQuarter! });
          }}
        >
          {choices.map((one) => (
            <option key={`${one.year}/${one.quarter}`} value={`${one.year}/${one.quarter}`}>
              Q{one.quarter} {one.year}, {one.name.replace(/ \d+$/, "")}
            </option>
          ))}
        </Select>
      </div>
      <Problems title="Good to know" items={data.waiting} />
      {data.without_state.length > 0 && (
        <Problems
          title="In no state's return"
          items={data.without_state.map((name) => `${name} has no state. Enter it under Employees.`)}
        />
      )}
      {data.forms.length === 0 ? (
        <p className="empty">
          No finished pay run has a pay day from {data.name}. Once you have run payroll here, the IRS expects a Form 941 for a quarter
          without pay too, unless you told it that you are a seasonal employer or filed a final return.
        </p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Return</th>
                <th scope="col">Report</th>
                <th scope="col">Due</th>
                <th className="number">Taxes</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.forms.map((form) => (
                <tr key={form.form}>
                  <td>
                    <Go view="return" params={{ id: form.form, year: data.year, quarter: data.quarter }}>
                      {form.title}
                    </Go>
                  </td>
                  <td className="about">{form.for}</td>
                  <td>
                    {showDay(form.due)}
                    {!form.confirmed && <span className="hint"> (usual date, check with the state)</span>}
                  </td>
                  <td className="number">{amount(form.total)}</td>
                  <td>
                    <FiledPill filed={form.filed} due={form.due} />{" "}
                    {form.problems.length > data.waiting.length && (
                      <span className="pill">{form.problems.length - data.waiting.length} to check</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {choosing && <ScheduleDialog schedule={data.schedule} onClose={() => setChoosing(false)} />}
    </>
  );
}

function ScheduleDialog({ schedule, onClose }: { schedule: Schedule; onClose: () => void }) {
  const { path, reload } = usePay();
  const [chosen, setChosen] = useState<string>(schedule.chosen);
  return (
    <Dialog
      title="How often you deposit federal taxes"
      action="Save"
      onSubmit={() => post(`${path}/deposits`, { deposits: chosen }).then(reload)}
      onClose={onClose}
    >
      <Pick label="Deposit schedule" value={chosen} onChange={setChosen}>
        <option value="">Work it out from the pay runs here</option>
        <option value="monthly">Monthly</option>
        <option value="semiweekly">Semiweekly</option>
      </Pick>
      <p className="hint">
        The IRS looks at the Form 941 taxes from {showDay(schedule.from)} to {showDay(schedule.to)}. Up to $50,000 is monthly, and more is
        semiweekly. The pay runs here have {dollars(schedule.lookback)} for that time. If you ran payroll somewhere else then, choose the
        schedule yourself.
        {schedule.reached && ` More than $100,000 came together by ${showDay(schedule.reached)}, so the schedule is semiweekly.`}
      </p>
    </Dialog>
  );
}
