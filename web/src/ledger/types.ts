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
  source: "" | "time" | "payroll";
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
