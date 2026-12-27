import { useState } from "react";
import { explain, post } from "../api";
import { Select } from "../budget/Controls";
import { amount } from "../ledger/amounts";
import { useView } from "../ledger/context";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { CardTables } from "./CardView";
import { Go, usePay } from "./context";
import { clock, LaborOptions, PeriodSelect, span, stamp } from "./Parts";
import { EnrollmentTable } from "./Enrollments";
import { MyLeave } from "./LeaveView";
import type { CheckRow, Enrollment, MyCard } from "./types";
import { MyW2List } from "./W2sView";

/** Punching in and out, for whoever is logged in. */
export function ClockCard() {
  const { path, basics, revision, reload } = usePay();
  const [labor, setLabor] = useState("");
  const { data } = useLoaded<MyCard>(`${path}/me`, revision);
  const { busy, error, submit } = useSubmit();
  if (!data?.hourly) return null;

  const { now, card } = data;
  const chosen = labor || String(now?.labor_id ?? card.labor_id);
  const moves = now !== null && chosen !== String(now.labor_id);
  function punch(to: string | null) {
    return submit(async () => {
      await post(`${path}/me/punch`, { labor: to && Number(to) });
      setLabor("");
      reload();
    });
  }
  return (
    <section className="plan-card">
      <div className="clock">
        <div className="clock-now">
          <span className="hint">{basics.me!.name}</span>
          <strong>{now ? `Clocked in since ${clock(now.starts.slice(11, 16))}` : "Clocked out"}</strong>
          {now && <span className="hint">{now.labor}</span>}
        </div>
        <Select label="Labor account" value={chosen} onChange={setLabor}>
          <LaborOptions chosen={chosen} />
        </Select>
        {moves && (
          <button type="button" className="button" disabled={busy} onClick={() => void punch(chosen)}>
            Switch labor account
          </button>
        )}
        <button
          type="button"
          className={moves ? "button button-quiet" : "button"}
          disabled={busy}
          onClick={() => void punch(now ? null : chosen)}
        >
          {now ? "Punch out" : "Punch in"}
        </button>
      </div>
      <p className="error" role="alert">
        {error}
      </p>
    </section>
  );
}

/** Someone's own timecard, which they can read and approve. */
export function MyTime() {
  const { path, basics, revision, reload } = usePay();
  const view = useView();
  const current = basics.periods.find((period) => period.first <= basics.today) ?? basics.periods[0]!;
  const first = view.get("first") || current.first;
  const { data, error } = useLoaded<MyCard>(`${path}/me?first=${first}`, revision);
  const { busy, error: problem, submit } = useSubmit();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const { card } = data;
  const mine = card.approvals.employee;
  return (
    <>
      <ClockCard />
      <Head title="My timecard" detail={mine && `You approved it, ${stamp(mine.at)}.`}>
        <PeriodSelect value={first} onChange={(next) => view.set({ first: next })} />
        {!card.exported && (
          <button
            type="button"
            className="button button-quiet"
            disabled={busy}
            onClick={() => void submit(() => post(`${path}/me/approve`, { first, approved: !mine }).then(reload))}
          >
            {mine ? "Take back my approval" : "Approve my timecard"}
          </button>
        )}
      </Head>
      <p className="error" role="alert">
        {problem}
      </p>
      <CardTables card={card} />
      <p className="hint">Ask an admin to correct a punch or add leave.</p>
      <MyLeave />
    </>
  );
}

export function MyPay() {
  const { path, revision } = usePay();
  const { data, error } = useLoaded<CheckRow[]>(`${path}/me/pay`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head title="My pay" />
      <CheckTable rows={data} />
      <MyBenefits />
      <MyW2List />
    </>
  );
}

/** What someone is enrolled in now or soon. */
function MyBenefits() {
  const { path, basics } = usePay();
  const { data } = useLoaded<Enrollment[]>(`${path}/me/benefits`);
  if (!data?.length) return null;
  return (
    <section>
      <h3>My benefits and deductions</h3>
      <EnrollmentTable rows={data} today={basics.today} />
    </section>
  );
}

export function CheckTable({ rows }: { rows: CheckRow[] }) {
  if (rows.length === 0) return <p className="empty">No paychecks yet.</p>;
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">Pay day</th>
            <th scope="col">For</th>
            <th scope="col">Pay run</th>
            <th className="number">Gross pay</th>
            <th className="number">Net pay</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>
                <Go tool="payroll" view="statement" params={{ id: row.id }}>
                  {showDay(row.pay_day)}
                </Go>
              </td>
              <td>{span(row)}</td>
              <td>PR{row.number}</td>
              <td className="number">{amount(row.gross)}</td>
              <td className="number">{amount(row.net)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
