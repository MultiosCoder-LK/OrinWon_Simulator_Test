import { AlertTriangle, Calendar, ChevronRight, Hash, Lock, Percent, Plus, Search, Sigma, SquareFunction, ToggleLeft, Type, DollarSign, Columns3 } from "lucide-react";
import { useMemo, useState } from "react";
import { isNumber } from "./format";
import { useReporting } from "./model";
import type { Custom, Field, Kind } from "./types";

/** What is dragged when a field is. */
export const DRAGGED = "application/x-orinwon-field";

export function KindIcon({ kind, is }: { kind: Kind; is?: Field["is"] }) {
  const size = 14;
  if (is === "measure") return <Sigma size={size} aria-label="Measure" />;
  if (is === "column") return <Columns3 size={size} aria-label="Calculated column" />;
  if (kind === "money" || kind === "dollars") return <DollarSign size={size} aria-label="Money" />;
  if (kind === "percent") return <Percent size={size} aria-label="Percent" />;
  if (isNumber(kind)) return <Hash size={size} aria-label="Number" />;
  if (kind === "date") return <Calendar size={size} aria-label="Date" />;
  if (kind === "yes") return <ToggleLeft size={size} aria-label="Yes or no" />;
  return <Type size={size} aria-label="Text" />;
}

/** Every table and field of the database that this person can see. Click a field to add it, or drag it. */
export function DataPane({ used, onAdd }: { used: Set<string>; onAdd: (field: Field) => void }) {
  const { model, fields, edit } = useReporting();
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const wanted = search.trim().toLowerCase();

  const tables = useMemo(() => {
    const all = [...fields.values()];
    return model.tables.map((table) => ({
      table,
      fields: all
        .filter((field) => field.table === table.name)
        .filter((field) => !wanted || `${table.name} ${field.name}`.toLowerCase().includes(wanted))
        .sort((a, b) => Number(a.is === "field") - Number(b.is === "field") || (a.is === "field" ? 0 : a.name.localeCompare(b.name))),
    })).filter((one) => one.fields.length);
  }, [model, fields, wanted]);
  const sections = [...new Set(tables.map((one) => one.table.section))];
  const functions = model.custom.filter((one) => one.kind === "function" && (!wanted || one.name.toLowerCase().includes(wanted)));

  function turn(name: string) {
    setOpen((before) => {
      const after = new Set(before);
      if (!after.delete(name)) after.add(name);
      return after;
    });
  }

  return (
    <section className="pane data-pane" aria-label="Data">
      <h2>Data</h2>
      {model.can.write && (
        <div className="pane-actions">
          <button type="button" className="chip-button" onClick={() => edit({ kind: "measure" })}><Plus size={14} aria-hidden />Measure</button>
          <button type="button" className="chip-button" onClick={() => edit({ kind: "column" })}><Plus size={14} aria-hidden />Column</button>
          <button type="button" className="chip-button" onClick={() => edit({ kind: "function" })}><Plus size={14} aria-hidden />Function</button>
        </div>
      )}
      <div className="search">
        <Search size={16} aria-hidden />
        <input type="search" aria-label="Search fields" placeholder="Search fields" value={search} onChange={(event) => setSearch(event.target.value)} />
      </div>
      <div className="pane-scroll">
        {sections.map((section) => (
          <div key={section} className="data-section">
            <h3>{section}</h3>
            {tables.filter((one) => one.table.section === section).map(({ table, fields: shown }) => {
              const isOpen = !!wanted || open.has(table.name);
              return (
                <div key={table.name} className="data-table">
                  <button type="button" className="data-name" aria-expanded={isOpen} title={table.about} onClick={() => turn(table.name)}>
                    <ChevronRight size={15} aria-hidden />
                    {table.name}
                    {shown.some((field) => used.has(field.id)) && <i aria-label="In use" />}
                  </button>
                  {isOpen && (
                    <ul>
                      {shown.map((field) => <FieldRow key={field.id} field={field} used={used.has(field.id)} onAdd={onAdd} />)}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
        ))}
        {functions.length > 0 && model.can.formulas && (
          <div className="data-section">
            <h3>Functions</h3>
            <ul>
              {functions.map((one) => (
                <li key={one.id}>
                  <button type="button" className="data-field" title={one.about} onClick={() => edit(one)}>
                    <SquareFunction size={14} aria-hidden />
                    <span>{one.name}({one.inputs.map((input) => input.name).join(", ")})</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {!tables.length && !functions.length && <p className="hint">{wanted ? "No field has this in its name." : "You don't have access to any data yet. An admin can give it to you."}</p>}
      </div>
    </section>
  );
}

function FieldRow({ field, used, onAdd }: { field: Field; used: boolean; onAdd: (field: Field) => void }) {
  const { model, edit } = useReporting();
  const custom: Custom | undefined = field.is === "field" ? undefined : model.custom.find((one) => one.id === field.id);
  return (
    <li className={used ? "used" : undefined}>
      <button type="button" className="data-field" title={field.error || [field.about, field.admins && "New in the database. Only admins see it until you choose user groups under New fields."].filter(Boolean).join(" ") || undefined} draggable={!field.error} disabled={!!field.error}
        onDragStart={(event) => {
          event.dataTransfer.setData(DRAGGED, JSON.stringify({ field: field.id }));
          event.dataTransfer.effectAllowed = "copyMove";
        }}
        onClick={() => onAdd(field)}>
        {field.error ? <AlertTriangle size={14} aria-label="Doesn't work" /> : <KindIcon kind={field.kind} is={field.is} />}
        <span>{field.name}</span>
        {field.admins && <Lock size={12} aria-label="New, and only admins see it" />}
      </button>
      {custom && model.can.formulas && (
        <button type="button" className="data-edit" title={`Formula of ${field.name}`} onClick={() => edit(custom)}>
          <SquareFunction size={14} aria-hidden />
          <span className="visually-hidden">Formula of {field.name}</span>
        </button>
      )}
    </li>
  );
}
