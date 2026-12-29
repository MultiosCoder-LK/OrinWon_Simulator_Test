import { useState } from "react";
import { explain, post } from "../api";
import { dollars, plain } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { useSubmit } from "../useSubmit";
import { Go, usePay } from "./context";
import { Enrollments } from "./Enrollments";
import { CheckTable } from "./MineView";
import { Check, Field, Pick } from "./Parts";
import { OccupationPick } from "./RunView";
import type { Employee, EmployeeRow, TaxPlace } from "./types";

export function payOf(kind: "hourly" | "salary", rate: number): string {
  return kind === "hourly" ? `${dollars(rate)} an hour` : `${dollars(rate)} a year`;
}

export function EmployeesView() {
  const { path, basics, revision } = usePay();
  const { data, error } = useLoaded<EmployeeRow[]>(`${path}/employees`, revision);
  const [text, setText] = useState("");
  const [showsAll, setShowsAll] = useState(false);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  const left = (row: EmployeeRow) => row.ended !== null && row.ended < basics.today;
  const wanted = text.trim().toLowerCase();
  const shown = data.filter(
    (row) => (showsAll || !left(row)) && `${row.number} ${row.name} ${row.job_title} ${row.email} ${row.labor}`.toLowerCase().includes(wanted),
  );
  return (
    <>
      <Head title="Employees" detail="People, their jobs and their pay are kept in Populus. Their taxes and deductions are here.">
        <Go tool="people" view="hire" className="button">
          Hire someone
        </Go>
      </Head>
      {basics.labor.length === 0 && (
        <p className="empty">
          Add a <Go tool="time" view="labor">labor account</Go> first. Each employee has one that their time and pay go to.
        </p>
      )}
      <div className="plan-bar">
        <label className="pick grow">
          <span className="pick-label">Search</span>
          <input type="search" className="input" value={text} onChange={(event) => setText(event.target.value)} />
        </label>
        {data.some(left) && <Check label="Show people who left" checked={showsAll} onChange={setShowsAll} />}
      </div>
      {shown.length === 0 ? (
        <p className="empty">{data.length === 0 ? "No employees yet." : "Nobody matches."}</p>
      ) : (
        <div className="table-frame list">
          <table>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Number</th>
                <th scope="col">Job title</th>
                <th scope="col">Labor account</th>
                <th scope="col">State</th>
                <th scope="col">Since</th>
                <th className="number">Pay</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((row) => (
                <tr key={row.id} className={left(row) ? "is-inactive" : undefined}>
                  <td>
                    <Go view="employee" params={{ id: row.id }}>
                      {row.name}
                    </Go>
                  </td>
                  <td>{row.number}</td>
                  <td>{row.job_title}</td>
                  <td>{row.labor}</td>
                  <td>{row.state}</td>
                  <td>{showDay(row.hired)}</td>
                  <td className="number">{payOf(row.pay_kind, row.pay_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export function EmployeeView({ id }: { id: string }) {
  const { path, revision } = usePay();
  const { data, error } = useLoaded<Employee>(`${path}/employees/${encodeURIComponent(id)}`, revision);
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <TaxForm key={`${data.id}/${revision}`} employee={data} />
      <Enrollments employee={data} />
      <p>
        <Go tool="time" view="leave-person" params={{ id: data.id }}>
          Leave balances of {data.name}
        </Go>
      </p>
      <section>
        <h3>Paychecks</h3>
        <CheckTable rows={data.checks} />
      </section>
    </>
  );
}

/** What payroll decides about someone. The rest is shown as it is in Populus. */
function TaxForm({ employee }: { employee: Employee }) {
  const { path, basics, reload } = usePay();
  const { data: places } = useLoaded<TaxPlace[]>(`${path}/places`);
  const now = employee.rates.find((rate) => rate.starts <= basics.today) ?? employee.rates.at(-1)!;
  const [typed, setTyped] = useState({
    state: employee.state,
    filing: employee.filing,
    two_jobs: employee.two_jobs,
    credits: plain(employee.credits),
    other_income: plain(employee.other_income),
    deductions: plain(employee.deductions),
    extra: plain(employee.extra),
    exempt: employee.exempt,
    state_allowances: String(employee.state_allowances),
    state_extra: plain(employee.state_extra),
    state_percent: String(employee.state_percent ?? ""),
    state_exempt: employee.state_exempt,
    places: employee.places,
    tip_code: employee.tip_code,
  });
  const [saved, setSaved] = useState("");
  const { busy, error, submit } = useSubmit();
  const change = (changes: Partial<typeof typed>) => {
    setSaved("");
    setTyped((before) => ({ ...before, ...changes }));
  };

  return (
    <form
      className="record"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(async () => {
          const { state: _, ...form } = typed;
          await post(`${path}/employees/${employee.id}`, { ...form, state_allowances: Number(typed.state_allowances) });
          setSaved("Saved.");
          reload();
        });
      }}
    >
      <Head title={employee.name} detail={`Employee ${employee.number}`}>
        <Go tool="time" view="card" params={{ id: employee.id }} className="button button-quiet">
          Timecard
        </Go>
        <button data-writes className="button" disabled={busy}>
          Save
        </button>
      </Head>
      <p className="error" role="alert">
        {error}
      </p>
      <p className="saved" role="status">
        {saved}
      </p>
      <section className="plan-card">
        <div className="card-head">
          <h3>From Populus</h3>
          <Go tool="people" view="person" params={{ id: employee.id }}>
            Open record
          </Go>
        </div>
        <dl className="facts">
          <div>
            <dt>Pay</dt>
            <dd>{payOf(now.kind, now.rate)}</dd>
          </div>
          <div>
            <dt>Labor account</dt>
            <dd>{basics.labor.find((labor) => labor.id === employee.labor_id)?.name}</dd>
          </div>
          <div>
            <dt>Works in</dt>
            <dd>{employee.state || "No state chosen"}</dd>
          </div>
          <div>
            <dt>Address</dt>
            <dd className="lines">{employee.address || "None"}</dd>
          </div>
          <div>
            <dt>Social Security number</dt>
            <dd>{employee.ssn_last4 ? `XXX-XX-${employee.ssn_last4}` : "None"}</dd>
          </div>
          <div>
            <dt>Hire date</dt>
            <dd>{showDay(employee.hired)}</dd>
          </div>
          {employee.ended && (
            <div>
              <dt>Last day</dt>
              <dd>{showDay(employee.ended)}</dd>
            </div>
          )}
        </dl>
      </section>
      <section className="plan-card">
        <h3>Form W-4, from 2020 or later</h3>
        <W4Fields typed={typed} change={change} filings={basics.filings} />
      </section>
      <StateTaxes typed={typed} change={change} places={places} />
      <section className="plan-card">
        <h3>Tips</h3>
        <div className="fields">
          <OccupationPick value={typed.tip_code} onChange={(tip_code) => change({ tip_code })} />
        </div>
      </section>
    </form>
  );
}

/** The steps of Form W-4 that change what is withheld. */
export function W4Fields({
  typed,
  change,
  filings,
}: {
  typed: W4Typed;
  change: (changes: Partial<W4Typed>) => void;
  filings: Record<string, string>;
}) {
  return (
    <>
      <div className="fields">
        <Pick label="Step 1(c): filing status" value={typed.filing} onChange={(filing) => change({ filing })}>
          {Object.entries(filings).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Pick>
        <Field label="Step 3: credits" inputMode="decimal" value={typed.credits} onChange={(credits) => change({ credits })} />
        <Field
          label="Step 4(a): other income"
          inputMode="decimal"
          value={typed.other_income}
          onChange={(other_income) => change({ other_income })}
        />
        <Field
          label="Step 4(b): deductions"
          inputMode="decimal"
          value={typed.deductions}
          onChange={(deductions) => change({ deductions })}
        />
        <Field label="Step 4(c): extra per paycheck" inputMode="decimal" value={typed.extra} onChange={(extra) => change({ extra })} />
      </div>
      <Check label="Step 2: two jobs, or a spouse who works" checked={typed.two_jobs} onChange={(two_jobs) => change({ two_jobs })} />
      <Check label="Exempt from federal income tax" checked={typed.exempt} onChange={(exempt) => change({ exempt })} />
    </>
  );
}

export interface W4Typed {
  filing: string;
  two_jobs: boolean;
  credits: string;
  other_income: string;
  deductions: string;
  extra: string;
  exempt: boolean;
}

export interface StateFields {
  state: string;
  state_allowances: string;
  state_extra: string;
  state_percent: string;
  state_exempt: boolean;
  places: Employee["places"];
}

/** The state's form and local taxes, once there is a state. */
export function StateTaxes({
  typed,
  change,
  places,
}: {
  typed: StateFields;
  change: (changes: Partial<StateFields>) => void;
  places: TaxPlace[] | undefined;
}) {
  const state = places?.find((place) => place.code === typed.state.toLowerCase());
  if (!state) return null;
  const free = state.local.filter((local) => !typed.places.some((chosen) => chosen.place === local.code));
  return (
    <section className="plan-card">
      <h3>Taxes of {state.name}</h3>
      {state.income_tax ? (
        <>
          <div className="fields">
            {state.code === "az" ? (
              <Field
                label="Rate chosen on Form A-4, in %"
                inputMode="decimal"
                hint="Without one, 2% is withheld."
                value={typed.state_percent}
                onChange={(state_percent) => change({ state_percent })}
              />
            ) : (
              <Field
                label="Allowances on the state's form"
                type="number"
                min={0}
                max={99}
                hint="Exemptions or dependents, whichever the state counts. 0 if it has none."
                value={typed.state_allowances}
                onChange={(state_allowances) => change({ state_allowances })}
              />
            )}
            <Field
              label="Extra per paycheck"
              inputMode="decimal"
              value={typed.state_extra}
              onChange={(state_extra) => change({ state_extra })}
            />
          </div>
          <Check
            label="Exempt from state and local income tax"
            checked={typed.state_exempt}
            onChange={(state_exempt) => change({ state_exempt })}
          />
        </>
      ) : (
        <p className="hint">{state.name} has no income tax on wages. Other state taxes are worked out on their own.</p>
      )}
      {typed.places.map((chosen) => (
        <div key={chosen.place} className="steps">
          <p>{state.local.find((local) => local.code === chosen.place)?.name}</p>
          <Check
            label="Lives there"
            checked={chosen.resident}
            onChange={(resident) =>
              change({ places: typed.places.map((each) => (each.place === chosen.place ? { ...each, resident } : each)) })
            }
          />
          <button
            type="button"
            className="text-button"
            onClick={() => change({ places: typed.places.filter((each) => each.place !== chosen.place) })}
          >
            Remove
          </button>
        </div>
      ))}
      {free.length > 0 && (
        <Pick
          label="Add a city, county or district"
          hint="Those that tax wages and are built in."
          value=""
          onChange={(place) => change({ places: [...typed.places, { place, resident: true }] })}
        >
          <option value="">Choose one</option>
          {free.map((local) => (
            <option key={local.code} value={local.code}>
              {local.name}
            </option>
          ))}
        </Pick>
      )}
    </section>
  );
}
