// What sections/accounting/ledger/routes.py sends. Days are text such as 2026-12-31.

export type Kind = "journal" | "invoice" | "payment" | "bill" | "bill_payment";
export type PartyKind = "customer" | "vendor";
export type Status = "open" | "partial" | "overdue" | "paid" | "posted" | "voided";

/** What each kind of transaction is called, and who it is with. */
export const KINDS: Record<Kind, { name: string; plural: string; party?: PartyKind }> = {
  journal: { name: "Journal entry", plural: "Journal entries" },
  invoice: { name: "Invoice", plural: "Invoices", party: "customer" },
  payment: { name: "Customer payment", plural: "Customer payments", party: "customer" },
  bill: { name: "Bill", plural: "Bills", party: "vendor" },
  bill_payment: { name: "Bill payment", plural: "Bill payments", party: "vendor" },
};

export const PARTIES: Record<PartyKind, { name: string; plural: string }> = {
  customer: { name: "Customer", plural: "Customers" },
  vendor: { name: "Vendor", plural: "Vendors" },
};

export interface Account {
  id: number;
  number: string;
  name: string;
  /** How its type behaves, such as "bank". */
  type: string;
  type_id: number;
  type_name: string;
  /** The account is one the system posts to by itself. */
  role: string | null;
  active: boolean;
  cash_flow: string | null;
  is_income: boolean;
  balance: number;
}

export interface AccountType {
  id: number;
  name: string;
  base: string;
  /** Where it is on the statements. */
  place: string;
  side: "Debit" | "Credit";
  active: boolean;
  /** One that every company starts with. */
  standard: boolean;
  /** How many accounts have it. */
  accounts: number;
}

export interface Party {
  id: number;
  kind: PartyKind;
  name: string;
  email: string;
  phone: string;
  address: string;
  terms_days: number;
  active: boolean;
  balance: number;
}

export interface Basics {
  settings: { company: string; fiscal_month: number; closed_through: string | null };
  today: string;
  accounts: Account[];
  types: AccountType[];
  /** Where an added type can be on the statements. */
  bases: Record<string, string>;
  parties: Party[];
  is_empty: boolean;
  has_example: boolean;
  can_set_up: boolean;
}

export interface TransactionRow {
  id: number;
  kind: Kind;
  label: string;
  day: string;
  due: string | null;
  party_id: number | null;
  party: string | null;
  reference: string;
  memo: string;
  total: number;
  open: number;
  status: Status;
}

export interface TransactionList {
  count: number;
  total: number;
  open: number;
  page_size: number;
  rows: TransactionRow[];
}

export interface TransactionLine {
  part: "main" | "line" | "tax";
  account: number;
  name: string;
  party: number | null;
  party_name: string | null;
  memo: string;
  debit: number | null;
  credit: number | null;
  amount: number;
  quantity: number | null;
  rate: number | null;
}

export interface Transaction extends TransactionRow {
  version: number;
  /** The tool that posted it, which is the only place to change it. */
  source: "" | "time" | "payroll" | "travel";
  tax_rate: number;
  company: string;
  party_details: { name: string; email: string; phone: string; address: string } | null;
  lines: TransactionLine[];
  related: { id: number; kind_name: string; label: string; day: string; amount: number; voided: boolean }[];
  notes: { at: string; who: string; action: string; changes: [string, string, string][] }[];
  /** Whether its date is in closed months. */
  locked: boolean;
  /** The finished reconciliation it is part of. */
  reconciled: { id: number; name: string; last: string } | null;
}

export type ReportName = "income" | "balance" | "cash" | "trial" | "receivable" | "payable";

export const REPORTS: Record<ReportName, string> = {
  income: "Income statement",
  balance: "Balance sheet",
  cash: "Cash flow statement",
  trial: "Trial balance",
  receivable: "Unpaid invoices by age",
  payable: "Unpaid bills by age",
};

export interface ReportColumn {
  label: string;
  kind: "money" | "percent";
  first: string | null;
  last: string | null;
}

export interface ReportRow {
  name: string;
  values: (number | null)[];
  depth: number;
  kind: "line" | "heading" | "total" | "result";
  account: number | null;
  party: number | null;
  first: string | null;
  link: "income" | null;
  /** The line of the cash flow statement that this is. */
  cash: string | null;
}

/** What an account's payments can be on the cash flow statement. */
export const CASH_FLOW = {
  customers: "Received from customers",
  vendors: "Paid to vendors and for expenses",
  employees: "Paid to employees and for payroll taxes",
  sales_tax: "Sales tax",
  interest: "Interest",
  income_tax: "Income taxes",
  operating: "Other operating cash",
  assets: "Long-term assets (investing)",
  loans: "Loans (financing)",
  owners: "Owners (financing)",
};

export interface CashLine {
  name: string;
  period: string;
  total: number;
  rows: { id: number; label: string; day: string; party: string | null; memo: string; amount: number }[];
}

export interface Report {
  title: string;
  period: string;
  columns: ReportColumn[];
  rows: ReportRow[];
  warning: string;
}

export interface Register {
  account: number;
  name: string;
  type: string;
  opening: number;
  closing: number;
  lines: {
    id: number;
    label: string;
    day: string;
    party: string | null;
    memo: string;
    debit: number | null;
    credit: number | null;
    balance: number;
    reconciled: boolean;
  }[];
}

export interface Home {
  compared_with: string;
  kpis: { key: "income" | "costs" | "net"; name: string; good: 1 | -1; value: number; before: number }[];
  cash: number;
  receivable: number;
  payable: number;
  reminders: {
    key: "late_invoices" | "late_bills" | "bills" | "close";
    count: number | null;
    total: number | null;
    month?: string;
  }[];
  banks: { id: number; name: string; balance: number }[];
  largest: { id: number; name: string; amount: number }[];
  trend: { months: string[]; income: number[]; costs: number[] };
  recent: TransactionRow[];
}

export interface Found {
  type: "transaction" | "party" | "account";
  id: number;
  name: string;
  detail: string;
  total: number | null;
}

/** An account in the list of what is reconciled. */
export interface ReconcileRow {
  account: number;
  name: string;
  balance: number;
  through: string | null;
  in_progress: number | null;
}

export interface ReconcileAccount {
  account: number;
  name: string;
  /** Where the next one starts and what it starts from, or null before the first one. */
  next_first: string | null;
  opening: number | null;
  in_progress: number | null;
  past: { id: number; first: string; last: string; closing: number; finished: boolean; finished_at: string | null }[];
}

/** A line of a statement. Its amount is above zero when it makes the balance grow. */
export interface StatementLine {
  day: string;
  description: string;
  amount: number;
}

export interface StatementFile {
  lines: StatementLine[];
  unread: string[];
  unread_count: number;
  /** The file seems to count the other way around. */
  turned: boolean;
}

export interface OwnLine {
  id: number;
  transaction_id: number;
  label: string;
  day: string;
  reference: string;
  party: string | null;
  memo: string;
  amount: number;
}

export type OutsideLine = StatementLine & { id: number };

export interface Reconciliation {
  id: number;
  account: number;
  name: string;
  first: string;
  last: string;
  opening: number;
  closing: number;
  finished: boolean;
  finished_at: string | null;
  finished_by: string | null;
  is_latest: boolean;
  has_statement: boolean;
  balance: number;
  only_in_ledger: OwnLine[];
  only_in_ledger_total: number;
  only_on_statement: OutsideLine[];
  only_on_statement_total: number;
  matched: { statement: OutsideLine | null; lines: OwnLine[] }[];
  expected: number;
  unexplained: number;
  difference: number;
  drift: number;
  drift_before: string;
  can_finish: boolean;
}

/** What a vendor's W-9 says. The number is masked. */
export interface VendorTaxInfo {
  box: string;
  name: string;
  class: string;
  attorney: boolean;
  tin_kind: "ein" | "ssn";
  tin: string;
  has_tin: boolean;
  street: string;
  room: string;
  city: string;
  state: string;
  zip: string;
  tip_code: string;
  w9_day: string | null;
}

export type FormKind = "nec" | "misc";

export interface Box1099 {
  key: string;
  form: FormKind;
  number: string;
  name: string;
  limit: number | null;
  kind: "income" | "part" | "withheld" | "check";
}

export interface Payer1099 {
  name: string;
  ein: string;
  street: string;
  room: string;
  city: string;
  state: string;
  zip: string;
  phone: string;
  states: Record<string, string>;
}

export interface Form1099 {
  year: number;
  kind: FormKind;
  payer: Omit<Payer1099, "states">;
  vendor: { id: number; name: string; tin: string; street: string; room: string; city: string; state: string; zip: string };
  boxes: Record<string, number>;
  tip_code: string;
  state: { state: string; number: string; income: number } | null;
}

export type Status1099 = "draft" | "issued" | "changed" | "none";

interface Row1099 {
  party_id: number;
  name: string;
  total: number;
  status: Status1099;
  /** Why there is no form. */
  why: string;
  forms: Partial<Record<FormKind, Form1099>>;
  problems: string[];
  warnings: string[];
  has_tin: boolean;
}

export interface List1099 {
  year: number;
  years: number[];
  rows: (Row1099 & { issued: boolean })[];
  payer: Payer1099;
  payer_problems: string[];
  accounts: Record<string, string>;
  boxes: Box1099[];
  totals: Record<string, number>;
  count: number;
  limit: number;
  due: Record<"nec" | "misc" | "misc_attorney" | "misc_paper" | "misc_online", string>;
  online_from: number;
  notes: string[];
  is_over: boolean;
  states: string[];
}

export interface Details1099 extends Row1099 {
  year: number;
  years: number[];
  issued: Partial<Record<FormKind, { form: Form1099; corrected: boolean; at: string; who: string }>>;
  tax: VendorTaxInfo;
  boxes: Box1099[];
  lines: {
    id: number;
    label: string;
    day: string;
    bill_id: number;
    bill: string;
    by_card: boolean;
    account: string;
    memo: string;
    amount: number;
    /** The box it goes in, or none. */
    box: string;
  }[];
  entries: { id: number; box: string; amount: number; note: string }[];
  /** How many journal entries name this vendor. */
  by_journal: number;
  payer_problems: string[];
  /** Whether something was issued before, taken back or not. */
  replaces: boolean;
}
