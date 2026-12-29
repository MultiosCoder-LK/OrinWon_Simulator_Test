import type { StateFields, W4Typed } from "../payroll/EmployeesView";
import type { Part, Sums, TaxPlace } from "../payroll/types";

export type Frequency = "weekly" | "biweekly" | "semimonthly" | "monthly";
export type Kind = "salary" | "hourly";

export interface Basics {
  sees_everyone: boolean;
  /** The employee that the login is connected to. */
  me: number | null;
  employees: { id: number; number: number; name: string }[];
  today: string;
  /** The next one of the company. */
  pay_day: string;
  frequency: Frequency;
  filings: Record<string, string>;
  hourly: Record<string, string>;
  extra: Record<string, string>;
  plan_kinds: Record<string, string>;
  states: string[];
  places: TaxPlace[];
}

export interface Benefit {
  plan_id: number | null;
  name: string;
  kind: string;
  employee_unit: "amount" | "percent";
  employee_value: string;
  employer_unit: "amount" | "percent" | "match";
  employer_value: string;
  match_cap: string;
  annual_limit: string;
}

/** An employee's record, to start from. Amounts are numbers here and text once in the form. */
export interface Person {
  employee: { id: number; name: string };
  pay_day: string;
  frequency: Frequency;
  kind: Kind;
  salary: number | null;
  hours: { code: string; hours: number; rate: number }[];
  w4: { [Key in keyof W4Typed]: W4Typed[Key] extends string ? string | number : W4Typed[Key] };
  state: { state: string; state_allowances: number; state_extra: number; state_percent: number | null; state_exempt: boolean; places: StateFields["places"] };
  benefits: (Omit<Benefit, "employee_value" | "employer_value" | "match_cap" | "annual_limit"> & {
    employee_value: number;
    employer_value: number;
    match_cap: number;
    annual_limit: number | null;
  })[];
}

export interface Typed extends W4Typed, StateFields {
  employee_id: number | null;
  pay_day: string;
  frequency: Frequency;
  kind: Kind;
  salary: string;
  hours: { code: string; hours: string; rate: string }[];
  extra_pay: { code: string; amount: string }[];
  benefits: Benefit[];
}

export interface Result {
  check: Sums;
  year: Sums;
  lines: {
    part: Part;
    code: string;
    name: string;
    amount: number;
    /** Null when another line of the same kind has the year's total. */
    year: number | null;
    minutes: number | null;
    rate: number | null;
  }[];
  /** What the employee was paid earlier in the year. */
  earlier: number;
  problems: string[];
  notes: string[];
  warnings: string[];
}
