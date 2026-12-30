import { Search } from "lucide-react";
import { useId, useState } from "react";
import { isNumber, keyOf, label } from "./format";
import { counts, useAsk, useReporting } from "./model";
import type { Filter, Kind, Visual, Wire } from "./types";

interface Values {
  values: Wire[];
  more: number;
  edges: [Wire, Wire] | null;
  kind: Kind;
}

export function useValues(field: string | null, filters: Filter[], search = "", limit = 200, beside: string[] = []) {
  return useAsk<Values>("values", field ? { field, filters: filters.filter(counts), search, limit, beside } : null, search ? 200 : 0);
}

export function styleOf(visual: Visual, kind: Kind): string {
  const chosen = visual.options.style;
  if (typeof chosen === "string" && chosen) return chosen;
  return kind === "date" ? "period" : isNumber(kind) && kind !== "whole" ? "range" : "list";
}

/** Something on the page that filters the visuals around it. */
export function Slicer({ visual, filters, picked, beside, onPick }: { visual: Visual; beside: string[]; filters: Filter[]; picked: Filter[]; onPick: (picked: Filter[]) => void }) {
  const { fields, model } = useReporting();
  const [search, setSearch] = useState("");
  const field = visual.groups[0]!;
  const known = fields.get(field);
  const kind = known?.kind ?? "text";
  const style = styleOf(visual, kind);
  const { data, error } = useValues(field, [...filters, ...visual.filters], search, 300, beside);
  const name = visual.title || known?.name || "Slicer";
  const id = useId();
  const current = picked[0];
  const chosen = current?.op === "in" ? (current.values ?? []) : [];
  const has = new Set(chosen.map(keyOf));
  const single = visual.options.single === true;

  function toggle(value: Wire) {
    const after = has.has(keyOf(value)) ? chosen.filter((one) => keyOf(one) !== keyOf(value)) : single ? [value] : [...chosen, value];
    onPick(after.length ? [{ field, op: "in", values: after }] : []);
  }

  if (error) return <p className="visual-say">{error}</p>;
  if (style === "period" && kind === "date") {
    return (
      <div className="slicer">
        <label htmlFor={id} className="slicer-name">{name}</label>
        <select id={id} className="input" value={current?.op === "period" ? current.text : current ? "between" : ""}
          onChange={(event) => onPick(event.target.value === "between" ? [{ field, op: "between", low: data?.edges?.[0] ?? null, high: data?.edges?.[1] ?? null }] : event.target.value ? [{ field, op: "period", text: event.target.value }] : [])}>
          <option value="">All dates</option>
          {Object.entries(model.periods).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
          <option value="between">Other dates</option>
        </select>
        {current?.op === "between" && <Range kind={kind} current={current} onChange={onPick} field={field} edges={null} />}
      </div>
    );
  }
  if (style === "range") {
    return (
      <div className="slicer">
        <span className="slicer-name">{name}</span>
        <Range kind={kind} current={current} onChange={onPick} field={field} edges={data?.edges ?? null} />
      </div>
    );
  }
  const values = data?.values ?? [];
  if (style === "buttons") {
    return (
      <div className="slicer slicer-row" role="group" aria-label={name}>
        <span className="slicer-name">{name}</span>
        <div className="slicer-buttons">
          {values.map((value) => (
            <button key={keyOf(value)} type="button" aria-pressed={has.has(keyOf(value))} onClick={() => toggle(value)}>{label(value, kind)}</button>
          ))}
        </div>
      </div>
    );
  }
  if (style === "menu") {
    return (
      <div className="slicer">
        <label htmlFor={id} className="slicer-name">{name}</label>
        <select id={id} className="input" value={chosen.length === 1 ? keyOf(chosen[0]!) : chosen.length ? "several" : ""}
          onChange={(event) => {
            const value = values.find((one) => keyOf(one) === event.target.value);
            onPick(value === undefined ? [] : [{ field, op: "in", values: [value] }]);
          }}>
          <option value="">All</option>
          {chosen.length > 1 && <option value="several">{chosen.length} picked</option>}
          {values.map((value) => <option key={keyOf(value)} value={keyOf(value)}>{label(value, kind)}</option>)}
        </select>
      </div>
    );
  }
  return (
    <div className="slicer slicer-list" role="group" aria-label={name}>
      <div className="slicer-top">
        <span className="slicer-name">{name}</span>
        {chosen.length > 0 && <button type="button" className="text-button" onClick={() => onPick([])}>Clear</button>}
      </div>
      {(values.length > 12 || search) && (
        <div className="search">
          <Search size={15} aria-hidden />
          <input type="search" aria-label={`Search ${name}`} placeholder="Search" value={search} onChange={(event) => setSearch(event.target.value)} />
        </div>
      )}
      <ul>
        {values.map((value) => (
          <li key={keyOf(value)}>
            <label>
              <input type={single ? "radio" : "checkbox"} name={id} checked={has.has(keyOf(value))} onChange={() => toggle(value)} />
              <span>{label(value, kind)}</span>
            </label>
          </li>
        ))}
        {!!data?.more && <li className="hint">{data.more.toLocaleString()} more. Search to find them.</li>}
      </ul>
    </div>
  );
}

export function Range({ kind, current, field, edges, onChange }: { kind: Kind; current?: Filter; field: string; edges: [Wire, Wire] | null; onChange: (filters: Filter[]) => void }) {
  const low = current?.op === "between" ? (current.low ?? null) : null;
  const high = current?.op === "between" ? (current.high ?? null) : null;
  function set(next: { low?: Wire; high?: Wire }) {
    const after: Filter = { field, op: "between", low, high, ...next };
    onChange((after.low ?? "") === "" && (after.high ?? "") === "" ? [] : [after]);
  }
  const type = kind === "date" ? "date" : "number";
  return (
    <div className="range">
      <label>
        <span>From</span>
        <input className="input" type={type} step="any" value={low === null ? "" : String(low)} placeholder={kind === "date" || !edges ? undefined : String(edges[0])} onChange={(event) => set({ low: event.target.value || null })} />
      </label>
      <label>
        <span>To</span>
        <input className="input" type={type} step="any" value={high === null ? "" : String(high)} placeholder={kind === "date" || !edges ? undefined : String(edges[1])} onChange={(event) => set({ high: event.target.value || null })} />
      </label>
    </div>
  );
}
