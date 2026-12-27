import { useId, type ReactNode } from "react";
import type { Settings } from "./BudgetPage";
import { STATEMENTS, type Account, type Statement } from "./types";

/** A labeled drop-down. */
export function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string | number;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className="pick">
      <label htmlFor={id}>{label}</label>
      <select id={id} className="input" value={value} onChange={(event) => onChange(event.target.value)}>
        {children}
      </select>
    </div>
  );
}

/** Options that show their place in a tree. */
export function TreeOptions({ items }: { items: Account[] }) {
  return items.map((item) => (
    <option key={item.id} value={item.id}>
      {"\u2003".repeat(item.depth)}
      {item.name}
    </option>
  ));
}

/** A few choices side by side, one of them chosen. */
export function Switch<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: Record<T, string>;
  onChange: (value: T) => void;
}) {
  return (
    <div className="pick">
      <span className="pick-label" aria-hidden="true">
        {label}
      </span>
      <div className="switcher" role="group" aria-label={label}>
        {(Object.keys(options) as T[]).map((option) => (
          <button key={option} type="button" aria-pressed={option === value} onClick={() => onChange(option)}>
            {options[option]}
          </button>
        ))}
      </div>
    </div>
  );
}

export function chosenStatement(settings: Settings): Statement {
  return settings.get("statement") === "cash" ? "cash" : "income";
}

/** Switches between the income statement and the cash flow. */
export function StatementSwitch({ settings }: { settings: Settings }) {
  return (
    <Switch
      label="Statement"
      value={chosenStatement(settings)}
      options={STATEMENTS}
      onChange={(statement) => settings.set({ statement })}
    />
  );
}

/** The name of something new or renamed, as the first field of a dialog. */
export function NameField({
  value,
  onChange,
  placeholder,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}) {
  const id = useId();
  return (
    <div className="form-row">
      <label htmlFor={id}>Name</label>
      <input
        id={id}
        className="input"
        placeholder={placeholder}
        autoComplete="off"
        maxLength={60}
        required
        autoFocus
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}
