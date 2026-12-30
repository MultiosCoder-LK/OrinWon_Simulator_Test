import {
  AreaChart, BarChart3, BarChartHorizontal, BarChartHorizontalBig, ChartColumnStacked, ChevronDown, Filter as FilterIcon, Grid3x3, Hash, LineChart, ListFilter, Plus, RectangleHorizontal, ScatterChart,
  Table2, Type, X, type LucideIcon,
} from "lucide-react";
import { useState, type DragEvent, type ReactNode } from "react";
import { DRAGGED, KindIcon } from "./DataPane";
import { FieldSelect, FilterList } from "./Filters";
import { isNumber } from "./format";
import { aggregatesFor, CHARTS, isBars, isValue, nameOf, SHAPES, useReporting, valueOf } from "./model";
import { styleOf } from "./Slicer";
import type { Aggregate, Definition, Field, Page, Value, Visual, VisualKind } from "./types";

export const ICONS: Record<VisualKind, LucideIcon> = {
  column: BarChart3, "stacked-column": ChartColumnStacked, bar: BarChartHorizontal, "stacked-bar": BarChartHorizontalBig, line: LineChart, area: AreaChart, scatter: ScatterChart,
  share: RectangleHorizontal, card: Hash, table: Table2, matrix: Grid3x3, slicer: ListFilter, text: Type,
};

/** Adds a field where it belongs: numbers to add up, and everything else to group by. */
export function withField(visual: Visual, field: Field, model: ReturnType<typeof useReporting>["model"]): Visual {
  const shape = SHAPES[visual.kind];
  const value = isValue(field, model);
  if ((value && shape.mostValues) || !shape.mostGroups) {
    if (!shape.mostValues) return visual;
    if (visual.values.length < shape.mostValues) return { ...visual, values: [...visual.values, valueOf(field)] };
    return { ...visual, values: [...visual.values.slice(0, -1), valueOf(field)] };
  }
  if (field.is === "measure") return visual;
  if (visual.groups.includes(field.id)) return visual;
  if (CHARTS.includes(visual.kind) && visual.groups.length && !visual.series) return { ...visual, series: field.id };
  if (visual.groups.length < shape.mostGroups) return { ...visual, groups: [...visual.groups, field.id] };
  return { ...visual, groups: [...visual.groups.slice(0, -1), field.id] };
}

/** The same fields in another kind of visual, as far as it takes them. */
export function asKind(visual: Visual, kind: VisualKind): Visual {
  const shape = SHAPES[kind];
  const groups = [...visual.groups];
  let series = visual.series;
  if (!shape.series && series) {
    if (!groups.includes(series)) groups.push(series);
    series = null;
  }
  const left = groups.slice(shape.mostGroups);
  if (shape.series && !series && left.length) series = left[0]!;
  return { ...visual, kind, groups: groups.slice(0, shape.mostGroups), series, values: visual.values.slice(0, shape.mostValues), sort: null };
}

interface Props {
  definition: Definition;
  page: Page;
  visual: Visual | null;
  onVisual: (visual: Visual, step?: string) => void;
  onPage: (page: Page, step?: string) => void;
  onDefinition: (definition: Definition, step?: string) => void;
}

/** What the chosen visual shows and how it looks, and the filters of the visual, the page and the report. */
export function SetupPane({ definition, page, visual, onVisual, onPage, onDefinition }: Props) {
  return (
    <section className="pane setup-pane" aria-label="Setup">
      <h2>{visual ? SHAPES[visual.kind].name : "This page"}</h2>
      <div className="pane-scroll">
        {visual ? <VisualSetup visual={visual} onChange={onVisual} /> : (
          <div className="pane-part">
            <label className="row-label">Name of the page
              <input className="input small" maxLength={80} value={page.name} onChange={(event) => onPage({ ...page, name: event.target.value }, "name")} />
            </label>
            <p className="hint">Pick a visual to change it, or click a field to start a new one.</p>
          </div>
        )}
        <div className="pane-filters">
          <h2><FilterIcon size={16} aria-hidden /> Filters</h2>
          {visual && visual.kind !== "text" && <FilterList key={visual.id} title="On this visual" onVisual filters={visual.filters} onChange={(filters) => onVisual({ ...visual, filters }, "filter")} />}
          <FilterList key={page.id} title="On this page" filters={page.filters} onChange={(filters) => onPage({ ...page, filters }, "filter")} />
          <FilterList title="On all pages" filters={definition.filters} onChange={(filters) => onDefinition({ ...definition, filters }, "filter")} />
        </div>
      </div>
    </section>
  );
}

function VisualSetup({ visual, onChange }: { visual: Visual; onChange: (visual: Visual, step?: string) => void }) {
  const { fields, model } = useReporting();
  const shape = SHAPES[visual.kind];
  return (
    <>
      <div className="kind-picker" role="group" aria-label="Kind of visual">
        {(Object.keys(SHAPES) as VisualKind[]).map((kind) => {
          const Icon = ICONS[kind];
          return (
            <button key={kind} type="button" aria-pressed={kind === visual.kind} title={SHAPES[kind].name} onClick={() => kind !== visual.kind && onChange(asKind(visual, kind))}>
              <Icon size={18} aria-hidden />
              <span className="visually-hidden">{SHAPES[kind].name}</span>
            </button>
          );
        })}
      </div>
      {visual.kind === "text" ? (
        <div className="pane-part">
          <label className="row-label">Text
            <textarea className="input small" rows={6} maxLength={5000} value={visual.text} onChange={(event) => onChange({ ...visual, text: event.target.value }, "text")} />
          </label>
        </div>
      ) : (
        <div className="pane-part wells">
          {shape.groups && (
            <Well name={shape.groups} many={shape.mostGroups} count={visual.groups.length} allow={(field) => field.is !== "measure"}
              onAdd={(field, at) => onChange({ ...visual, groups: place(visual.groups.filter((one) => one !== field.id), field.id, at, shape.mostGroups), series: visual.series === field.id ? null : visual.series })}>
              {visual.groups.map((id, at) => (
                <GroupChip key={id} id={id} well="groups" onRemove={() => onChange({ ...visual, groups: visual.groups.filter((_, other) => other !== at), sort: null })} />
              ))}
            </Well>
          )}
          {shape.series && (
            <Well name={shape.series} many={1} count={visual.series ? 1 : 0} allow={(field) => field.is !== "measure"} onAdd={(field) => onChange({ ...visual, series: field.id, groups: visual.groups.filter((one) => one !== field.id) })}
              hint={visual.values.length > 1 && CHARTS.includes(visual.kind) && visual.series ? "Several numbers have a color each, so this field isn't used." : ""}>
              {visual.series && <GroupChip id={visual.series} well="series" onRemove={() => onChange({ ...visual, series: null })} />}
            </Well>
          )}
          {shape.values && (
            <Well name={shape.values} many={shape.mostValues} count={visual.values.length} allow={() => true}
              onAdd={(field, at, from) => {
                const moved = from !== undefined ? visual.values[from] : undefined;
                onChange({ ...visual, values: place(visual.values.filter((_, other) => other !== from), moved ?? valueOf(field), at, shape.mostValues) });
              }}>
              {visual.values.map((value, at) => (
                <ValueChip key={at} value={value} index={at} last={visual.values.length - 1} onChange={(next) => onChange({ ...visual, values: visual.values.map((one, other) => (other === at ? next : one)) }, "value")}
                  onMove={(by) => { const values = [...visual.values]; const [one] = values.splice(at, 1); values.splice(at + by, 0, one!); onChange({ ...visual, values }); }}
                  onRemove={() => onChange({ ...visual, values: visual.values.filter((_, other) => other !== at), sort: null })} />
              ))}
            </Well>
          )}
        </div>
      )}
      <Look visual={visual} onChange={onChange} names={[...visual.groups.map((id) => fields.get(id)?.name ?? ""), ...visual.values.map((value) => nameOf(value, fields, model.aggregates))]} />
    </>
  );
}

function place<T>(list: T[], item: T, at: number | undefined, most: number): T[] {
  const after = [...list];
  after.splice(at ?? after.length, 0, item);
  return after.length > most ? [...after.slice(0, most - 1), item] : after;
}

function Well({ name, many, count, allow, hint, onAdd, children }: { name: string; many: number; count: number; allow: (field: Field) => boolean; hint?: string; onAdd: (field: Field, at?: number, from?: number) => void; children: ReactNode }) {
  const { fields } = useReporting();
  const [over, setOver] = useState(false);
  function drop(event: DragEvent) {
    setOver(false);
    const text = event.dataTransfer.getData(DRAGGED);
    if (!text) return;
    event.preventDefault();
    event.stopPropagation();
    const { field: id, well, index } = JSON.parse(text) as { field: string; well?: string; index?: number };
    const field = fields.get(id);
    if (!field || !allow(field)) return;
    const chip = (event.target as Element).closest("[data-index]");
    onAdd(field, chip ? Number((chip as HTMLElement).dataset.index) : undefined, well === "values" ? index : undefined);
  }
  return (
    <div className={over ? "well well-over" : "well"} onDragOver={(event) => { if (event.dataTransfer.types.includes(DRAGGED)) { event.preventDefault(); setOver(true); } }} onDragLeave={() => setOver(false)} onDrop={drop}>
      <h3>{name}</h3>
      {children}
      {hint && <p className="hint">{hint}</p>}
      {count < many && (
        <div className="add-field">
          <Plus size={14} aria-hidden />
          <FieldSelect label={`Add a field: ${name}`} first={count ? "Add another" : "Add a field, or drag one here"} allow={allow} onChoose={(field) => onAdd(field)} />
        </div>
      )}
    </div>
  );
}

function GroupChip({ id, well, onRemove }: { id: string; well: string; onRemove: () => void }) {
  const { fields } = useReporting();
  const field = fields.get(id);
  return (
    <div className={field && !field.error ? "field-chip" : "field-chip field-gone"} draggable onDragStart={(event) => event.dataTransfer.setData(DRAGGED, JSON.stringify({ field: id, well }))}>
      {field && <KindIcon kind={field.kind} is={field.is} />}
      <span title={field ? `${field.table}: ${field.name}` : undefined}>{field?.name ?? "A field you can't see"}</span>
      <button type="button" className="visual-tool" onClick={onRemove}><X size={14} aria-hidden /><span className="visually-hidden">Remove {field?.name ?? "it"}</span></button>
    </div>
  );
}

function ValueChip({ value, index, last, onChange, onMove, onRemove }: { value: Value; index: number; last: number; onChange: (value: Value) => void; onMove: (by: number) => void; onRemove: () => void }) {
  const { fields, model } = useReporting();
  const [open, setOpen] = useState(false);
  const field = fields.get(value.field);
  const name = nameOf(value, fields, model.aggregates);
  const number = field && (isNumber(field.kind) || value.agg === "count" || value.agg === "distinct");
  return (
    <div className="chip-frame" data-index={index}>
      <div className={field && !field.error ? "field-chip" : "field-chip field-gone"} draggable onDragStart={(event) => event.dataTransfer.setData(DRAGGED, JSON.stringify({ field: value.field, well: "values", index }))}>
        {field && <KindIcon kind={field.kind} is={field.is} />}
        <button type="button" className="chip-name" aria-expanded={open} title={field ? `${field.table}: ${field.name}` : undefined} onClick={() => setOpen(!open)}>{field ? name : "A field you can't see"}<ChevronDown size={13} aria-hidden /></button>
        <button type="button" className="visual-tool" onClick={onRemove}><X size={14} aria-hidden /><span className="visually-hidden">Remove {name}</span></button>
      </div>
      {open && field && (
        <div className="chip-body">
          {field.is !== "measure" && (
            <label className="row-label">Show its
              <select className="input small" value={value.agg || "sum"} onChange={(event) => onChange({ ...value, agg: event.target.value as Aggregate })}>
                {aggregatesFor(field.kind).map((one) => <option key={one} value={one}>{one === "distinct" ? "Count of different ones" : model.aggregates[one]}</option>)}
              </select>
            </label>
          )}
          <label className="row-label">Name
            <input className="input small" maxLength={80} placeholder={nameOf({ ...value, name: "" }, fields, model.aggregates)} value={value.name ?? ""} onChange={(event) => onChange({ ...value, name: event.target.value })} />
          </label>
          {number && !value.share && (
            <label className="row-label">Show as
              <select className="input small" value={value.format ?? ""} onChange={(event) => onChange({ ...value, format: event.target.value })}>
                {Object.entries(model.formats).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
              </select>
            </label>
          )}
          {number && (
            <label className="check-label"><input type="checkbox" checked={!!value.share} onChange={(event) => onChange({ ...value, share: event.target.checked })} /> As a share of the total</label>
          )}
          {last > 0 && (
            <div className="chip-moves">
              <button type="button" className="chip-button" disabled={index === 0} onClick={() => onMove(-1)}>Move up</button>
              <button type="button" className="chip-button" disabled={index === last} onClick={() => onMove(1)}>Move down</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const STYLES = { list: "List", buttons: "Buttons", menu: "Drop-down", range: "From and to", period: "Period" };

function Look({ visual, onChange, names }: { visual: Visual; onChange: (visual: Visual, step?: string) => void; names: string[] }) {
  const { fields } = useReporting();
  const { kind, options } = visual;
  const chart = CHARTS.includes(kind);
  const set = (more: Visual["options"]) => onChange({ ...visual, options: { ...options, ...more } });
  const check = (name: string, text: string, usual: boolean) => (
    <label className="check-label"><input type="checkbox" checked={(options[name] ?? usual) === true} onChange={(event) => set({ [name]: event.target.checked })} /> {text}</label>
  );
  const sort = visual.sort ? `${visual.sort.by}-${visual.sort.index}-${visual.sort.down ? "down" : "up"}` : "";
  const groups = chart ? visual.groups.slice(0, 1) : visual.groups;
  const field = fields.get(visual.groups[0] ?? "");
  const style = field ? styleOf(visual, field.kind) : "list";
  const styles = (Object.keys(STYLES) as (keyof typeof STYLES)[]).filter((one) => (one === "period" ? field?.kind === "date" : one === "range" ? field && (field.kind === "date" || isNumber(field.kind)) : true));
  return (
    <div className="pane-part">
      <h3>Look</h3>
      {kind !== "text" && (
        <label className="row-label">Title
          <input className="input small" maxLength={200} placeholder="Automatic" value={visual.title} onChange={(event) => onChange({ ...visual, title: event.target.value }, "title")} />
        </label>
      )}
      {(chart || kind === "table" || kind === "matrix") && (groups.length > 0 || visual.values.length > 0) && (
        <label className="row-label">Order
          <select className="input small" value={sort} onChange={(event) => { const [by, index, way] = event.target.value.split("-"); onChange({ ...visual, sort: by ? { by: by as "group" | "value", index: Number(index), down: way === "down" } : null }); }}>
            <option value="">{isBars(kind) ? "Largest first" : "Usual order"}</option>
            {isBars(kind) && groups.map((id, at) => <option key={`f${id}`} value={`group-${at}-up`}>{names[at]}, first to last</option>)}
            {groups.map((id, at) => <option key={id} value={`group-${at}-down`}>{names[at]}, last first</option>)}
            {visual.values.map((_, at) => [
              <option key={`d${at}`} value={`value-${at}-down`}>{names[visual.groups.length + at]}, largest first</option>,
              <option key={`u${at}`} value={`value-${at}-up`}>{names[visual.groups.length + at]}, smallest first</option>,
            ])}
            {!isBars(kind) && visual.sort?.by === "group" && !visual.sort.down && <option value={sort}>{names[visual.sort.index]}, first to last</option>}
          </select>
        </label>
      )}
      {(chart || kind === "table") && (
        <label className="row-label">Show at most
          <input className="input small" type="number" min={1} max={5000} placeholder="All" value={visual.limit ?? ""} onChange={(event) => onChange({ ...visual, limit: event.target.value ? Math.min(5000, Math.max(1, Math.round(Number(event.target.value)) || 1)) : null }, "limit")} />
        </label>
      )}
      {chart && check("labels", "Numbers on the marks", kind === "bar" && visual.values.length === 1 && !visual.series)}
      {chart && (visual.series || visual.values.length > 1) && check("legend", "Legend", true)}
      {(kind === "table" || kind === "matrix") && check("totals", "Totals", true)}
      {kind === "table" && check("bars", "Bars behind the numbers", false)}
      {kind === "matrix" && visual.groups.length > 1 && check("closed", "Start with closed rows", false)}
      {kind === "text" && check("large", "Large, as a heading", false)}
      {kind === "slicer" && field && (
        <>
          <label className="row-label">Style
            <select className="input small" value={style} onChange={(event) => onChange({ ...visual, options: { ...options, style: event.target.value }, picked: [] })}>
              {styles.map((one) => <option key={one} value={one}>{STYLES[one]}</option>)}
            </select>
          </label>
          {(style === "list" || style === "buttons") && check("single", "Only one at a time", false)}
        </>
      )}
    </div>
  );
}
