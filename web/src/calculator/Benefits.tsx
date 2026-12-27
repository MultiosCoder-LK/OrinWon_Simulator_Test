import { dollars } from "../ledger/amounts";
import { Field, Pick } from "../payroll/Parts";
import { Remove } from "./Earnings";
import { benefit } from "./start";
import type { Basics, Benefit, Typed } from "./types";

function fromEmployer(item: Benefit): string | undefined {
  const value = Number(item.employer_value);
  if (!value) return undefined;
  if (item.employer_unit === "match") return `The employer adds ${value}% of it, up to ${Number(item.match_cap)}% of pay`;
  return `The employer adds ${item.employer_unit === "percent" ? `${value}% of pay` : dollars(value)}`;
}

/** What comes off each paycheck for benefits. */
export function Benefits({
  typed,
  change,
  basics,
}: {
  typed: Typed;
  change: (changes: Partial<Typed>) => void;
  basics: Basics;
}) {
  const set = (index: number, changes: Partial<Benefit>) =>
    change({ benefits: typed.benefits.map((row, at) => (at === index ? { ...row, ...changes } : row)) });
  return (
    <section className="rows">
      <h3>What you pay per paycheck</h3>
      <p className="hint">
        Health plans, FSAs and HSAs come off before taxes, and a 401(k) before income tax. Some states tax part of these. Roth and other
        deductions come off after taxes.
      </p>
      {typed.benefits.map((item, index) => (
        <div key={index} className="calculator-row calculator-row-short">
          <Field
            label={item.name}
            inputMode="decimal"
            placeholder="0.00"
            hint={fromEmployer(item)}
            value={item.employee_value}
            onChange={(employee_value) => set(index, { employee_value })}
          />
          <Pick
            label="In"
            value={item.employee_unit}
            onChange={(unit) => set(index, { employee_unit: unit as Benefit["employee_unit"] })}
          >
            <option value="amount">Dollars</option>
            <option value="percent">% of pay</option>
          </Pick>
          <Remove label={`Remove ${item.name}`} onClick={() => change({ benefits: typed.benefits.filter((_, at) => at !== index) })} />
        </div>
      ))}
      {typed.benefits.length < 40 && (
        <Pick
          label="Add another"
          value=""
          onChange={(kind) => change({ benefits: [...typed.benefits, benefit(kind, basics.plan_kinds[kind]!)] })}
        >
          <option value="">Choose a kind</option>
          {Object.entries(basics.plan_kinds).map(([kind, name]) => (
            <option key={kind} value={kind}>
              {name}
            </option>
          ))}
        </Pick>
      )}
    </section>
  );
}
