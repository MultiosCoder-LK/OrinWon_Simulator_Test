export type FormKind = "report" | "trip";
export type FormStatus = "draft" | "returned" | "manager" | "payable" | "approved" | "to_pay" | "paid";

export interface Category {
  id: number;
  name: string;
  kind: "" | "mileage";
  most: number | null;
  active: boolean;
}

export interface Basics {
  today: string;
  /** Who the person is as an employee, if their login is connected to one. */
  me: number | null;
  company: string;
  settings: { receipt_from: number; quote_from: number; late_days: number };
  categories: Category[];
  mileage: { starts: string; rate: number }[];
  file_types: string;
  /** Empty for someone who can only travel themselves. */
  employees: { id: number; name: string }[];
}

/** A trip or an expense report in a list. */
export interface FormRow {
  id: number;
  kind: FormKind;
  name: string;
  title: string;
  employee: string;
  employee_id: number;
  starts: string | null;
  ends: string | null;
  status: FormStatus;
  waits_for: string;
  total: number;
  owed: number;
  items: number;
  mine: boolean;
}

export interface StoredFile {
  id: number;
  file_name: string;
  size: number;
}

export interface Expense {
  id: number;
  employee_id: number;
  form_id: number | null;
  category_id: number;
  category: string;
  category_kind: Category["kind"];
  day: string;
  merchant: string;
  city: string;
  note: string;
  amount: number;
  currency: string;
  foreign_amount: number | null;
  exchange: number | null;
  miles: number | null;
  paid_by: "employee" | "card";
  receipts: StoredFile[];
  stops: string[];
  warnings: string[];
}

/** What a trip is expected to cost, with its quotes. */
export interface Cost {
  id: number;
  category_id: number;
  category: string;
  vendor: string;
  note: string;
  amount: number;
  quotes: StoredFile[];
  stops: string[];
  warnings: string[];
}

interface Posted {
  id: number;
  kind: string;
  label: string;
  total: number;
  left?: number;
}

export interface FormDetail extends FormRow {
  purpose: string;
  version: number;
  raw_status: "draft" | "returned" | "manager" | "payable" | "approved";
  manager: string | null;
  can_edit: boolean;
  can_take_back: boolean;
  can_decide: boolean;
  can_undo: boolean;
  /** An approved trip that an expense report can be started for. */
  can_report: boolean;
  expenses: Expense[];
  costs: Cost[];
  posted: { bill: Posted | null; entry: Posted | null };
  related: FormRow[];
  steps: { at: string; who: string; action: string; stage: "" | "manager" | "payable"; note: string }[];
}

export interface Setup {
  settings: {
    receipt_from: number;
    late_days: number;
    quote_from: number;
    card_account_id: number | null;
  };
  categories: (Category & { account_id: number | null })[];
  mileage: { starts: string; rate: number }[];
  accounts: { id: number; label: string; spending: boolean }[];
}
