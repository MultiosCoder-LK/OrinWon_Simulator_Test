import { ChevronDown, Lock, Plus, X } from "lucide-react";
import { useId, useState } from "react";
import { isNumber, keyOf, label } from "./format";
import { describe, isValue, nameOf, useReporting, valueOf } from "./model";
import { Range, useValues } from "./Slicer";
import type { Field, Filter, FilterOp, Kind, Value, Wire } from "./types";

const NAMES: Record<FilterOp, string> = {
  in: "Is one of", "not in": "Isn't one of", between: "Is between", contains: "Contains", starts: "Starts with", blank: "Is blank", "not blank": "Isn't blank",
  period: "Is in", top: "Is among the largest or smallest", compare: "Its total is",
};

function opsFor(field: Field, onVisual: boolean): FilterOp[] {
  if (field.is === "measure") return ["compare"];
  const more: FilterOp[] = onVisual ? ["compare"] : [];
  if (field.kind === "date") return ["period", "between", "in", "not blank", "blank"];
  if (isNumber(field.kind)) return ["between", "in", "not in", "not blank", "blank", ...more];
  if (field.kind === "yes") return ["in"];
  return ["in", "not in", "contains", "starts", "top", "not blank", "blank"];
}

export function newFilter(field: Field): Filter {
  const op = opsFor(field, true)[0]!;
  return { field: field.id, op, values: [], text: op === "period" ? "this year" : "", sign: ">" };
}

/** A list of fields as a drop-down, by table. */
export function FieldSelect({ label: name, value = "", allow = () => true, onChoose, first }: { label: string; value?: string; allow?: (field: Field) => boolean; onChoose: (field: Field) => void; first?: string }) {
  const { model, fields } = useReporting();
  const all = [...fields.values()].filter((field) => !field.error && allow(field));
  return (
    <select className="input small" aria-label={name} value={value} onChange={(event) => { const field = fields.get(event.target.value); if (field) onChoose(field); }}>
      <option value="">{first ?? name}</option>
      {model.tables.map((table) => {
        const here = all.filter((field) => field.table === table.name);
        return here.length > 0 && (
          <optgroup key={table.name} label={table.name}>
            {here.map((field) => <option key={field.id} value={field.id}>{field.name}</option>)}
          </optgroup>
        );
      })}
    </select>
  );
}

export function FilterList({ title, filters, onVisual = false, onChange }: { title: string; filters: Filter[]; onVisual?: boolean; onChange: (filters: Filter[]) => void }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <div className="pane-part">
      <h3>{title}</h3>
      {filters.map((filter, place) => (
        <FilterCard key={place} filter={filter} onVisual={onVisual} open={open === place} onOpen={() => setOpen(open === place ? null : place)}
          onChange={(next) => onChange(filters.map((one, at) => (at === place ? next : one)))}
          onRemove={() => { setOpen(null); onChange(filters.filter((_, at) => at !== place)); }} />
      ))}
      <div className="add-field">
        <Plus size={14} aria-hidden />
        <FieldSelect label={`Add a filter: ${title}`} first="Add a filter" allow={(field) => onVisual || field.is !== "measure"}
          onChoose={(field) => { setOpen(filters.length); onChange([...filters, newFilter(field)]); }} />
      </div>
    </div>
  );
}

function FilterCard({ filter, onVisual, open, onOpen, onChange, onRemove }: { filter: Filter; onVisual: boolean; open: boolean; onOpen: () => void; onChange: (filter: Filter) => void; onRemove: () => void }) {
  const { model, fields } = useReporting();
  const field = fields.get(filter.field);
  const show = (value: unknown, kind: Kind) => label(value as Wire, kind === "whole" ? kind : isNumber(kind) && typeof value === "string" ? "text" : kind);
  if (filter.hidden || !field) {
    return (
      <div className="filter-card">
        <div className="filter-top">
          <span className="filter-name"><Lock size={13} aria-hidden /> <span><b>{field?.name ?? "A field you can't see"}</b></span></span>
          <button type="button" className="visual-tool" onClick={onRemove}><X size={15} aria-hidden /><span className="visually-hidden">Remove this filter</span></button>
        </div>
      </div>
    );
  }
  const ops = opsFor(field, onVisual);
  return (
    <div className="filter-card">
      <div className="filter-top">
        <button type="button" className="filter-name" aria-expanded={open} onClick={onOpen}>
          <ChevronDown size={14} aria-hidden />
          <span><b>{field.name}</b><small>{describe(filter, model, fields, show)}</small></span>
        </button>
        <button type="button" className="visual-tool" onClick={onRemove}><X size={15} aria-hidden /><span className="visually-hidden">Remove the filter on {field.name}</span></button>
      </div>
      {open && (
        <div className="filter-body">
          {ops.length > 1 && (
            <select className="input small" aria-label="How to filter" value={filter.op}
              onChange={(event) => onChange({ field: filter.field, op: event.target.value as FilterOp, values: [], text: "", sign: ">", count: 10 })}>
              {ops.map((op) => <option key={op} value={op}>{NAMES[op]}</option>)}
            </select>
          )}
          <Body filter={filter} field={field} onChange={onChange} />
        </div>
      )}
    </div>
  );
}

function Body({ filter, field, onChange }: { filter: Filter; field: Field; onChange: (filter: Filter) => void }) {
  const { model, fields } = useReporting();
  switch (filter.op) {
    case "in":
    case "not in":
      return <ValueList filter={filter} field={field} onChange={onChange} />;
    case "between":
      return <Range kind={field.kind} current={filter} field={filter.field} edges={null} onChange={(next) => onChange(next[0] ?? { ...filter, low: null, high: null })} />;
    case "period":
      return (
        <select className="input small" aria-label="Period" value={filter.text ?? ""} onChange={(event) => onChange({ ...filter, text: event.target.value })}>
          <option value="">Pick a period</option>
          {Object.entries(model.periods).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
        </select>
      );
    case "contains":
    case "starts":
      return <input className="input small" aria-label="Text" value={filter.text ?? ""} onChange={(event) => onChange({ ...filter, text: event.target.value })} />;
    case "top":
      return (
        <div className="filter-top-n">
          <select className="input small" aria-label="Largest or smallest" value={filter.smallest ? "small" : "large"} onChange={(event) => onChange({ ...filter, smallest: event.target.value === "small" })}>
            <option value="large">Largest</option>
            <option value="small">Smallest</option>
          </select>
          <input className="input small" type="number" aria-label="How many" min={1} max={1000} value={filter.count ?? 10} onChange={(event) => onChange({ ...filter, count: Math.min(1000, Math.max(1, Number(event.target.value) || 1)) })} />
          <FieldSelect label="By" first={filter.by ? nameOf(filter.by, fields, model.aggregates) : "By which number?"} value={filter.by?.field ?? ""} allow={(one) => isValue(one, model)} onChoose={(one) => onChange({ ...filter, by: valueOf(one) })} />
        </div>
      );
    case "compare":
      return (
        <div className="filter-compare">
          <select className="input small" aria-label="How to compare" value={filter.sign ?? ">"} onChange={(event) => onChange({ ...filter, sign: event.target.value })}>
            {Object.entries({ ">": "Above", ">=": "At least", "<": "Below", "<=": "At most", "=": "Exactly", "<>": "Not" }).map(([sign, text]) => <option key={sign} value={sign}>{text}</option>)}
          </select>
          <input className="input small" type="number" step="any" aria-label="Number" value={filter.low === null || filter.low === undefined ? "" : String(filter.low)} onChange={(event) => onChange({ ...filter, low: event.target.value === "" ? null : Number(event.target.value) })} />
          {field.kind === "percent" && <p className="hint">1 is 100%, and 0.25 is 25%.</p>}
        </div>
      );
    default:
      return null;
  }
}

function ValueList({ filter, field, onChange }: { filter: Filter; field: Field; onChange: (filter: Filter) => void }) {
  const [search, setSearch] = useState("");
  const { data, error } = useValues(field.id, [], search, 100);
  const chosen = filter.values ?? [];
  const has = new Set(chosen.map(keyOf));
  const id = useId();
  // What is chosen stays in sight, also when it isn't among the first values.
  const found = data?.values ?? [];
  const known = new Set(found.map(keyOf));
  const values = [...(search ? [] : chosen.filter((value) => !known.has(keyOf(value)))), ...found];
  if (error) return <p className="error">{error}</p>;
  return (
    <div className="value-list" role="group" aria-label={`Values of ${field.name}`}>
      {(!!data?.more || search || values.length > 10) && <input className="input small" type="search" aria-label="Search values" placeholder="Search" value={search} onChange={(event) => setSearch(event.target.value)} />}
      <ul>
        {values.map((value) => (
          <li key={keyOf(value)}>
            <label htmlFor={`${id}${keyOf(value)}`}>
              <input id={`${id}${keyOf(value)}`} type="checkbox" checked={has.has(keyOf(value))}
                onChange={() => onChange({ ...filter, values: has.has(keyOf(value)) ? chosen.filter((one) => keyOf(one) !== keyOf(value)) : [...chosen, value] })} />
              <span>{label(value, field.kind)}</span>
            </label>
          </li>
        ))}
        {!!data?.more && <li className="hint">{data.more.toLocaleString()} more. Search to find them.</li>}
      </ul>
    </div>
  );
}

export type { Value };
