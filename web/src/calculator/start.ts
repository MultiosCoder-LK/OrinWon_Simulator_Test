import { plain } from "../ledger/amounts";
import type { Basics, Benefit, Frequency, Person, Typed } from "./types";

export const PER_YEAR: Record<Frequency, number> = { weekly: 52, biweekly: 26, semimonthly: 24, monthly: 12 };

/** The hours of a 40-hour week in one pay period. */
export function fullTime(frequency: Frequency): string {
  return String(Math.round((2080 / PER_YEAR[frequency]) * 100) / 100);
}

export function benefit(kind: string, name: string): Benefit {
  const unit = kind === "401k" || kind === "roth" ? "percent" : "amount";
  return { plan_id: null, name, kind, employee_unit: unit, employee_value: "", employer_unit: "amount", employer_value: "", match_cap: "", annual_limit: "" };
}

const USUAL = [
  benefit("health", "Medical"),
  benefit("health", "Dental"),
  benefit("health", "Vision"),
  benefit("fsa", "Health FSA"),
  benefit("dcfsa", "Dependent care FSA"),
  benefit("hsa", "Health savings account"),
  benefit("401k", "401(k)"),
  benefit("roth", "Roth 401(k)"),
  benefit("after_tax", "Other, after tax"),
];

export function blank(basics: Basics): Typed {
  return {
    employee_id: null,
    pay_day: basics.pay_day,
    frequency: basics.frequency,
    kind: "salary",
    salary: "",
    hours: [
      { code: "REG", hours: fullTime(basics.frequency), rate: "" },
      { code: "OT", hours: "", rate: "" },
    ],
    extra_pay: [],
    filing: "single",
    two_jobs: false,
    credits: "",
    other_income: "",
    deductions: "",
    extra: "",
    exempt: false,
    state: "",
    state_allowances: "0",
    state_extra: "",
    state_percent: "",
    state_exempt: false,
    places: [],
    benefits: USUAL,
  };
}

/** The form filled in with someone's record. */
export function from(basics: Basics, person: Person): Typed {
  const { w4, state } = person;
  const theirs = person.benefits.map((item) => ({
    ...item,
    employee_value: plain(item.employee_value),
    employer_value: plain(item.employer_value),
    match_cap: plain(item.match_cap),
    annual_limit: plain(item.annual_limit),
  }));
  const rate = person.hours[0]?.rate;
  const hours = person.hours.map((row) => ({ code: row.code, hours: String(row.hours), rate: String(row.rate) }));
  if (rate !== undefined && !hours.some((row) => row.code === "OT")) hours.push({ code: "OT", hours: "", rate: String(rate) });
  return {
    ...blank(basics),
    employee_id: person.employee.id,
    pay_day: person.pay_day,
    frequency: person.frequency,
    kind: person.kind,
    salary: plain(person.salary),
    ...(hours.length > 0 && { hours }),
    filing: String(w4.filing),
    two_jobs: w4.two_jobs,
    credits: plain(Number(w4.credits)),
    other_income: plain(Number(w4.other_income)),
    deductions: plain(Number(w4.deductions)),
    extra: plain(Number(w4.extra)),
    exempt: w4.exempt,
    state: state.state,
    state_allowances: String(state.state_allowances),
    state_extra: plain(state.state_extra),
    state_percent: String(state.state_percent ?? ""),
    state_exempt: state.state_exempt,
    places: state.places,
    benefits: [...theirs, ...USUAL.filter((usual) => !theirs.some((item) => item.kind === usual.kind))],
  };
}
