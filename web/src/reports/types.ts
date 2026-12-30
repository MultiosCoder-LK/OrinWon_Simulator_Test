/** What the reporting tool sends and gets. The Python side is in sections/reporting/tool. */

export type Kind = "money" | "dollars" | "number" | "whole" | "percent" | "text" | "date" | "yes" | "any" | "";
export type Wire = string | number | boolean | null;
export type Aggregate = "" | "sum" | "average" | "min" | "max" | "count" | "distinct" | "median";

/** A field of a table, or one that someone made. */
export interface Field {
  /** "Ledger[Amount]", or "#12" for one that someone made. */
  id: string;
  name: string;
  kind: Kind;
  about: string;
  table: string;
  is: "field" | "measure" | "column";
  error: string;
  /** It is new in the database, and no user group sees it yet. */
  admins?: boolean;
}

export interface Table {
  name: string;
  section: string;
  about: string;
  /** Says more about other tables, such as Accounts, instead of having something that happened. */
  lookup: boolean;
  links: string[];
  rows: number;
  fields: { id: string; name: string; kind: Kind; about: string; admins: boolean }[];
}

export interface FunctionInput {
  name: string;
  how: "value" | "expression";
}

/** A measure, calculated column or function. */
export interface Custom {
  id: string;
  kind: "measure" | "column" | "function";
  name: string;
  table: string;
  about: string;
  type: string;
  shown: Kind;
  /** What someone chose to show it as, or nothing when it follows from the formula. */
  format: string;
  ready: boolean;
  error: string;
  inputs: FunctionInput[];
  formula: string;
  version: number;
}

export interface FunctionHelp {
  name: string;
  shape: string;
  about: string;
  group: string;
}

export interface Model {
  today: string;
  taken_at: number;
  tables: Table[];
  custom: Custom[];
  functions: FunctionHelp[];
  aggregates: Record<string, string>;
  periods: Record<string, string>;
  formats: Record<string, string>;
  can: { build: boolean; formulas: boolean; write: boolean; admin: boolean };
}

export interface Value {
  field: string;
  agg?: Aggregate;
  name?: string;
  format?: string;
  share?: boolean;
}

export type FilterOp = "in" | "not in" | "between" | "contains" | "starts" | "blank" | "not blank" | "period" | "top" | "compare";

export interface Filter {
  field: string;
  op: FilterOp;
  values?: Wire[];
  low?: Wire;
  high?: Wire;
  text?: string;
  count?: number;
  by?: Value | null;
  smallest?: boolean;
  sign?: string;
  agg?: Aggregate;
  /** Its values were left out, because this person can't see the field. */
  hidden?: boolean;
}

export interface Sort {
  by: "group" | "value";
  index: number;
  down: boolean;
}

export type VisualKind =
  | "card" | "column" | "stacked-column" | "bar" | "stacked-bar" | "line" | "area" | "scatter" | "share" | "table" | "matrix" | "slicer" | "text";

export interface Visual {
  id: string;
  kind: VisualKind;
  title: string;
  x: number;
  y: number;
  w: number;
  h: number;
  groups: string[];
  series: string | null;
  values: Value[];
  filters: Filter[];
  picked: Filter[];
  sort: Sort | null;
  limit: number | null;
  text: string;
  options: Record<string, boolean | number | string>;
}

export interface Page {
  id: string;
  name: string;
  filters: Filter[];
  visuals: Visual[];
}

export interface Definition {
  filters: Filter[];
  pages: Page[];
}

export interface Report {
  id: string;
  name: string;
  summary: string;
  shared: boolean;
  version: number;
  definition: Definition;
  ready: boolean;
  can_change: boolean;
  mine: boolean;
  owner: string;
  hidden: boolean;
}

export interface Query {
  groups: string[];
  series: string | null;
  values: Value[];
  filters: Filter[];
  sort: Sort | null;
  limit: number;
  totals: boolean;
  subtotals: boolean;
  fold: number | null;
}

type Cells = Wire[];

export interface Answer {
  groups: { field: string; name: string; kind: Kind }[];
  series: { field: string; name: string; kind: Kind } | null;
  values: { name: string; kind: Kind }[];
  heads: Wire[];
  /** The last head stands for all others together. */
  other: boolean;
  keys: Wire[][];
  /** By row, then head, then value. */
  cells: Cells[][];
  row_totals: Cells[] | null;
  head_totals: Cells[] | null;
  total: Cells | null;
  subtotals?: { key: Wire[]; cells: Cells[]; total: Cells }[];
  more: number;
  notes: string[];
  ms: number;
}
