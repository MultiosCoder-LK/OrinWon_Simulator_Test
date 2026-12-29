/** The screens that share employees. People is Populus, in the HR section. */
export type Tool = "time" | "payroll" | "people";

export interface Period {
  first: string;
  last: string;
  pay_day: string;
}

export interface Labor {
  id: number;
  code: string;
  name: string;
  direct: boolean;
  active: boolean;
}

export type Frequency = "weekly" | "biweekly" | "semimonthly" | "monthly";

/** A pay period code. */
export interface CalendarRow {
  id: number;
  code: string;
  name: string;
  frequency: Frequency;
  anchor: string;
  pay_delay: number;
  active: boolean;
}

export interface CalendarSummary extends CalendarRow {
  words: string;
  now: Period;
  next_pay_day: string;
  people: number;
}

export interface CalendarDetails extends CalendarRow {
  words: string;
  per_year: number;
  /** Whether something was exported or paid with it. Its pay periods can't change then. */
  used: boolean;
  year: number;
  periods: (Period & { usual: string; moved: boolean; status: "open" | "exported" | "draft" | "final"; run: { id: number; label: string } | null })[];
  people: {
    id: number;
    number: number;
    name: string;
    /** The code they have today. */
    now: string;
    has: boolean;
    next: { starts: string; code: string } | null;
    /** The first day that they can have this code from. */
    from: string;
  }[];
}

/** Retro pay that no finished pay run has paid yet. */
export interface RetroRow {
  employee_id: number;
  name: string;
  first: string;
  last: string;
  periods: number;
  amount: number;
  /** The extra pay run that pays it, or none for the next regular one. */
  run_id: number | null;
  number: number | null;
}

export interface Settings {
  week_start: number;
  rounding: number;
  weekly_overtime: number;
  daily_overtime: number | null;
  daily_double: number | null;
  seventh_day: boolean;
  bank_account_id: number | null;
}

/** What people get who can see more than what is about themselves. */
interface AdminBasics {
  settings: Settings;
  /** The pay period codes, with their newest pay periods first. */
  calendars: (CalendarRow & { periods: Period[] })[];
  states: string[];
  filings: Record<string, string>;
  plan_kinds: Record<string, string>;
  /** What the law allows per year, by year. */
  benefit_limits: Record<string, Record<"retirement_limit" | "fsa_limit" | "dependent_care_limit" | "hsa_self_limit" | "hsa_family_limit", number>>;
  /** Treasury Tipped Occupation Codes. */
  tip_codes: Record<string, string>;
  /** The kinds of pay that are tips. */
  tips: string[];
  employees: { id: number; number: number; name: string; ended: string | null; tip_code: string; /** The start of their pay period now. */ first: string }[];
  is_empty: boolean;
  has_example: boolean;
}

export interface Basics extends AdminBasics {
  /** Whether you can see more here than what is about yourself. */
  sees_everyone: boolean;
  me: { id: number; name: string; labor_id: number } | null;
  today: string;
  company: string;
  /** Newest first. */
  periods: Period[];
  codes: Record<string, string>;
  time_off: string[];
  additions: string[];
  labor: Labor[];
}

export interface EntryLine {
  number: string;
  name: string;
  /** Above zero for a debit. */
  amount: number;
  is_new: boolean;
}

export interface Entry {
  id: number;
  label: string;
  voided: boolean;
  day: string;
}

export interface CardRow {
  id: number;
  number: number;
  name: string;
  labor: string;
  minutes: Record<string, number>;
  total: number;
  amount: number;
  problems: string[];
  clocked_in: string | null;
  employee_approved: boolean;
  manager_approved: boolean;
}

export interface Cards {
  period: Period;
  rows: CardRow[];
  problems: string[];
  preview: EntryLine[];
  export: { at: string; who: string; entry: Entry | null; lines: EntryLine[] } | null;
  /** Corrections of exported time that aren't posted yet. */
  waiting: {
    people: { id: number; name: string; approved: boolean }[];
    lines: { employee_id: number; name: string; labor_id: number; code: string; minutes: number; rate: number; amount: number }[];
    problems: string[];
    preview: EntryLine[];
  } | null;
  corrected: { at: string; who: string; entry: Entry | null }[];
}

/** A change of a day whose time was exported already. */
export interface TimeChange {
  id: number;
  employee_id: number;
  name: string;
  first: string;
  day: string;
  before: string;
  after: string;
  reason: string;
  at: string;
  who: string;
  posted: boolean;
  entry: Entry | null;
  runs: string[];
}

export interface CardDay {
  day: string;
  works: boolean;
  shifts: {
    labor_id: number;
    starts: string;
    stops: string;
    minutes: number;
    /** Pay types that an admin chose for it. */
    types: number[];
    /** The names of all that it gets, also those found by day and time. */
    paid_types: string[];
  }[];
  /** Pay types that can be chosen on this day. */
  to_choose: { id: number; name: string }[];
  time_off: { code: string; minutes: number }[];
  minutes: Record<string, number>;
  total: number;
}

export type PayTypeKind = "shift" | "hazard" | "weekend" | "double";

export interface PayType {
  id: number;
  name: string;
  kind: PayTypeKind;
  ends: string | null;
  is_over: boolean;
  is_used: boolean;
  /** Newest first. */
  rules: {
    starts: string;
    how: "percent" | "amount" | "times";
    value: number;
    automatic: boolean;
    /** 0 is Monday. */
    weekdays: number[];
    from_time: string;
    to_time: string;
    whole_shift: boolean;
    on_overtime: boolean;
    agreements: number[];
    words: string;
    /** Whether it takes the place of overtime. */
    is_overtime: boolean;
  }[];
}

export interface PayTypes {
  kinds: Record<PayTypeKind, string>;
  types: PayType[];
  agreements: { id: number; kind: "union" | "sca"; name: string; active: boolean }[];
  /** The day after the last one that was exported. */
  first_day: string | null;
  notes: Note[];
}

export interface Timecard {
  employee: { id: number; number: number; name: string };
  labor_id: number;
  period: Period;
  /** Their own pay periods, newest first. Only for admins. */
  periods?: Period[];
  calendar?: number;
  days: CardDay[];
  lines: { labor_id: number; code: string; minutes: number; rate: number; amount: number }[];
  problems: string[];
  approvals: Partial<Record<"employee" | "manager", { who: string; at: string }>>;
  exported: boolean;
  /** Whether they have a salary, so that only leave goes on the timecard. */
  salaried: boolean;
  leave: LeaveSummary[];
  correction: {
    open: boolean;
    rows: {
      labor_id: number;
      code: string;
      rate: number;
      exported: number;
      corrected: number;
      now: number;
      paid: number;
      paid_amount: number;
      left_amount: number;
    }[];
    changes: TimeChange[];
  } | null;
  notes: { at: string; who: string; action: string }[];
}

export interface MyCard {
  now: { starts: string; labor: string; labor_id: number } | null;
  hourly: boolean;
  card: Timecard;
}

export interface Sums {
  gross: number;
  deductions: number;
  taxes: number;
  employer_taxes: number;
  contributions: number;
  net: number;
}

export type Part = "pay" | "deduction" | "tax" | "employer_tax" | "contribution";

export interface PayLine {
  part: Part;
  code: string;
  name: string;
  amount: number;
  base: number | null;
  labor_id: number | null;
  minutes: number | null;
  rate: number | null;
  memo: string;
  /** The part that is qualified overtime compensation. */
  premium: number;
  tip_code: string;
  /** The year's total, on a pay statement. */
  year?: number;
}

export interface Run {
  id: number;
  label: string;
  kind: "regular" | "extra";
  first: string;
  last: string;
  pay_day: string;
  status: "draft" | "final" | "voided";
  /** The pay period code of a regular one. */
  calendar_id: number | null;
  entry: Entry | null;
}

export interface RunRow extends Run {
  people: number;
  totals: Sums;
}

export interface Check extends Sums {
  /** Only a finished paycheck has a statement. */
  id: number | null;
  employee_id: number;
  number: number;
  name: string;
  lines: PayLine[];
  notes: string[];
  problems: string[];
}

export interface RunDetails extends Run {
  checks: Check[];
  problems: string[];
  warnings: string[];
  posting: EntryLine[];
  additions: { id: number; employee_id: number; name: string; code: string; amount: number; memo: string; tip_code: string }[];
  left_out: { id: number; name: string }[];
}

export interface Statement extends Sums {
  id: number;
  name: string;
  number: number;
  address: string;
  company: string;
  run: Run;
  lines: PayLine[];
  year: Sums;
  for_return: { premium: number; tips: number };
  /** Balances when the run was finished. */
  leave: { name: string; earned: number; taken: number; balance: number }[];
}

export interface CheckRow {
  id: number;
  number: number;
  pay_day: string;
  first: string;
  last: string;
  gross: number;
  net: number;
}

export interface EmployeeRow {
  id: number;
  number: number;
  name: string;
  job_title: string;
  email: string;
  state: string;
  hired: string;
  ended: string | null;
  labor: string;
  pay_kind: "hourly" | "salary";
  pay_rate: number;
}

export interface Enrollment {
  id: number;
  plan_id: number;
  plan: string;
  kind: string;
  /** Whether the plan is. */
  active: boolean;
  employee_id: number;
  employee: string;
  level_id: number | null;
  level: string | null;
  starts: string;
  ends: string | null;
  employee_unit: "amount" | "percent";
  employee_value: number;
  employer_unit: "amount" | "percent" | "match";
  employer_value: number;
  match_cap: number;
  annual_limit: number | null;
}

export interface Employee {
  ssn_last4: string;
  /** Whether the full number is on file, not only the last four digits. */
  has_ssn: boolean;
  tip_code: string;
  flsa_exempt: boolean;
  id: number;
  number: number;
  name: string;
  email: string;
  address: string;
  user_id: number | null;
  labor_id: number;
  state: string;
  hired: string;
  ended: string | null;
  filing: string;
  two_jobs: boolean;
  credits: number;
  other_income: number;
  deductions: number;
  extra: number;
  exempt: boolean;
  state_allowances: number;
  state_extra: number;
  /** Where employees choose their own rate, as in Arizona. */
  state_percent: number | null;
  state_exempt: boolean;
  places: { place: string; resident: boolean }[];
  /** Newest first. */
  rates: { starts: string; kind: "hourly" | "salary"; rate: number }[];
  enrollments: Enrollment[];
  checks: CheckRow[];
}

export interface PlanLevel {
  id: number;
  name: string;
  /** Newest first. */
  costs: { starts: string; employee: number; employer: number }[];
}

export interface Plan {
  id: number;
  name: string;
  kind: string;
  annual_limit: number | null;
  active: boolean;
  provider: string;
  cost_per: "paycheck" | "month";
  on_w2: boolean;
  levels: PlanLevel[];
  /** Those who have it now or later. */
  people: number;
  enrolled: Enrollment[];
}

/** One balance for a pay period. */
export interface LeaveSummary {
  code: string;
  name: string;
  before: number;
  earned: number;
  taken: number;
  adjusted: number;
  balance: number;
  /** Entered for later days. */
  planned: number;
  usable_from: string | null;
}

export type LeaveMethod = "hours" | "period" | "year" | "none";

export interface LeaveRule {
  starts: string;
  method: LeaveMethod;
  hours: number;
  per_hours: number;
  /** From how many months of work on, and what is earned then. */
  steps: [number, number][];
  most: number | null;
  carry: number | null;
  year_from: "calendar" | "hired";
  prorate: boolean;
  wait_days: number;
  below: boolean;
  words: string;
}

export interface LeaveType {
  code: string;
  name: string;
  paid: boolean;
  active: boolean;
  summary: string;
  /** Newest first. Without any there is no balance. */
  rules: LeaveRule[];
  is_used: boolean;
}

export interface Note {
  at: string;
  who: string;
  action: string;
}

export interface LeaveOverview {
  types: LeaveType[];
  people: { id: number; name: string; number: number; balances: LeaveSummary[] }[];
  notes: Note[];
}

export interface PersonLeave {
  employee: { id: number; name: string; number: number; hired: string };
  /** How many full months they have worked since the hire date. */
  months: number;
  balances: {
    code: string;
    name: string;
    balance: number;
    planned: number;
    usable_from: string | null;
    words: string;
    /** What they earn now, or nothing when only an admin adds to it. */
    rate: string;
    /** When they earn more, and how much. */
    next: { months: number; hours: number; day: string } | null;
    events: { day: string; kind: "lost" | "granted" | "adjusted" | "taken" | "earned"; hours: number; note: string; balance: number; who: string }[];
  }[];
  types: { code: string; name: string; gets: boolean }[];
  notes: Note[];
}

export interface LocalTax {
  id: number;
  name: string;
  state: string;
  payer: "employee" | "employer";
  base: "income" | "fica";
  active: boolean;
  /** Newest first. */
  rates: { year: number; percent: number; wage_cap: number | null }[];
}

export type Rows = number[][];
export type Figure = number | string | boolean | null | number[] | Rows | Figures;
export interface Figures {
  [name: string]: Figure;
}

export interface TaxPlace {
  code: string;
  name: string;
  income_tax: boolean;
  local: { code: string; name: string }[];
}

export interface Taxes {
  federal: Record<string, number>[];
  local: LocalTax[];
  places: TaxPlace[];
  /** This employer's unemployment rates by state, newest first. */
  rates: Record<string, { year: number; percent: number }[]>;
  reductions: Record<string, Record<string, string>>;
  states_used: string[];
}

/** One tax of a place in one year. */
export interface TaxTopic {
  topic: string;
  title: string;
  note: string;
  missing: string[];
  figures: Figures | null;
  sources: [string, string][];
  changed: { source: string; at: string; by: string } | null;
  /** The year whose figures payroll uses, and those figures. */
  used: number | null;
  start: Figures | null;
}

/** Something new for one tax, waiting for a decision. */
export interface Finding {
  id: number;
  topic: string;
  year: number;
  title: string;
  figures: Figures;
  before: Figures | null;
  before_year: number | null;
  source: string;
  url: string;
  note: string;
  decision: "accepted" | "declined" | null;
}

export interface TaxUpdates {
  latest: {
    id: number;
    /** The day the file is from. */
    published: string;
    started_at: string;
    by: string;
    places: { place: string; name: string; message: string; confirmed: number; findings: Finding[] }[];
  } | null;
}

export interface PlaceTaxes {
  place: string;
  name: string;
  state: string;
  year: number;
  none?: boolean;
  law: {
    rates?: Record<string, Rows>;
    standard?: Record<string, number | null> | null;
    personal?: Record<string, number | null> | null;
    dependent?: number | null;
    exemption_is_credit?: boolean;
    standard_is_federal?: boolean;
    note?: string;
    missing?: string[];
    sources?: [string, string][];
    changed?: { source: string; at: string; by: string };
  } | null;
  topics: TaxTopic[];
}

export interface Owed {
  id: number;
  number: string;
  name: string;
  balance: number;
}

export interface Accounts {
  mapped: { key: string; for: string; type: string; account_id: number; number: string }[];
  accounts: { id: number; number: string; name: string; type: string }[];
}

export interface Report {
  title: string;
  columns: string[];
  rows: (string | number | null)[][];
  total: (string | number | null)[] | null;
  texts: number;
}

export const REPORTS = {
  register: "Payroll register",
  employees: "Totals by employee",
  labor: "Labor by account",
  taxes: "Taxes, deductions and contributions",
  benefits: "Benefits by employee",
  tips: "Tips and overtime premium",
};
export type ReportName = keyof typeof REPORTS;

export interface W2State {
  state: string;
  id: string;
  wages: number | null;
  tax: number | null;
  local_wages?: number;
  local_tax?: number;
  locality?: string;
}

/** A Form W-2, as it was worked out or issued. */
export interface W2 {
  year: number;
  employer: { name: string; ein: string; address: string };
  employee: { id: number; number: number; name: string; ssn: string; address: string };
  /** By number, only those that aren't empty. */
  boxes: Record<string, number>;
  box12: { code: string; amount: number }[];
  retirement: boolean;
  box14: { label: string; amount: number }[];
  tip_codes: string[];
  states: W2State[];
}

export type W2Status = "draft" | "issued" | "changed";

/** Numbers of the year that the notices for employees name. */
export interface W2Limits {
  most_social_security: number;
  extra_medicare_from: number;
  deferral_limit: number;
  tip_names: Record<string, string>;
}

export interface W2List {
  year: number;
  years: number[];
  rows: { employee_id: number; form: W2; status: W2Status; problems: string[]; at: string | null; online: boolean }[];
  warnings: string[];
  employer: W2["employer"] & { states: Record<string, string>; full_ssn: boolean };
  states: { state: string; name: string }[];
  totals: {
    count: number;
    boxes: Record<string, number>;
    box12: { code: string; amount: number }[];
    state_tax: number;
    local_tax: number;
  };
  due: string;
}

export interface W2Details extends W2Limits {
  form: W2;
  status: W2Status;
  /** What it will say at the top once it is issued. */
  mark: string;
  issued: { form: W2; mark: string; at: string; who: string } | null;
  problems: string[];
  entries: { id: number; box: string; label: string; amount: number }[];
  boxes: Record<string, string>;
}

export interface W2Given extends W2Limits {
  issued: { form: W2; mark: string; at: string };
}

export interface MyW2s {
  online: boolean;
  chosen: string | null;
  rows: { year: number; at: string; mark: string }[];
}

export interface Filed {
  day: string;
  reference: string;
  /** Whether the figures are different from those that were filed. */
  changed: boolean;
}

export interface QuarterList {
  year: number;
  quarter: number;
  name: string;
  quarters: { year: number; quarter: number; name: string }[];
  forms: {
    form: string;
    title: string;
    for: string;
    due: string;
    total: number;
    filed: Filed | null;
    problems: string[];
    confirmed: boolean;
  }[];
  waiting: string[];
  schedule: Schedule;
  without_state: string[];
}

export interface Schedule {
  kind: "monthly" | "semiweekly";
  chosen: "" | "monthly" | "semiweekly";
  lookback: number;
  from: string;
  to: string;
  reached: string | null;
}

interface AnyReturn {
  form: string;
  title: string;
  for: string;
  year: number;
  quarter: number;
  name: string;
  due: string;
  filed: Filed | null;
  problems: string[];
  employer: { name: string; ein: string; address: string };
  ledger: { id: number; name: string; runs: number; ledger: number }[];
}

export interface Return941 extends AnyReturn {
  lines: Record<string, number>;
  deposited: number | null;
  balance: number | null;
  small: boolean;
  schedule: Schedule;
  months: { month: number; tax: number }[];
  days: { day: string; tax: number }[];
  futa: number;
  bridge: { name: string; amount: number; total?: boolean; matches?: boolean }[];
  posted_difference: number;
  due_if_deposited: string;
  has_pdf: boolean;
}

export interface StateReturn extends AnyReturn {
  about: { report: string; file: string; note: string; source: string; with_withholding: boolean } | null;
  number: string;
  rows: ({ employee_id: number; name: string; ssn: string } & StateSums)[];
  totals: StateSums;
  cap: number | null;
  rate: number | null;
  unemployment: number | null;
  others: { name: string; wages: number; employee: number; employer: number }[];
  months: { month: number; people: number; income_tax: number }[];
  has_income_tax: boolean;
}

interface StateSums {
  hours: number;
  gross: number;
  wages: number;
  excess: number;
  taxable: number;
  income_wages: number;
  income_tax: number;
}
