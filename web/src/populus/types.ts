import type { CheckRow, Employee, PersonLeave } from "../payroll/types";

/** The words for what is chosen from a short list. */
export interface Choices {
  schedules: Record<string, string>;
  worker_types: Record<string, string>;
  ends: Record<string, string>;
  credentials: Record<string, string>;
  filings: Record<string, string>;
  documents: { kind: string; name: string; is_tax: boolean }[];
  /** What a file input accepts. */
  file_types: string;
}

/** Someone in the directory. */
export interface PersonRow {
  id: number;
  number: number;
  name: string;
  preferred_name: string;
  job_title: string;
  email: string;
  state: string;
  hired: string;
  ended: string | null;
  manager_id: number | null;
  manager: string;
  location_id: number | null;
  location: string;
  schedule: string;
  worker_type: string;
  grade: string;
  union: string;
  sca: string;
  labor: string;
  pay_kind: "hourly" | "salary";
  pay_rate: number;
  months: number;
  clocked_in: boolean;
  flags: string[];
}

export interface Overview {
  people: number;
  full: number;
  union: number;
  sca: number;
  hired: number;
  left: number;
  yearly_pay: number;
  attention: { id: number; name: string; flags: string[] }[];
  coming: { id: number; name: string; day: string; text: string }[];
}

export interface Contact {
  id: number;
  kind: "emergency" | "dependent";
  name: string;
  relationship: string;
  phone: string;
  birth_date: string | null;
}

export interface Credential {
  id: number;
  kind: string;
  name: string;
  issuer: string;
  earned: string | null;
  expires: string | null;
}

export interface Paper {
  id: number;
  kind: string;
  name: string;
  is_tax: boolean;
  file_name: string;
  size: number;
  signed: string | null;
  shared: boolean;
  at: string;
  who: string;
}

export interface TimePeriod {
  first: string;
  last: string;
  worked: number;
  overtime: number;
  leave: number;
  status: "open" | "approved" | "exported" | "paid";
  check: { id: number; number: number } | null;
}

export interface Happening {
  kind: string;
  day: string;
  /** Each is a field with what it was before and after. */
  changes: [string, string, string][];
  reason: string;
  at: string;
  who: string;
}

interface Someone {
  id: number;
  name: string;
  job_title: string;
}

interface Agreement {
  name: string;
  number: string;
  ends: string | null;
}

/** Someone's record with their time and pay. Without what is optional, it is what they see about themselves. */
export interface Person
  extends Pick<
    Employee,
    | "id" | "number" | "name" | "email" | "address" | "ssn_last4" | "has_ssn" | "state" | "labor_id" | "hired" | "ended" | "flsa_exempt"
    | "filing" | "two_jobs" | "credits" | "other_income" | "deductions" | "extra" | "exempt" | "rates" | "enrollments"
  > {
  /** Pay period codes with the day they start, newest first. */
  calendars: { starts: string; code: string }[];
  /** The last day that they were paid for. Only for admins. */
  paid_through: string | null;
  preferred_name: string;
  birth_date: string | null;
  phone: string;
  personal_email: string;
  street: string;
  city: string;
  home_state: string;
  zip: string;
  job_title: string;
  schedule: string;
  weekly_hours: number;
  worker_type: string;
  location_id: number | null;
  grade_id: number | null;
  manager_id: number | null;
  union_id: number | null;
  sca_id: number | null;
  sca_occupation: string;
  sca_wage: number | null;
  i9_done: string | null;
  authorized_until: string | null;
  manager: Someone | null;
  reports: Someone[];
  location: Location | null;
  grade: { code: string; name: string; least?: number; most?: number } | null;
  union: Agreement | null;
  sca: (Agreement & { welfare: number | null }) | null;
  labor: string;
  months: number;
  contacts: Contact[];
  credentials: Credential[];
  documents: Paper[];
  time: { clocked_in: string | null; periods: TimePeriod[] };
  leave: PersonLeave;
  checks: CheckRow[];
  year: { year: number; gross: number; net: number; taxes: number; deductions: number; employer: number };
  user_id?: number | null;
  end_kind?: string;
  end_reason?: string;
  may_return?: boolean | null;
  flags?: string[];
  events?: Happening[];
  logins?: { id: number; name: string }[];
}

export interface Location {
  id: number;
  name: string;
  address: string;
  state: string;
  active: boolean;
  people: number;
}

export interface Grade {
  id: number;
  code: string;
  name: string;
  least: number;
  most: number;
  active: boolean;
  people: number;
}

export interface AgreementRow extends Agreement {
  id: number;
  kind: "union" | "sca";
  welfare: number | null;
  active: boolean;
  people: number;
}

export interface Setup {
  locations: Location[];
  grades: Grade[];
  agreements: AgreementRow[];
}
