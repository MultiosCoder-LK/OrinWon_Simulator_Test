import { Download } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Select } from "../budget/Controls";
import { Go, useLedger } from "./context";
import { period, PERIODS, type Period, type PeriodName } from "./days";
import type { Account, PartyKind, Status } from "./types";

const STATUSES: Record<Status, string> = {
  open: "Open",
  partial: "Partly paid",
  overdue: "Overdue",
  paid: "Paid",
  posted: "Posted",
  voided: "Voided",
};

export function StatusPill({ status }: { status: Status }) {
  return <span className={`pill pill-${status}`}>{STATUSES[status]}</span>;
}

/** The title of a view, with its buttons on the right. */
export function Head({ title, detail, children }: { title: ReactNode; detail?: ReactNode; children?: ReactNode }) {
  return (
    <header className="view-head">
      <div>
        <h2>{title}</h2>
        {detail && <p className="hint">{detail}</p>}
      </div>
      <div className="view-actions">{children}</div>
    </header>
  );
}

/** A button that opens a list. It closes on Escape, or on a click outside or on an item. */
export function Menu({ label, className, children }: { label: ReactNode; className?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const frame = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    function outside(event: Event) {
      if (!frame.current?.contains(event.target as Node)) setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div ref={frame} className="menu">
      <button ref={button} type="button" className={className} aria-expanded={open} onClick={() => setOpen(!open)}>
        {label}
      </button>
      {open && (
        <div className="menu-list" onClick={() => setOpen(false)}>
          {children}
        </div>
      )}
    </div>
  );
}

/** Downloads what is on screen. `from` is an address that takes a format. */
export function Export({ from, params }: { from: string; params: Record<string, string | number | null> }) {
  const { path } = useLedger();
  function href(format: string) {
    const search = new URLSearchParams({ format });
    for (const [name, value] of Object.entries(params)) if (value) search.set(name, String(value));
    return `${path}/${from}?${search}`;
  }
  return (
    <Menu
      className="button button-quiet with-icon"
      label={
        <>
          <Download size={18} aria-hidden />
          Export
        </>
      }
    >
      <a href={href("xlsx")} download>
        Excel
      </a>
      <a href={href("csv")} download>
        CSV
      </a>
    </Menu>
  );
}

export function DayInput({ label, value, onChange }: { label: string; value: string; onChange: (day: string) => void }) {
  return (
    <label className="pick">
      <span className="pick-label">{label}</span>
      <input type="date" className="input" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

/** Usual periods to choose from, and two days for any other. */
export function PeriodPicker({ value, onChange, any }: { value: Period; onChange: (period: Period) => void; any?: boolean }) {
  const { today, settings } = useLedger().basics;
  const names = Object.keys(PERIODS) as PeriodName[];
  const known = names.find((name) => {
    const { first, last } = period(name, today, settings.fiscal_month);
    return first === value.first && last === value.last;
  });
  return (
    <>
      <Select
        label="Period"
        value={known ?? (any && !value.first && !value.last ? "all" : "custom")}
        onChange={(name) => {
          if (name === "all") onChange({ first: "", last: "" });
          else if (name !== "custom") onChange(period(name as PeriodName, today, settings.fiscal_month));
        }}
      >
        {any && <option value="all">All dates</option>}
        {names.map((name) => (
          <option key={name} value={name}>
            {PERIODS[name]}
          </option>
        ))}
        <option value="custom">Other dates</option>
      </Select>
      <DayInput label="From" value={value.first} onChange={(first) => (first || any) && onChange({ ...value, first })} />
      <DayInput label="To" value={value.last} onChange={(last) => (last || any) && onChange({ ...value, last })} />
    </>
  );
}

/** Accounts to choose from, grouped by type. An inactive one shows only where it is already used. */
export function AccountOptions({ chosen, allow = () => true }: { chosen: string; allow?: (account: Account) => boolean }) {
  const { accounts, types } = useLedger().basics;
  const shown = accounts.filter((account) => String(account.id) === chosen || (account.active && allow(account)));
  return types.map((type) => {
    const group = shown.filter((account) => account.type_id === type.id);
    return (
      group.length > 0 && (
        <optgroup key={type.id} label={type.name}>
          {group.map((account) => (
            <option key={account.id} value={account.id}>
              {account.number} {account.name}
            </option>
          ))}
        </optgroup>
      )
    );
  });
}

export function PartyOptions({ chosen, kind }: { chosen: string; kind: PartyKind }) {
  return useLedger()
    .basics.parties.filter((party) => party.kind === kind && (party.active || String(party.id) === chosen))
    .map((party) => (
      <option key={party.id} value={party.id}>
        {party.name}
      </option>
    ));
}

export function PartyLink({ id, name }: { id: number | null; name: string | null }) {
  const party = useLedger().basics.parties.find((known) => known.id === id);
  if (!id) return null;
  return (
    <Go view="party" params={{ id, kind: party?.kind }}>
      {name}
    </Go>
  );
}
