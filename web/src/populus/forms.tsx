import { useEffect, useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, plain } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { usePay } from "../payroll/context";
import { NumberField } from "../payroll/Numbers";
import { Check, Field, LaborOptions, Lines, Pick, span } from "../payroll/Parts";
import { useLoaded } from "../useLoaded";
import { useChoices } from "./PopulusPage";
import type { Person, Setup } from "./types";

const orNull = (typed: string) => (typed ? Number(typed) : null);

// Personal

export function startPersonal(person?: Person) {
  return {
    name: person?.name ?? "",
    preferred_name: person?.preferred_name ?? "",
    email: person?.email ?? "",
    personal_email: person?.personal_email ?? "",
    phone: person?.phone ?? "",
    birth_date: person?.birth_date ?? "",
    street: person?.street ?? "",
    city: person?.city ?? "",
    home_state: person?.home_state ?? "",
    zip: person?.zip ?? "",
    i9_done: person?.i9_done ?? "",
    authorized_until: person?.authorized_until ?? "",
    user_id: String(person?.user_id ?? ""),
    // Null until someone wants to enter one.
    ssn: null as string | null,
  };
}
type Personal = ReturnType<typeof startPersonal>;

export function sendPersonal(typed: Personal) {
  return {
    ...typed,
    birth_date: typed.birth_date || null,
    i9_done: typed.i9_done || null,
    authorized_until: typed.authorized_until || null,
    user_id: orNull(typed.user_id),
    ssn: typed.ssn ?? "",
  };
}

export function PersonalFields({ person, typed, change }: { person?: Person; typed: Personal; change: (changes: Partial<Personal>) => void }) {
  const { basics } = usePay();
  return (
    <>
      <div className="fields">
        <Field label="Legal name" required maxLength={60} autoComplete="off" value={typed.name} onChange={(name) => change({ name })} />
        <Field label="Preferred name" value={typed.preferred_name} onChange={(preferred_name) => change({ preferred_name })} />
        <Field label="Birth date" type="date" value={typed.birth_date} onChange={(birth_date) => change({ birth_date })} />
        <NumberField employee={person} typed={typed.ssn} onChange={(ssn) => change({ ssn })} />
        <Field label="Work email" value={typed.email} onChange={(email) => change({ email })} />
        <Field label="Personal email" value={typed.personal_email} onChange={(personal_email) => change({ personal_email })} />
        <Field label="Phone" type="tel" maxLength={40} value={typed.phone} onChange={(phone) => change({ phone })} />
      </div>
      <Lines label="Street and apartment" value={typed.street} onChange={(street) => change({ street })} />
      <div className="fields">
        <Field label="City" value={typed.city} onChange={(city) => change({ city })} />
        <Pick label="State of residence" value={typed.home_state} onChange={(home_state) => change({ home_state })}>
          <option value="">None</option>
          {basics.states.map((state) => (
            <option key={state}>{state}</option>
          ))}
        </Pick>
        <Field label="ZIP code" maxLength={10} value={typed.zip} onChange={(zip) => change({ zip })} />
      </div>
      <div className="fields">
        <Field
          label="Form I-9 completed on"
          type="date"
          hint="Within three business days of the first day."
          value={typed.i9_done}
          onChange={(i9_done) => change({ i9_done })}
        />
        <Field
          label="May work in the US until"
          type="date"
          hint="Empty if it doesn't end."
          value={typed.authorized_until}
          onChange={(authorized_until) => change({ authorized_until })}
        />
        {person?.logins && (
          <Pick
            label="Login"
            hint="With it they see their own record, timecard and pay."
            value={typed.user_id}
            onChange={(user_id) => change({ user_id })}
          >
            <option value="">None</option>
            {person.logins.map((login) => (
              <option key={login.id} value={login.id}>
                {login.name}
              </option>
            ))}
          </Pick>
        )}
      </div>
    </>
  );
}

export function PersonalDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { path, reload } = usePay();
  const [typed, setTyped] = useState(() => startPersonal(person));
  return (
    <Dialog
      title={`Personal details of ${person.name}`}
      action="Save"
      wide
      onSubmit={() => post(`${path}/people/${person.id}/personal`, sendPersonal(typed)).then(reload)}
      onClose={onClose}
    >
      <PersonalFields person={person} typed={typed} change={(changes) => setTyped({ ...typed, ...changes })} />
    </Dialog>
  );
}

// Job

export function startJob(first: { labor: number | undefined; today: string }, person?: Person) {
  return {
    job_title: person?.job_title ?? "",
    manager_id: String(person?.manager_id ?? ""),
    location_id: String(person?.location_id ?? ""),
    state: person?.state ?? "",
    labor_id: String(person?.labor_id ?? first.labor ?? ""),
    schedule: person?.schedule ?? "full",
    weekly_hours: String(person?.weekly_hours ?? 40),
    worker_type: person?.worker_type ?? "regular",
    grade_id: String(person?.grade_id ?? ""),
    flsa_exempt: person?.flsa_exempt ?? false,
    union_id: String(person?.union_id ?? ""),
    sca_id: String(person?.sca_id ?? ""),
    sca_occupation: person?.sca_occupation ?? "",
    sca_wage: plain(person?.sca_wage ?? 0),
    hired: person?.hired ?? first.today,
  };
}
type Job = ReturnType<typeof startJob>;

export function sendJob(typed: Job) {
  return {
    ...typed,
    manager_id: orNull(typed.manager_id),
    location_id: orNull(typed.location_id),
    labor_id: Number(typed.labor_id),
    grade_id: orNull(typed.grade_id),
    union_id: orNull(typed.union_id),
    sca_id: orNull(typed.sca_id),
  };
}

export function JobFields({ person, typed, change }: { person?: Person; typed: Job; change: (changes: Partial<Job>) => void }) {
  const { path, basics, revision } = usePay();
  const choices = useChoices();
  const { data: setup } = useLoaded<Setup>(`${path}/setup`, revision);
  const place = setup?.locations.find((row) => String(row.id) === typed.location_id);
  /** What is in use, or was chosen already. */
  const usable = <T extends { id: number; active: boolean }>(rows: T[] | undefined, chosen: string) =>
    (rows ?? []).filter((row) => row.active || String(row.id) === chosen);
  const agreements = (kind: string, chosen: string) => usable(setup?.agreements.filter((row) => row.kind === kind), chosen);
  return (
    <>
      <div className="fields">
        <Field label="Job title" required value={typed.job_title} onChange={(job_title) => change({ job_title })} />
        <Pick label="Manager" value={typed.manager_id} onChange={(manager_id) => change({ manager_id })}>
          <option value="">None</option>
          {basics.employees
            .filter((row) => row.id !== person?.id && (!row.ended || row.ended >= basics.today || String(row.id) === typed.manager_id))
            .map((row) => (
              <option key={row.id} value={row.id}>
                {row.name}
              </option>
            ))}
        </Pick>
        <Pick
          label="Work location"
          hint={place && (place.state ? `Payroll uses the taxes of ${place.state}.` : "Payroll uses the taxes of the state they live in.")}
          value={typed.location_id}
          onChange={(location_id) => change({ location_id })}
        >
          <option value="">None</option>
          {usable(setup?.locations, typed.location_id).map((row) => (
            <option key={row.id} value={row.id}>
              {row.name}
            </option>
          ))}
        </Pick>
        {!place && (
          <Pick label="Works in" hint="Decides which state taxes count." value={typed.state} onChange={(state) => change({ state })}>
            <option value="">No state chosen</option>
            {basics.states.map((state) => (
              <option key={state}>{state}</option>
            ))}
          </Pick>
        )}
        <Pick label="Usual labor account" value={typed.labor_id} onChange={(labor_id) => change({ labor_id })}>
          <LaborOptions chosen={typed.labor_id} />
        </Pick>
        <Field label="Hire date" type="date" required hint="Leave counts the months from it." value={typed.hired} onChange={(hired) => change({ hired })} />
      </div>
      <div className="fields">
        <Pick label="Schedule" value={typed.schedule} onChange={(schedule) => change({ schedule })}>
          {Object.entries(choices.schedules).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Pick>
        <Field
          label="Hours per week"
          required
          inputMode="decimal"
          value={typed.weekly_hours}
          onChange={(weekly_hours) => change({ weekly_hours })}
        />
        <Pick label="Worker type" value={typed.worker_type} onChange={(worker_type) => change({ worker_type })}>
          {Object.entries(choices.worker_types).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Pick>
        <Pick label="Pay grade" value={typed.grade_id} onChange={(grade_id) => change({ grade_id })}>
          <option value="">None</option>
          {usable(setup?.grades, typed.grade_id).map((row) => (
            <option key={row.id} value={row.id}>
              {row.code} {row.name}
            </option>
          ))}
        </Pick>
      </div>
      <Check
        label="Federal law doesn't require overtime for them (exempt under the Fair Labor Standards Act)"
        checked={typed.flsa_exempt}
        onChange={(flsa_exempt) => change({ flsa_exempt })}
      />
      <div className="fields">
        <Pick label="Union" value={typed.union_id} onChange={(union_id) => change({ union_id })}>
          <option value="">Not in a union</option>
          {agreements("union", typed.union_id).map((row) => (
            <option key={row.id} value={row.id}>
              {row.name}
            </option>
          ))}
        </Pick>
        <Pick label="SCA contract" hint="Service Contract Act" value={typed.sca_id} onChange={(sca_id) => change({ sca_id })}>
          <option value="">None</option>
          {agreements("sca", typed.sca_id).map((row) => (
            <option key={row.id} value={row.id}>
              {row.name}
            </option>
          ))}
        </Pick>
        {typed.sca_id && (
          <>
            <Field
              label="SCA occupation"
              hint="As in the wage determination."
              value={typed.sca_occupation}
              onChange={(sca_occupation) => change({ sca_occupation })}
            />
            <Field
              label="SCA minimum per hour"
              inputMode="decimal"
              value={typed.sca_wage}
              onChange={(sca_wage) => change({ sca_wage })}
            />
          </>
        )}
      </div>
    </>
  );
}

export function JobDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const [typed, setTyped] = useState(() => startJob({ labor: undefined, today: basics.today }, person));
  const [starts, setStarts] = useState(person.hired > basics.today ? person.hired : basics.today);
  const [reason, setReason] = useState("");
  return (
    <Dialog
      title={`Change the job of ${person.name}`}
      action="Save"
      wide
      onSubmit={() => post(`${path}/people/${person.id}/job`, { ...sendJob(typed), starts, reason }).then(reload)}
      onClose={onClose}
    >
      <JobFields person={person} typed={typed} change={(changes) => setTyped({ ...typed, ...changes })} />
      <div className="pair">
        <Field
          label="Counts from"
          type="date"
          required
          hint="For the history. The change itself shows right away."
          value={starts}
          onChange={setStarts}
        />
        <Field label="Reason" placeholder="Promotion" value={reason} onChange={setReason} />
      </div>
    </Dialog>
  );
}

// Pay

interface PayForm {
  kind: string;
  rate: string;
}

export function PayFields({ typed, change }: { typed: PayForm; change: (changes: Partial<PayForm>) => void }) {
  return (
    <>
      <Pick label="Paid by" value={typed.kind} onChange={(kind) => change({ kind })}>
        <option value="hourly">The hour</option>
        <option value="salary">The year (salary)</option>
      </Pick>
      <Field
        label={typed.kind === "hourly" ? "Pay per hour" : "Pay per year"}
        inputMode="decimal"
        required
        value={typed.rate}
        onChange={(rate) => change({ rate })}
      />
    </>
  );
}

export function PayDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const now = person.rates.find((rate) => rate.starts <= basics.today) ?? person.rates.at(-1)!;
  const [typed, setTyped] = useState({ kind: now.kind as string, rate: String(now.rate), starts: "", reason: "", retro: "next" });
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  const late = person.paid_through !== null && typed.starts !== "" && typed.starts <= person.paid_through;
  const { least, most, code } = person.grade ?? {};
  return (
    <Dialog
      title={`Change the pay of ${person.name}`}
      action="Save"
      onSubmit={() => post(`${path}/people/${person.id}/pay`, typed).then(reload)}
      onClose={onClose}
    >
      <PayFields typed={typed} change={change} />
      {least !== undefined && most !== undefined && (
        <p className="hint">
          Grade {code} pays ${least.toLocaleString("en-US")} to ${most.toLocaleString("en-US")} a year
          {typed.kind === "hourly" && `, which is $${(least / 2080).toFixed(2)} to $${(most / 2080).toFixed(2)} an hour`}.
        </p>
      )}
      <Field
        label="New pay starts on"
        type="date"
        required
        hint={person.paid_through ? `Paid through ${showDay(person.paid_through)}. An earlier date adds retro pay.` : "Payroll uses it from this day on."}
        value={typed.starts}
        onChange={(starts) => change({ starts })}
      />
      {late && <Retro path={`${path}/people/${person.id}/pay/preview`} typed={typed} onChoose={(retro) => change({ retro })} />}
      <Field label="Reason" required placeholder="Yearly raise" value={typed.reason} onChange={(reason) => change({ reason })} />
    </Dialog>
  );
}

/** What a change that dates back owes for time that was paid already, and which check pays it. */
function Retro({ path, typed, onChoose }: { path: string; typed: PayForm & { starts: string; retro: string }; onChoose: (how: string) => void }) {
  const [found, setFound] = useState<{ periods: { first: string; last: string; amount: number }[]; total: number }>();
  const [problem, setProblem] = useState("");
  const { kind, rate, starts } = typed;
  useEffect(() => {
    let current = true;
    // Wait until the typing pauses.
    const timer = setTimeout(() => {
      post<NonNullable<typeof found>>(path, { kind, rate, starts }).then(
        (data) => {
          if (!current) return;
          setFound(data);
          setProblem("");
        },
        (error: Error) => {
          if (!current) return;
          setFound(undefined);
          setProblem(explain(error));
        },
      );
    }, 400);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [path, kind, rate, starts]);
  if (problem) return <p className="error">{problem}</p>;
  if (!found) return <p className="hint">Working out the retro pay…</p>;
  if (found.periods.length === 0) return <p className="hint">This makes no difference to what was paid.</p>;
  return (
    <section className="plan-card">
      <h3>{found.total >= 0 ? "Retro pay" : "Paid too much"}</h3>
      <div className="table-frame list">
        <table>
          <tbody>
            {found.periods.map((period) => (
              <tr key={period.first}>
                <td>{span(period)}</td>
                <td className="number">{amount(period.amount)}</td>
              </tr>
            ))}
            <tr className="total">
              <td>Total before taxes</td>
              <td className="number">{amount(found.total)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {found.total > 0 ? (
        <Pick label="Pay it with" value={typed.retro} onChange={onChoose}>
          <option value="next">The next regular paycheck, on its own line</option>
          <option value="separate">A separate check</option>
        </Pick>
      ) : (
        <p className="hint">The next regular paycheck takes it off.</p>
      )}
    </section>
  );
}

export function EndDialog({ person, onClose }: { person: Person; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const { ends } = useChoices();
  const [typed, setTyped] = useState({ day: basics.today, kind: "voluntary", reason: "", may_return: true });
  const change = (changes: Partial<typeof typed>) => setTyped({ ...typed, ...changes });
  const running = person.enrollments.filter((row) => !row.ends || row.ends > basics.today);
  return (
    <Dialog
      title={`End the employment of ${person.name}`}
      action="Save last day"
      onSubmit={() => post(`${path}/people/${person.id}/end`, typed).then(reload)}
      onClose={onClose}
    >
      <Field label="Last day" type="date" required value={typed.day} onChange={(day) => change({ day })} />
      <Pick label="Why" value={typed.kind} onChange={(kind) => change({ kind })}>
        {Object.entries(ends).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </Pick>
      <Field label="Details" hint="Only admins see this." value={typed.reason} onChange={(reason) => change({ reason })} />
      <Check label="May be hired again" checked={typed.may_return} onChange={(may_return) => change({ may_return })} />
      <p className="hint">
        Their record and pay history stay. Payroll pays them through this day.
        {running.length > 0 && ` End these on the Pay and benefits tab too: ${running.map((row) => row.plan).join(", ")}.`}
      </p>
    </Dialog>
  );
}
