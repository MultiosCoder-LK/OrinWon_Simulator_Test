// What sections/finance/budget/routes.py sends.

export type Statement = "income" | "cash";

export const STATEMENTS: Record<Statement, string> = { income: "Income statement", cash: "Cash flow" };

export type Format = "money" | "percent" | "number";

export interface PlanInfo {
  id: number;
  name: string;
  /** The key of the template it was started from. */
  template: string;
}

export interface Template {
  key: string;
  name: string;
  summary: string;
}

export interface Plans {
  plans: PlanInfo[];
  templates: Template[];
  can_set_up: boolean;
}

export interface Version {
  id: number;
  name: string;
  kind: "actual" | "budget" | "forecast" | "scenario";
  base_id: number | null;
}

export interface Account {
  id: number;
  name: string;
  parent_id: number | null;
  depth: number;
  is_total: boolean;
  weight: 1 | -1;
  format: Format;
  month_rule: string;
  total_rule: string;
  headline: boolean;
  statement: Statement;
  /** For a balance: the account whose amount of a month earlier it starts with. */
  carries_from: number | null;
}

export interface Model {
  years: { year: number; closed_months: number }[];
  this_year: number;
  versions: Version[];
  accounts: Account[];
  /** What Undo would take back, if anything. */
  undo: string | null;
  is_empty: boolean;
  can_set_up: boolean;
}

export type Locked = "" | "mixed" | "closed" | "rule" | "carried";

export interface GridRow {
  id: number;
  name: string;
  parent: number | null;
  depth: number;
  is_total: boolean;
  /** Whether it is taken off the total above it. */
  subtracts: boolean;
  format: Format;
  values: (number | null)[];
  locked: Locked[];
  /** Which cells differ from the version a scenario is based on. */
  changed: boolean[];
}

export interface GridColumn {
  label: string;
  months: number[];
  closed: boolean;
}

export interface Headline {
  label: string;
  format: Format;
  good: number;
  value: number | null;
  reference: number | null;
}

export interface GridData {
  /** Whether this statement has no numbers in the months that can be typed in. */
  is_empty: boolean;
  columns: GridColumn[];
  rows: GridRow[];
  headlines: Headline[];
  /** The version the headlines are compared with, or empty. */
  reference: string;
}

export interface CompareRow {
  id: number;
  name: string;
  depth: number;
  is_total: boolean;
  format: Format;
  /** 1 when a higher number is better, -1 when it is worse, 0 when it is neither. */
  good: number;
  values: [number | null, number | null];
  monthly: [(number | null)[], (number | null)[]];
}

export interface Entry {
  account: number;
  months: number[];
  typed: string;
}

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A sheet of a file that is being imported. */
export interface FileSheet {
  name: string;
  columns: { year: number | null; months: number[] }[];
  /** Headers that aren't used. */
  ignored: string[];
  /** Cells that should have a number and don't. */
  unreadable: string[];
  rows: FileRow[];
}

export interface FileRow {
  name: string;
  indent: number;
  values: (string | null)[];
  /** The account with the same name, if there is one. */
  account: number | null;
  /** What to do with the line: see sections/finance/budget/imports.py. */
  choice: string;
  has_numbers: boolean;
  /** Which line of the sheet it is part of. */
  parent: number | null;
}

/** What an import did, or would do. */
export interface ImportReport {
  lines: number;
  cells: number;
  years: number[];
  added: string[];
  skipped: string[];
  repeated: string[];
  closed: number;
  turned: boolean;
  differences: { name: string; format: Format; year: number; months: number[]; file: number; plan: number }[];
  more_differences: number;
}

/** An account in Accounting that has amounts in the chosen months. */
export interface LedgerAccount {
  id: number;
  label: string;
  /** Where it is on Accounting's own statements. */
  place: string;
  amount: number;
  /** Which line of the plan it goes to: see sections/finance/budget/ledger.py. */
  choice: string;
  is_saved: boolean;
}

export interface LedgerData {
  accounts: LedgerAccount[];
  /** Lines for money in and money out that belong together. */
  pairs: [number, number][];
  /** The plan's lines that can take amounts, and the totals that a new line can be part of. */
  lines: number[];
  totals: number[];
}

/** What importing from Accounting did, or would do. */
export interface LedgerReport {
  lines: number;
  cells: number;
  added: string[];
  skipped: string[];
  checks: { name: string; line: string; books: number; plan: number }[];
  /** The version that holds the actuals. */
  version: number;
}
