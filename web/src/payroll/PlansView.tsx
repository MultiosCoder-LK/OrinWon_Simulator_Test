import { Plus, X } from "lucide-react";
import { useState } from "react";
import { explain, post } from "../api";
import { Dialog } from "../budget/Dialog";
import { amount, dollars, plain } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Head } from "../ledger/Parts";
import { useLoaded } from "../useLoaded";
import { usePay } from "./context";
import { EnrollmentTable } from "./Enrollments";
import { Ask, Check, Field, Pick } from "./Parts";
import type { Basics, Plan } from "./types";

/** What the law allows for a kind of plan, by year. */
function limitsOf(basics: Basics, kind: string): string {
  return Object.entries(basics.benefit_limits)
    .map(([year, limits]) => {
      const text = {
        "401k": dollars(limits.retirement_limit),
        roth: dollars(limits.retirement_limit),
        fsa: dollars(limits.fsa_limit),
        dcfsa: dollars(limits.dependent_care_limit),
        hsa: `${dollars(limits.hsa_self_limit)} for self-only and ${dollars(limits.hsa_family_limit)} for family coverage`,
      }[kind];
      return text && `${text} in ${year}`;
    })
    .filter(Boolean)
    .join(", ");
}

/** Benefits and other deductions from pay, and what the employer adds to them. */
export function PlansView() {
  const { path, basics, revision, reload } = usePay();
  const { data, error } = useLoaded<Plan[]>(`${path}/plans`, revision);
  const [editing, setEditing] = useState<Plan | "new">();
  if (error) return <p>{explain(error)}</p>;
  if (!data) return null;
  return (
    <>
      <Head
        title="Benefits and deductions"
        detail="Set up each one here, then enroll people on their employee page. Its ledger accounts are created by the first pay run that uses it."
      >
        <button data-writes type="button" className="button" onClick={() => setEditing("new")}>
          New benefit
        </button>
      </Head>
      {data.length === 0 && <p className="empty">None yet. Add health insurance, a 401(k) or a garnishment, for example.</p>}
      {data.map((plan) => (
        <section key={plan.id} className="plan-card">
          <div className="card-head">
            <div>
              <h3>
                {plan.name}
                {!plan.active && " (inactive)"}
              </h3>
              <p className="hint">
                {basics.plan_kinds[plan.kind]}
                {plan.provider && `. ${plan.provider}`}
                {plan.annual_limit
                  ? `. Up to ${dollars(plan.annual_limit)} a year`
                  : limitsOf(basics, plan.kind) && `. Up to ${limitsOf(basics, plan.kind)}`}
                {plan.on_w2 && ". On Form W-2, box 12 DD"}
              </p>
            </div>
            <div className="item-actions">
              <button data-writes type="button" className="text-button" onClick={() => setEditing(plan)}>
                Edit
              </button>
              <Ask
                label="Delete"
                title={`Delete ${plan.name}?`}
                action="Delete"
                className="text-button"
                onYes={() => post(`${path}/plans/${plan.id}/delete`).then(reload)}
              >
                One that is on a paycheck can't be deleted. Make it inactive instead.
              </Ask>
            </div>
          </div>
          {plan.levels.length > 0 && <Levels plan={plan} today={basics.today} />}
          {plan.enrolled.length === 0 ? (
            <p className="hint">Nobody is enrolled yet.</p>
          ) : (
            <details>
              <summary>
                {plan.people} {plan.people === 1 ? "person" : "people"} enrolled
              </summary>
              <EnrollmentTable rows={plan.enrolled} today={basics.today} byPerson />
            </details>
          )}
        </section>
      ))}
      {editing && <PlanDialog plan={editing === "new" ? undefined : editing} onClose={() => setEditing(undefined)} />}
    </>
  );
}

function Levels({ plan, today }: { plan: Plan; today: string }) {
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">Who it covers</th>
            <th className="number">Employee pays</th>
            <th className="number">Employer pays</th>
          </tr>
        </thead>
        <tbody>
          {plan.levels.flatMap((level) => {
            const now = level.costs.find((cost) => cost.starts <= today) ?? level.costs.at(-1)!;
            const later = level.costs.filter((cost) => cost.starts > today && cost !== now).reverse();
            return [now, ...later].map((cost) => (
              <tr key={`${level.id}/${cost.starts}`}>
                <td>
                  {level.name}
                  {cost !== now && <span className="hint"> from {showDay(cost.starts)}</span>}
                </td>
                <td className="number">
                  {amount(cost.employee)} per {plan.cost_per}
                </td>
                <td className="number">
                  {amount(cost.employer)} per {plan.cost_per}
                </td>
              </tr>
            ));
          })}
        </tbody>
      </table>
    </div>
  );
}

const USUAL = ["Employee only", "Employee and spouse", "Employee and children", "Family"];

function PlanDialog({ plan, onClose }: { plan?: Plan; onClose: () => void }) {
  const { path, basics, reload } = usePay();
  const [typed, setTyped] = useState({
    name: plan?.name ?? "",
    kind: plan?.kind ?? "health",
    provider: plan?.provider ?? "",
    annual_limit: plain(plan?.annual_limit ?? 0),
    active: plan?.active ?? true,
    cost_per: plan?.cost_per ?? "month",
    on_w2: plan?.on_w2 ?? true,
    // Costs that are entered ahead are what the fields show, so they keep their day.
    costs_from: [basics.today, ...(plan?.levels ?? []).map((level) => level.costs[0]!.starts)].sort().at(-1)!,
  });
  const [levels, setLevels] = useState(
    (plan?.levels ?? []).map((level) => {
      const cost = level.costs[0]!;
      return { id: level.id as number | null, name: level.name, employee: plain(cost.employee), employer: plain(cost.employer) };
    }),
  );
  const change = (changes: Partial<typeof typed>) => setTyped((before) => ({ ...before, ...changes }));
  const limits = limitsOf(basics, typed.kind);
  const add = (names: string[]) => setLevels([...levels, ...names.map((name) => ({ id: null, name, employee: "", employer: "" }))]);
  return (
    <Dialog
      title={plan ? `Edit ${plan.name}` : "New benefit or deduction"}
      action="Save"
      wide
      onSubmit={() => post(`${path}/plans${plan ? `/${plan.id}` : ""}`, { ...typed, levels }).then(reload)}
      onClose={onClose}
    >
      <div className="pair">
        <Field label="Name" required autoFocus maxLength={30} value={typed.name} onChange={(name) => change({ name })} />
        <Field
          label="Insurer or provider"
          maxLength={100}
          value={typed.provider}
          onChange={(provider) => change({ provider })}
        />
      </div>
      <Pick label="Kind" hint="Decides which taxes it lowers, and its box on Form W-2." value={typed.kind} onChange={(kind) => change({ kind })}>
        {Object.entries(basics.plan_kinds).map(([key, name]) => (
          <option key={key} value={key}>
            {name}
          </option>
        ))}
      </Pick>
      {typed.kind === "health" && (
        <Check
          label="Show its cost on Form W-2, box 12 code DD. Medical plans do. Dental and vision plans of their own don't have to"
          checked={typed.on_w2}
          onChange={(on_w2) => change({ on_w2 })}
        />
      )}
      <Field
        label="Most an employee can put in per year"
        inputMode="decimal"
        hint={limits ? `Empty means the limit of the law: ${limits}.` : "Empty means no limit."}
        value={typed.annual_limit}
        onChange={(annual_limit) => change({ annual_limit })}
      />
      <fieldset className="edit-rows">
        <legend>Coverage levels</legend>
        {levels.length === 0 && <p className="hint">Without any, the amounts are entered for each person.</p>}
        {levels.map((level, index) => {
          const set = (changes: Partial<typeof level>) =>
            setLevels(levels.map((each, place) => (place === index ? { ...each, ...changes } : each)));
          return (
            <div key={index} className="day-row level-row">
              <Field label="Who it covers" required maxLength={40} value={level.name} onChange={(name) => set({ name })} />
              <Field label="Employee pays" inputMode="decimal" value={level.employee} onChange={(employee) => set({ employee })} />
              <Field label="Employer pays" inputMode="decimal" value={level.employer} onChange={(employer) => set({ employer })} />
              <button
                type="button"
                className="icon-button"
                aria-label="Remove this coverage level"
                onClick={() => setLevels(levels.filter((_, place) => place !== index))}
              >
                <X size={18} aria-hidden />
              </button>
            </div>
          );
        })}
        <button type="button" className="button button-quiet with-icon" onClick={() => add(levels.length ? [""] : USUAL)}>
          <Plus size={18} aria-hidden />
          {levels.length ? "Coverage level" : "Coverage levels"}
        </button>
      </fieldset>
      {levels.length > 0 && (
        <div className="pair">
          <Pick
            label="These costs are per"
            hint={typed.cost_per === "month" ? "A year's cost is shared by its paychecks." : undefined}
            value={typed.cost_per}
            onChange={(per) => change({ cost_per: per as typeof typed.cost_per })}
          >
            <option value="month">Month</option>
            <option value="paycheck">Paycheck</option>
          </Pick>
          <Field
            label="Costs apply from pay day"
            type="date"
            required
            hint="Costs you don't change stay as they are."
            value={typed.costs_from}
            onChange={(costs_from) => change({ costs_from })}
          />
        </div>
      )}
      {plan && <Check label="Taken from pay" checked={typed.active} onChange={(active) => change({ active })} />}
    </Dialog>
  );
}
