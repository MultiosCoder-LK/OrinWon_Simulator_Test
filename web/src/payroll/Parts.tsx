import { useId, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { Download } from "lucide-react";
import { Dialog } from "../budget/Dialog";
import { amount } from "../ledger/amounts";
import { showDay } from "../ledger/days";
import { Menu } from "../ledger/Parts";
import { useRights } from "../rights";
import { Book, placeOf, usePay } from "./context";
import type { Entry, EntryLine, Period } from "./types";

const HOURS = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const STAMP = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short" });
const CLOCK = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" });
const WEEKDAY = new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });

export function hours(minutes: number | undefined | null): string {
  return minutes ? HOURS.format(minutes / 60) : "";
}

/** Added pay, such as a night differential, is for hours that another line has already. */
export function hoursIn<T extends { code: string }>(lines: T[], of: (line: T) => number): number {
  return lines.reduce((sum, line) => sum + (line.code.startsWith("+") ? 0 : of(line)), 0);
}

export function stamp(at: string): string {
  return STAMP.format(new Date(at));
}

/** A time such as 13:05 as 1:05 PM. */
export function clock(time: string): string {
  return CLOCK.format(new Date(`2000-01-01T${time}Z`));
}

export function weekday(day: string): string {
  return WEEKDAY.format(new Date(`${day}T00:00:00Z`));
}

export function span({ first, last }: { first: string; last: string }): string {
  if (first === last) return showDay(first);
  const start = first.slice(0, 4) === last.slice(0, 4) ? showDay(first).replace(/, \d+$/, "") : showDay(first);
  return `${start} – ${showDay(last)}`;
}

/** A labeled text field, for dialogs and forms. */
export function Field({
  label,
  hint,
  value,
  onChange,
  ...rest
}: { label: string; hint?: string; value: string; onChange: (value: string) => void } & Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "value" | "onChange"
>) {
  const id = useId();
  return (
    <div className="form-row">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        className="input"
        maxLength={rest.type === "date" ? undefined : 200}
        aria-describedby={hint ? `${id}hint` : undefined}
        {...rest}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
      {hint && (
        <span id={`${id}hint`} className="hint">
          {hint}
        </span>
      )}
    </div>
  );
}

/** A labeled text field of several lines. */
export function Lines({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const id = useId();
  return (
    <div className="form-row">
      <label htmlFor={id}>{label}</label>
      <textarea id={id} className="input" rows={3} maxLength={300} value={value} onChange={(event) => onChange(event.target.value)} />
    </div>
  );
}

export function Pick({
  label,
  hint,
  value,
  onChange,
  disabled,
  children,
}: {
  label: string;
  hint?: string;
  value: string | number;
  onChange: (value: string) => void;
  disabled?: boolean;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className="form-row">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="input" disabled={disabled} value={value} onChange={(event) => onChange(event.target.value)}>
        {children}
      </select>
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

export function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className="check">
      <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      {label}
    </label>
  );
}

/** Labor accounts to choose from. An inactive one shows only where it is already used. */
export function LaborOptions({ chosen }: { chosen: number | string }) {
  return usePay()
    .basics.labor.filter((labor) => labor.active || String(labor.id) === String(chosen))
    .map((labor) => (
      <option key={labor.id} value={labor.id}>
        {labor.code} {labor.name}
      </option>
    ));
}

export function PeriodSelect({ value, onChange, of }: { value: string; onChange: (first: string) => void; of?: Period[] }) {
  const { periods: mine, today } = usePay().basics;
  const periods = of ?? mine;
  const id = useId();
  function when(period: Period): string {
    return period.first <= today && today <= period.last ? " (now)" : "";
  }
  return (
    <div className="pick">
      <label htmlFor={id}>Pay period</label>
      <select id={id} className="input" value={value} onChange={(event) => onChange(event.target.value)}>
        {!periods.some((period) => period.first === value) && <option value={value}>From {showDay(value)}</option>}
        {periods.map((period) => (
          <option key={period.first} value={period.first}>
            {span(period)}
            {when(period)}
          </option>
        ))}
      </select>
    </div>
  );
}

/** The pay period code to look at. With only one there is nothing to choose. */
export function CodeSelect({ value, onChange }: { value: number; onChange: (id: number) => void }) {
  const { calendars } = usePay().basics;
  const id = useId();
  const shown = calendars.filter((row) => row.active || row.id === value);
  if (shown.length < 2) return null;
  return (
    <div className="pick">
      <label htmlFor={id}>Pay period code</label>
      <select id={id} className="input" value={value} onChange={(event) => onChange(Number(event.target.value))}>
        {shown.map((row) => (
          <option key={row.id} value={row.id}>
            {row.code}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Where a journal entry debits and credits, with the accounts it will create. */
export function EntryTable({ lines }: { lines: EntryLine[] }) {
  const total = lines.reduce((sum, line) => sum + Math.max(Math.round(line.amount * 100), 0), 0) / 100;
  return (
    <div className="table-frame list">
      <table>
        <thead>
          <tr>
            <th scope="col">Account</th>
            <th className="number">Debit</th>
            <th className="number">Credit</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              <td>
                {line.number} {line.name} {line.is_new && <span className="pill">New account</span>}
              </td>
              <td className="number">{line.amount > 0 && amount(line.amount)}</td>
              <td className="number">{line.amount < 0 && amount(-line.amount)}</td>
            </tr>
          ))}
          <tr className="total">
            <td>Total</td>
            <td className="number">{amount(total)}</td>
            <td className="number">{amount(total)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export function EntryLink({ entry }: { entry: Entry | null }) {
  if (!entry) return null;
  return (
    <Book view="transaction" params={{ id: entry.id }}>
      {entry.label}
      {entry.voided && " (voided)"}
    </Book>
  );
}

/** What stands in the way of a step. */
export function Problems({ items, title }: { items: string[]; title: string }) {
  if (items.length === 0) return null;
  return (
    <section className="scenario-bar problems">
      <div>
        <strong>{title}</strong>
        <ul>
          {items.slice(0, 8).map((item) => (
            <li key={item}>{item}</li>
          ))}
          {items.length > 8 && <li>And {items.length - 8} more</li>}
        </ul>
      </div>
    </section>
  );
}

export function Downloads({
  from,
  params,
  withNumbers = false,
}: {
  from: string;
  params: Record<string, string>;
  /** Whether the file lists Social Security numbers, which are masked unless someone picks the full ones. */
  withNumbers?: boolean;
}) {
  const { path } = usePay();
  const { may } = useRights();
  const href = (format: string, more = {}) => `${path}/${from}?${new URLSearchParams({ ...params, format, ...more })}`;
  return (
    <Menu
      className="button button-quiet with-icon"
      label={
        <>
          <Download size={18} aria-hidden />
          Download
        </>
      }
    >
      <a href={href("xlsx")} download>
        Excel
      </a>
      <a href={href("csv")} download>
        CSV
      </a>
      {withNumbers && may("full", placeOf("payroll", "w2s"), placeOf("payroll", "quarters")) && (
        <>
          <a href={href("xlsx", { full: "true" })} download>
            Excel with full Social Security numbers
          </a>
          <a href={href("csv", { full: "true" })} download>
            CSV with full Social Security numbers
          </a>
        </>
      )}
    </Menu>
  );
}

/** A button that asks before it does something. */
export function Ask({
  label,
  title,
  action,
  className = "button button-quiet",
  onYes,
  children,
}: {
  label: string;
  title: string;
  action: string;
  className?: string;
  onYes: () => Promise<unknown>;
  children?: ReactNode;
}) {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <button data-writes type="button" className={className} onClick={() => setAsking(true)}>
        {label}
      </button>
      {asking && (
        <Dialog title={title} action={action} onSubmit={onYes} onClose={() => setAsking(false)}>
          <p>{children}</p>
        </Dialog>
      )}
    </>
  );
}
