import { useState } from "react";
import { post } from "../api";
import { useView } from "../ledger/context";
import { Head } from "../ledger/Parts";
import { Go, usePay } from "../payroll/context";
import { useSubmit } from "../useSubmit";
import { JobFields, PayFields, PersonalFields, sendJob, sendPersonal, startJob, startPersonal } from "./forms";

/** Adds someone. Timekeeping and payroll have them right away. */
export function HireView() {
  const { path, basics, reload } = usePay();
  const view = useView();
  const [personal, setPersonal] = useState(() => startPersonal());
  const [job, setJob] = useState(() => startJob({ labor: basics.labor.find((row) => row.active)?.id, today: basics.today }));
  const [pay, setPay] = useState({ kind: "hourly", rate: "" });
  const { busy, error, submit } = useSubmit();
  if (basics.labor.length === 0)
    return (
      <p className="empty">
        Add a <Go tool="time" view="labor">labor account</Go> first. Each employee has one that their time and pay go to.
      </p>
    );
  return (
    <form
      className="record"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(async () => {
          const { id } = await post<{ id: number }>(`${path}/people`, { personal: sendPersonal(personal), job: sendJob(job), pay });
          reload();
          view.go("person", { id }, true);
        });
      }}
    >
      <Head title="Hire someone" detail="Afterwards you can add their tax forms, benefits and contacts." />
      <section className="plan-card">
        <h3>Personal</h3>
        <PersonalFields typed={personal} change={(changes) => setPersonal({ ...personal, ...changes })} />
      </section>
      <section className="plan-card">
        <h3>Job</h3>
        <JobFields typed={job} change={(changes) => setJob({ ...job, ...changes })} />
      </section>
      <section className="plan-card">
        <h3>Pay</h3>
        <div className="fields">
          <PayFields typed={pay} change={(changes) => setPay({ ...pay, ...changes })} />
        </div>
        <p className="hint">Payroll withholds as for a single person until their Form W-4 is entered there.</p>
      </section>
      <p className="error" role="alert">
        {error}
      </p>
      <div>
        <button className="button" disabled={busy}>
          Hire
        </button>
      </div>
    </form>
  );
}
