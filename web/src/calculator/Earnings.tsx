import { Trash2 } from "lucide-react";
import { Switch } from "../budget/Controls";
import { dollars } from "../ledger/amounts";
import { Field, Pick } from "../payroll/Parts";
import { fullTime, PER_YEAR } from "./start";
import type { Basics, Frequency, Kind, Typed } from "./types";

const FREQUENCIES: Record<Frequency, string> = {
  weekly: "Every week",
  biweekly: "Every two weeks",
  semimonthly: "Twice a month",
  monthly: "Every month",
};
const TIMES: Record<string, number> = { REG: 1, OT: 1.5, DT: 2 };

interface Props {
  typed: Typed;
  change: (changes: Partial<Typed>) => void;
  basics: Basics;
}

function number(text: string): number {
  return Number(text.replace(/[$,\s]/g, "")) || 0;
}

export function Earnings({ typed, change, basics }: Props) {
  function setKind(kind: Kind) {
    // The same pay the other way, unless something was typed there already.
    const [first, ...rest] = typed.hours;
    if (kind === "salary" && !typed.salary && first) {
      const yearly = number(first.hours) * number(first.rate) * PER_YEAR[typed.frequency];
      return change({ kind, salary: yearly ? yearly.toFixed(2) : "" });
    }
    if (kind === "hourly" && first && !first.rate && number(typed.salary)) {
      const rate = (number(typed.salary) / 2080).toFixed(2);
      return change({ kind, hours: [{ ...first, hours: fullTime(typed.frequency), rate }, ...rest.map((row) => ({ ...row, rate }))] });
    }
    change({ kind });
  }

  function setFrequency(frequency: Frequency) {
    // Full-time hours stay full time. Any others stay as they were typed.
    const before = fullTime(typed.frequency);
    const hours = typed.hours.map((row) =>
      row.code === "REG" && number(row.hours) === Number(before) ? { ...row, hours: fullTime(frequency) } : row,
    );
    change({ frequency, hours });
  }

  return (
    <>
      <Switch label="How you are paid" value={typed.kind} options={{ salary: "Salary", hourly: "Hourly" }} onChange={setKind} />
      <div className="fields">
        <Pick label="Pay schedule" value={typed.frequency} onChange={(next) => setFrequency(next as Frequency)}>
          {Object.entries(FREQUENCIES).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </Pick>
        <Field
          label="Pay day"
          type="date"
          min="2020-01-01"
          max="2027-12-31"
          hint="Its year decides the tax tables."
          value={typed.pay_day}
          onChange={(pay_day) => change({ pay_day })}
        />
        {typed.kind === "salary" && (
          <Field
            label="Salary for a year"
            inputMode="decimal"
            placeholder="0.00"
            hint={number(typed.salary) ? `${dollars(number(typed.salary) / PER_YEAR[typed.frequency])} per paycheck` : undefined}
            value={typed.salary}
            onChange={(salary) => change({ salary })}
          />
        )}
      </div>
      {typed.kind === "hourly" && <HoursRows typed={typed} change={change} basics={basics} />}
      <ExtraRows typed={typed} change={change} basics={basics} />
    </>
  );
}

function HoursRows({ typed, change, basics }: Props) {
  const set = (index: number, changes: Partial<Typed["hours"][number]>) =>
    change({ hours: typed.hours.map((row, at) => (at === index ? { ...row, ...changes } : row)) });
  return (
    <section className="rows">
      <h3>Hours in this pay period</h3>
      {typed.hours.map((row, index) => {
        const pay = number(row.hours) * number(row.rate) * TIMES[row.code]!;
        return (
          <div key={index} className="calculator-row">
            <Pick label="Kind" value={row.code} onChange={(code) => set(index, { code })}>
              {Object.entries(basics.hourly).map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </Pick>
            <Field label="Hours" inputMode="decimal" placeholder="0" value={row.hours} onChange={(hours) => set(index, { hours })} />
            <Field label="Hourly rate" inputMode="decimal" placeholder="0.00" value={row.rate} onChange={(rate) => set(index, { rate })} />
            <Remove label="Remove these hours" onClick={() => change({ hours: typed.hours.filter((_, at) => at !== index) })} />
            {pay > 0 && (
              <span className="hint">
                {TIMES[row.code] !== 1 && `Paid at ${TIMES[row.code]} times the rate: `}
                {dollars(pay)}
              </span>
            )}
          </div>
        );
      })}
      <button
        type="button"
        className="text-button"
        disabled={typed.hours.length >= 20}
        onClick={() => change({ hours: [...typed.hours, { code: "REG", hours: "", rate: "" }] })}
      >
        Add hours at another rate
      </button>
    </section>
  );
}

function ExtraRows({ typed, change, basics }: Props) {
  const set = (index: number, changes: Partial<Typed["extra_pay"][number]>) =>
    change({ extra_pay: typed.extra_pay.map((row, at) => (at === index ? { ...row, ...changes } : row)) });
  return (
    <section className="rows">
      <h3>Extra pay</h3>
      {typed.extra_pay.map((row, index) => (
        <div key={index} className="calculator-row calculator-row-short">
          <Pick label="Kind" value={row.code} onChange={(code) => set(index, { code })}>
            {Object.entries(basics.extra).map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </Pick>
          <Field label="Amount" inputMode="decimal" placeholder="0.00" value={row.amount} onChange={(amount) => set(index, { amount })} />
          <Remove label="Remove this extra pay" onClick={() => change({ extra_pay: typed.extra_pay.filter((_, at) => at !== index) })} />
        </div>
      ))}
      <button
        type="button"
        className="text-button"
        disabled={typed.extra_pay.length >= 20}
        onClick={() => change({ extra_pay: [...typed.extra_pay, { code: "BONUS", amount: "" }] })}
      >
        Add a bonus, commission or other pay
      </button>
    </section>
  );
}

export function Remove({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" className="icon-button" aria-label={label} title={label} onClick={onClick}>
      <Trash2 size={18} aria-hidden />
    </button>
  );
}
