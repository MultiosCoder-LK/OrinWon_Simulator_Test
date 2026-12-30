import { createContext, use, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { explain, post } from "../api";
import { isNumber } from "./format";
import type { Aggregate, Answer, Custom, Field, Filter, Kind, Model, Query, Value, Visual, VisualKind } from "./types";

export interface Reporting {
  path: string;
  model: Model;
  fields: Map<string, Field>;
  /** Goes up when data or formulas may have changed, so that every visual asks again. */
  revision: number;
  /** Loads the fields again, and every number with them. */
  reload: () => void;
  /** Opens the editor for a measure, calculated column or function. */
  edit: (custom: Custom | { kind: Custom["kind"]; table?: string }) => void;
}

export const ReportingContext = createContext<Reporting | null>(null);

export function useReporting(): Reporting {
  return use(ReportingContext)!;
}

export function fieldsOf(model: Model): Map<string, Field> {
  const found = new Map<string, Field>();
  for (const table of model.tables) {
    for (const field of table.fields) found.set(field.id, { ...field, table: table.name, is: "field", error: "" });
  }
  for (const one of model.custom) {
    if (one.kind === "function") continue;
    found.set(one.id, { id: one.id, name: one.name, kind: one.shown || "any", about: one.about, table: one.table, is: one.kind, error: one.error });
  }
  return found;
}

/** Whether a field is something to add up, or something to group by. A year is a number too, and nobody adds years. */
export function isValue(field: Field, model: Model): boolean {
  if (field.is === "measure") return true;
  if (!isNumber(field.kind)) return false;
  const lookup = model.tables.find((table) => table.name === field.table)?.lookup;
  return !lookup || field.kind === "money";
}

export function aggregatesFor(kind: Kind): Aggregate[] {
  if (isNumber(kind)) return ["sum", "average", "min", "max", "count", "distinct", "median"];
  return kind === "yes" ? ["count", "distinct"] : ["count", "distinct", "min", "max"];
}

export function valueOf(field: Field): Value {
  return { field: field.id, agg: field.is === "measure" ? "" : isNumber(field.kind) ? "sum" : "count" };
}

export function nameOf(value: Value, fields: Map<string, Field>, aggregates: Record<string, string>): string {
  if (value.name) return value.name;
  const field = fields.get(value.field);
  if (!field) return "Missing field";
  if (field.is === "measure" || !value.agg || value.agg === "sum") return field.name;
  return `${aggregates[value.agg]} of ${field.name}`;
}

export interface Shape {
  name: string;
  groups: string;
  mostGroups: number;
  series: string;
  values: string;
  mostValues: number;
  size: [number, number];
}

/** What each kind of visual takes. An empty name means that it doesn't take any. */
export const SHAPES: Record<VisualKind, Shape> = {
  column: { name: "Columns", groups: "Across", mostGroups: 4, series: "Color by", values: "Height", mostValues: 8, size: [12, 8] },
  "stacked-column": { name: "Stacked columns", groups: "Across", mostGroups: 4, series: "Color by", values: "Height", mostValues: 8, size: [12, 8] },
  bar: { name: "Bars", groups: "Down", mostGroups: 4, series: "Color by", values: "Length", mostValues: 8, size: [12, 8] },
  "stacked-bar": { name: "Stacked bars", groups: "Down", mostGroups: 4, series: "Color by", values: "Length", mostValues: 8, size: [12, 8] },
  line: { name: "Line", groups: "Across", mostGroups: 4, series: "Color by", values: "Height", mostValues: 8, size: [12, 8] },
  area: { name: "Area", groups: "Across", mostGroups: 4, series: "Color by", values: "Height", mostValues: 8, size: [12, 8] },
  scatter: { name: "Scatter", groups: "A dot for each", mostGroups: 3, series: "", values: "Across, up and size", mostValues: 3, size: [12, 9] },
  share: { name: "Parts of a whole", groups: "Parts", mostGroups: 1, series: "", values: "Size", mostValues: 1, size: [10, 7] },
  card: { name: "Card", groups: "", mostGroups: 0, series: "", values: "Number, and one to compare", mostValues: 2, size: [6, 3] },
  table: { name: "Table", groups: "Columns", mostGroups: 12, series: "", values: "Numbers", mostValues: 16, size: [14, 9] },
  matrix: { name: "Matrix", groups: "Rows", mostGroups: 6, series: "Columns", values: "Numbers", mostValues: 8, size: [16, 10] },
  slicer: { name: "Slicer", groups: "Field", mostGroups: 1, series: "", values: "", mostValues: 0, size: [6, 6] },
  text: { name: "Text", groups: "", mostGroups: 0, series: "", values: "", mostValues: 0, size: [12, 2] },
};

export const CHARTS: VisualKind[] = ["column", "stacked-column", "bar", "stacked-bar", "line", "area"];
const COLORS = 8;

/** Bars start with the largest, unless someone picks another order. */
export const isBars = (kind: VisualKind) => kind === "bar" || kind === "stacked-bar";

/** Whether there is enough in a visual to ask for numbers. */
export function isReady(visual: Visual): boolean {
  if (visual.kind === "table" || visual.kind === "matrix") return visual.values.length + visual.groups.length + (visual.series ? 1 : 0) > 0;
  if (visual.kind === "scatter") return visual.values.length > 1 && visual.groups.length > 0;
  return visual.values.length > 0;
}

/** What to ask for. `down` are the values that someone went into, one group after the other. */
export function queryOf(visual: Visual, filters: Filter[], down: Filter[] = []): Query {
  const { kind, options } = visual;
  const chart = CHARTS.includes(kind);
  const values = visual.values.map((value) => ({ ...value, agg: value.agg ?? "", name: value.name ?? "", format: value.format ?? "" }));
  const query: Query = {
    groups: visual.groups, series: visual.series, values, filters: [...filters, ...visual.filters, ...down], sort: visual.sort,
    limit: visual.limit ?? 500, totals: false, subtotals: false, fold: null,
  };
  if (chart) {
    query.groups = visual.groups.slice(down.length, down.length + 1);
    // Several numbers have a color each already.
    if (visual.values.length > 1) query.series = null;
    query.fold = COLORS;
    query.limit = visual.limit ?? 200;
    if (isBars(kind) && !visual.sort) query.sort = { by: "value", index: 0, down: true };
  } else if (kind === "card") {
    query.groups = [];
    query.series = null;
  } else if (kind === "scatter") {
    query.series = null;
    query.limit = visual.limit ?? 1000;
  } else if (kind === "share") {
    query.groups = [];
    query.series = visual.groups[0] ?? null;
    query.fold = COLORS;
    query.totals = true;
  } else if (kind === "table" || kind === "matrix") {
    if (kind === "table") query.series = null;
    query.totals = options.totals !== false;
    query.subtotals = kind === "matrix" && visual.groups.length > 1;
  }
  return query;
}

export interface Asked<T> {
  data?: T;
  error: string;
  busy: boolean;
}

/** Asks for something with a body, again whenever the body changes. The last answer stays up until the next one is there. */
export function useAsk<T>(address: string, body: unknown, pause = 0): Asked<T> {
  const { path, revision } = useReporting();
  const text = body === null ? "" : JSON.stringify(body);
  const [asked, setAsked] = useState<Asked<T>>({ error: "", busy: true });
  useEffect(() => {
    if (!text) {
      setAsked({ error: "", busy: false });
      return;
    }
    const controller = new AbortController();
    setAsked((before) => (before.busy ? before : { ...before, busy: true }));
    const ask = () => {
      post<T>(`${path}/${address}`, JSON.parse(text), controller.signal).then(
        (data) => !controller.signal.aborted && setAsked({ data, error: "", busy: false }),
        (problem: unknown) => !controller.signal.aborted && setAsked({ error: explain(problem), busy: false }),
      );
    };
    const timer = pause ? setTimeout(ask, pause) : undefined;
    if (!pause) ask();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [path, address, text, revision, pause]);
  return asked;
}

export function useAnswer(query: Query | null): Asked<Answer> {
  return useAsk<Answer>("query", query);
}

/** How large an element is, as it changes. */
export function useSize<T extends HTMLElement>() {
  const frame = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    const measure = () => setSize({ width: element.clientWidth, height: element.clientHeight });
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(element);
    return () => watch.disconnect();
  }, []);
  return useMemo(() => ({ frame, ...size }), [size]);
}

/** What a filter does, in words. */
export function describe(filter: Filter, model: Model, fields: Map<string, Field>, show: (value: unknown, kind: Kind) => string): string {
  if (filter.hidden) return "Set by its maker";
  const kind = fields.get(filter.field)?.kind ?? "text";
  const list = (filter.values ?? []).map((value) => show(value, kind));
  const some = list.length > 3 ? `${list.slice(0, 2).join(", ")} and ${list.length - 2} more` : list.join(", ");
  switch (filter.op) {
    case "in":
      return list.length ? some : "Nothing picked";
    case "not in":
      return list.length ? `Not ${some}` : "Everything";
    case "between": {
      const low = filter.low === null || filter.low === undefined || filter.low === "" ? "" : show(filter.low, kind);
      const high = filter.high === null || filter.high === undefined || filter.high === "" ? "" : show(filter.high, kind);
      return low && high ? `${low} to ${high}` : low ? `From ${low}` : high ? `Up to ${high}` : "Everything";
    }
    case "contains":
      return filter.text ? `Has “${filter.text}”` : "Everything";
    case "starts":
      return filter.text ? `Starts with “${filter.text}”` : "Everything";
    case "blank":
      return "Is blank";
    case "not blank":
      return "Isn't blank";
    case "period":
      return model.periods[filter.text ?? ""] ?? "Pick a period";
    case "top":
      return `${filter.smallest ? "Smallest" : "Largest"} ${filter.count ?? 10} by ${filter.by ? nameOf(filter.by, fields, model.aggregates) : "…"}`;
    case "compare":
      return `${{ ">": "Above", ">=": "At least", "<": "Below", "<=": "At most", "=": "Exactly", "<>": "Not" }[filter.sign ?? ">"]} ${show(filter.low ?? 0, kind)}`;
  }
}

/** Whether a filter takes anything out yet. A new one is empty until something is chosen. */
export function counts(filter: Filter): boolean {
  // Without its values it still has to count, or the numbers would silently be others than its maker chose.
  if (filter.hidden) return true;
  switch (filter.op) {
    case "in":
    case "not in":
      return !!filter.values?.length;
    case "between":
      return (filter.low ?? "") !== "" || (filter.high ?? "") !== "";
    case "contains":
    case "starts":
    case "period":
      return !!filter.text;
    case "top":
      return !!filter.by;
    case "compare":
      return (filter.low ?? "") !== "";
    default:
      return true;
  }
}
