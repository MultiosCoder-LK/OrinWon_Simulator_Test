import { useState } from "react";
import { post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, plain } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { useLoaded } from "../useLoaded";
import { Go, usePay } from "./context";
import { Ask, Field, Pick } from "./Parts";
import type { Employee, Enrollment, Plan } from "./types";

type Enrolled = { [key in "id" | "name" | "hired" | "enrollments"]: Employee[key] };

function describe(value: number, unit: Enrollment["employer_unit"], cap: number): string {
  if (!value) return "–";
  if (unit === "amount") return `${amount(value)} per paycheck`;
  if (unit === "percent") return `${value}% of pay`;
  return `${value}% of theirs, up to ${cap}% of pay`;
}

function when({ starts, ends }: Enrollment, today: string): string {
  if (!ends) return `From ${showDay(starts)}`;
  return ends < today ? `Ended ${showDay(ends)}` : `${showDay(starts)} – ${showDay(ends)}`;
}

/** Benefits and deductions of one person, or the people who have one plan. */
export function EnrollmentTable({
  rows,
  today,
  byPerson,
  actions,
}: {
  rows: Enrollment[];
  today: string;
  byPerson?: boolean;
  actions?: (row: Enrollment) => React.ReactNode;
}) {
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">{byPerson ? "Employee" : "Name"}</th>
            <th scope="col">Pay days</th>
            <th scope="col">Employee pays</th>
            <th scope="col">Employer pays</th>
            {actions && <th scope="col" />}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className={(row.ends && row.ends < today) || !row.active ? "is-inactive" : undefined}>
              <td>
                {byPerson ? (
                  <Go view="employee" params={{ id: row.employee_id }}>
                    {row.employee}
                  </Go>
                ) : (
                  row.plan
                )}
                {row.level && <div className="hint">{row.level}</div>}
              </td>
              <td>{when(row, today)}</td>
              <td>{describe(row.employee_value, row.employee_unit, 0)}</td>
              <td>{describe(row.employer_value, row.employer_unit, row.match_cap)}</td>
              {actions && <td>{actions(row)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** What someone is enrolled in, on their employee page. */
export function Enrollments({ employee }: { employee: Enrolled }) {
  const { path, basics, revision, reload } = usePay();
  const { data: plans } = useLoaded<Plan[]>(`${path}/plans`, revision);
  const [editing, setEditing] = useState<Enrollment | "new">();
  if (!plans) return null;
  const active = plans.filter((plan) => plan.active);
  return (
    <section className="plan-card">
      <div className="card-head">
        <h3>Benefits and deductions</h3>
        <button data-writes type="button" className="button button-quiet" disabled={active.length === 0} onClick={() => setEditing("new")}>
          Enroll
        </button>
      </div>
      {employee.enrollments.length === 0 ? (
        <p className="hint">
          None.{" "}
          {plans.length === 0 && (
            <Go tool="payroll" view="plans">
              Set up benefits first
            </Go>
          )}
        </p>
      ) : (
        <EnrollmentTable
          rows={employee.enrollments}
          today={basics.today}
          actions={(row) => (
            <div className="item-actions">
              <button data-writes type="button" className="text-button" onClick={() => setEditing(row)}>
                Edit
              </button>
              <Ask
                label="Delete"
                title={`Delete ${row.plan}?`}
                action="Delete"
                className="text-button"
                onYes={() => post(`${path}/employees/${employee.id}/enrollments/${row.id}/delete`).then(reload)}
              >
                To stop it from a day on and keep it on record, choose Edit and enter the last pay day instead. Paychecks that are
                finished stay as they are.
              </Ask>
            </div>
          )}
        />
      )}
      {editing && (
        <EnrollmentDialog
          employee={employee}
          enrollment={editing === "new" ? undefined : editing}
          plans={editing === "new" ? active : plans.filter((plan) => plan.id === editing.plan_id)}
          onClose={() => setEditing(undefined)}
        />
      )}
    </section>
  );
}

function EnrollmentDialog({
  employee,
  enrollment,
  plans,
  onClose,
}: {
  employee: Enrolled;
  enrollment?: Enrollment;
  plans: Plan[];
  onClose: () => void;
}) {
  const { path, basics, reload } = usePay();
  const [chosen, setChosen] = useState(String(plans[0]!.id));
  const plan = plans.find((each) => String(each.id) === chosen)!;
  const [typed, setTyped] = useState({
    level_id: enrollment ? String(enrollment.level_id ?? "") : String(plan.levels[0]?.id ?? ""),
    starts: enrollment?.starts ?? (employee.hired > basics.today ? employee.hired : basics.today),
    ends: enrollment?.ends ?? "",
    employee_unit: enrollment?.employee_unit ?? "amount",
    employee_value: plain(enrollment?.employee_value ?? 0, 4),
    employer_unit: enrollment?.employer_unit ?? "amount",
    employer_value: plain(enrollment?.employer_value ?? 0, 4),
    match_cap: plain(enrollment?.match_cap ?? 0, 4),
    annual_limit: plain(enrollment?.annual_limit ?? 0),
  });
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const has = !enrollment && employee.enrollments.find((row) => row.plan_id === plan.id && (!row.ends || row.ends >= basics.today));
  return (
    <Dialog
      title={enrollment ? enrollment.plan : `Enroll ${employee.name}`}
      action="Save"
      onSubmit={() =>
        post(`${path}/employees/${employee.id}/plans/${plan.id}`, {
          ...typed,
          id: enrollment?.id ?? null,
          level_id: typed.level_id ? Number(typed.level_id) : null,
          ends: typed.ends || null,
        }).then(reload)
      }
      onClose={onClose}
    >
      {!enrollment && (
        <Pick
          label="Benefit or deduction"
          hint={has ? "They have this already. The new one takes its place from the day you enter." : undefined}
          value={chosen}
          onChange={(id) => {
            setChosen(id);
            change({ level_id: String(plans.find((each) => String(each.id) === id)!.levels[0]?.id ?? "") });
          }}
        >
          {plans.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </Pick>
      )}
      <div className="pair">
        <Field label="First pay day" type="date" required value={typed.starts} onChange={(starts) => change({ starts })} />
        <Field label="Last pay day" type="date" hint="Empty if it goes on." value={typed.ends} onChange={(ends) => change({ ends })} />
      </div>
      {plan.levels.length > 0 && (
        <Pick label="Who it covers" value={typed.level_id} onChange={(level_id) => change({ level_id })}>
          {plan.levels.map((level) => {
            const cost = level.costs.find((each) => each.starts <= typed.starts) ?? level.costs.at(-1)!;
            return (
              <option key={level.id} value={level.id}>
                {level.name}: employee {amount(cost.employee)}, employer {amount(cost.employer)} per {plan.cost_per}
              </option>
            );
          })}
          <option value="">Other amounts</option>
        </Pick>
      )}
      {!typed.level_id && (
        <>
          <div className="pair">
            <Pick
              label="Employee pays"
              value={typed.employee_unit}
              onChange={(unit) => change({ employee_unit: unit as typeof typed.employee_unit })}
            >
              <option value="amount">Dollars per paycheck</option>
              <option value="percent">Percent of pay</option>
            </Pick>
            <Field
              label={typed.employee_unit === "amount" ? "Dollars" : "Percent"}
              inputMode="decimal"
              value={typed.employee_value}
              onChange={(employee_value) => change({ employee_value })}
            />
          </div>
          <div className="pair">
            <Pick
              label="Employer pays"
              value={typed.employer_unit}
              onChange={(unit) => change({ employer_unit: unit as typeof typed.employer_unit })}
            >
              <option value="amount">Dollars per paycheck</option>
              <option value="percent">Percent of pay</option>
              <option value="match">Matches the employee</option>
            </Pick>
            <Field
              label={typed.employer_unit === "amount" ? "Dollars" : typed.employer_unit === "match" ? "Percent matched" : "Percent"}
              inputMode="decimal"
              value={typed.employer_value}
              onChange={(employer_value) => change({ employer_value })}
            />
          </div>
          {typed.employer_unit === "match" && (
            <Field
              label="Up to percent of pay"
              inputMode="decimal"
              hint="For example, 100% matched up to 4% of pay."
              value={typed.match_cap}
              onChange={(match_cap) => change({ match_cap })}
            />
          )}
          <Field
            label="Employee's limit per year"
            inputMode="decimal"
            hint="Only if it differs from the usual one, such as for a 401(k) from age 50, or an HSA with self-only coverage."
            value={typed.annual_limit}
            onChange={(annual_limit) => change({ annual_limit })}
          />
        </>
      )}
    </Dialog>
  );
}
