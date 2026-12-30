import { ArrowDown, ArrowUp, Download, Info, MoreHorizontal } from "lucide-react";
import { useState, type ReactNode } from "react";
import { ApiError, NO_ANSWER, explain } from "../api";
import { ask } from "../demo/server";
import { Menu } from "../ledger/Parts";
import { Chart, Scatter, Share, type Pick } from "./Charts";
import { exact, headline, isNumber, label } from "./format";
import { CHARTS, counts, isReady, queryOf, SHAPES, useAnswer, useReporting } from "./model";
import { Slicer } from "./Slicer";
import { MatrixVisual, PlainTable, TableVisual } from "./Tables";
import type { Answer, Filter, Query, Sort, Visual, Wire } from "./types";

interface Props {
  visual: Visual;
  /** Everything around the visual: filters of the report and the page, slicers, and what was clicked elsewhere. */
  filters: Filter[];
  pick: Pick | null;
  onPick: (pick: Pick | null, filters: Filter[]) => void;
  picked: Filter[];
  /** The tables that the page is about. */
  beside: string[];
  onSlice: (picked: Filter[]) => void;
  /** Keeps another order. */
  onSort: (sort: Sort) => void;
  /** More for the menu, while the report is being built. */
  more?: ReactNode;
}

export async function download(path: string, query: Query, title: string, format: "xlsx" | "csv"): Promise<void> {
  const response = await ask(`${path}/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query: { ...query, limit: 20000, fold: null }, title, format }),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: unknown };
    throw new ApiError(response.status, typeof body.detail === "string" ? body.detail : NO_ANSWER);
  }
  const address = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = address;
  link.download = `${title.replace(/[^\w .,-]+/g, " ").trim() || "Report"}.${format}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(address), 10_000);
}

export function VisualView({ visual, filters, pick, onPick, picked, beside, onSlice, onSort, more }: Props) {
  const { path, fields } = useReporting();
  const [asTable, setAsTable] = useState(false);
  const [down, setDown] = useState<Filter[]>([]);
  const [problem, setProblem] = useState("");
  const { kind } = visual;
  const asks = kind !== "slicer" && kind !== "text" && isReady(visual);
  const path_ = down.filter((one, place) => one.field === visual.groups[place]);
  const query = asks ? queryOf(visual, filters.filter(counts), path_) : null;
  if (query) query.filters = query.filters.filter(counts);
  const { data, error, busy } = useAnswer(query);
  const isChart = CHARTS.includes(kind);
  const canGoDown = isChart && path_.length < visual.groups.length - 1;
  const title = visual.title || (data && kind !== "card" ? titleOf(data) : "");

  function choose(next: Pick) {
    if (pick && pick.place === next.place && pick.head === next.head) return onPick(null, []);
    const found: Filter[] = [];
    const group = data?.groups[0];
    const series = data?.series;
    if (next.place !== undefined && group) found.push({ field: group.field, op: "in", values: [next.place] });
    if (next.head !== undefined && series) found.push({ field: series.field, op: "in", values: [next.head] });
    if (found.length) onPick(next, [...path_, ...found]);
  }

  function goDown(place: Wire) {
    if (!canGoDown) return;
    onPick(null, []);
    setDown([...path_, { field: visual.groups[path_.length]!, op: "in", values: [place] }]);
  }

  async function save(format: "xlsx" | "csv") {
    if (!query) return;
    setProblem("");
    try {
      await download(path, query, title || SHAPES[kind].name, format);
    } catch (failure) {
      setProblem(explain(failure));
    }
  }

  let body: ReactNode;
  if (kind === "text") {
    body = visual.text ? (
      <div className={visual.options.large ? "text-visual text-large" : "text-visual"}>{visual.text.split("\n").map((line, place) => <p key={place}>{line || "\u00a0"}</p>)}</div>
    ) : <p className="visual-say">Write the text in the panel on the right.</p>;
  } else if (kind === "slicer") {
    body = visual.groups.length ? <Slicer visual={visual} filters={filters} picked={picked} beside={beside} onPick={onSlice} /> : <p className="visual-say">Add the field to choose from.</p>;
  } else if (!asks) {
    body = <p className="visual-say">{kind === "scatter" ? "Add two numbers, and a field for the dots." : kind === "table" || kind === "matrix" ? "Add fields." : kind === "card" ? "Add a number." : "Add a number, and a field to split it by."}</p>;
  } else if (error) {
    body = <p className="visual-say visual-error" role="alert">{error}</p>;
  } else if (!data) {
    body = <p className="visual-say" aria-busy="true">Loading…</p>;
  } else if (asTable) {
    body = <PlainTable answer={data} />;
  } else if (kind === "card") {
    body = <Card visual={visual} answer={data} />;
  } else {
    const props = { visual, answer: data, pick, onPick: choose };
    body =
      kind === "table" ? <TableVisual {...props} onSort={onSort} />
      : kind === "matrix" ? <MatrixVisual {...props} onSort={onSort} />
      : kind === "scatter" ? <Scatter {...props} />
      : kind === "share" ? <Share {...props} />
      : <Chart {...props} onDown={canGoDown ? goDown : undefined} />;
  }

  const bare = kind === "text" || kind === "slicer" || kind === "card";
  return (
    <>
      {(!bare || more) && (
        <header className={bare ? "visual-head visual-head-bare" : "visual-head"}>
          {!bare && (
            <h3>
              {path_.map((one, place) => (
                <button key={place} type="button" className="crumb-button" title="Back up to here" onClick={() => setDown(path_.slice(0, place))}>
                  {label(one.values![0]!, fields.get(one.field)?.kind ?? "text")} <span aria-hidden>›</span>{" "}
                </button>
              ))}
              {title}
            </h3>
          )}
          {!!data?.notes.length && !bare && (
            <span className="note" tabIndex={0} title={data.notes.join("\n")} aria-label={data.notes.join(" ")}><Info size={15} aria-hidden /></span>
          )}
          {path_.length > 0 && <button type="button" className="visual-tool" title="Go back up" onClick={() => setDown(path_.slice(0, -1))}><ArrowUp size={16} aria-hidden /><span className="visually-hidden">Go back up</span></button>}
          {canGoDown && pick?.place !== undefined && <button type="button" className="visual-tool" title="Look inside what is picked" onClick={() => goDown(pick.place!)}><ArrowDown size={16} aria-hidden /><span className="visually-hidden">Look inside what is picked</span></button>}
          {(asks || more) && (
            <Menu className="visual-tool" label={<><MoreHorizontal size={17} aria-hidden /><span className="visually-hidden">More about {title || SHAPES[kind].name}</span></>}>
              {asks && kind !== "table" && kind !== "matrix" && <button type="button" onClick={() => setAsTable(!asTable)}>{asTable ? "Show as a chart" : "Show as a table"}</button>}
              {asks && <button type="button" onClick={() => void save("xlsx")}><Download size={15} aria-hidden />Excel</button>}
              {asks && <button type="button" onClick={() => void save("csv")}><Download size={15} aria-hidden />CSV</button>}
              {more}
            </Menu>
          )}
        </header>
      )}
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className={busy && data ? "visual-body visual-old" : "visual-body"}>{body}</div>
    </>
  );
}

function titleOf(answer: Answer): string {
  const values = answer.values.map((value) => value.name).join(answer.values.length === 2 ? " and " : ", ");
  const groups = [...answer.groups, ...(answer.series ? [answer.series] : [])].map((one) => one.name.toLowerCase());
  return values && groups.length ? `${values} by ${groups.join(" and ")}` : values || answer.groups.map((one) => one.name).join(", ");
}

function Card({ visual, answer }: { visual: Visual; answer: Answer }) {
  const [main, other] = answer.values;
  const cells = answer.cells[0]?.[0] ?? [];
  const value = cells[0] ?? null;
  const before = cells[1] ?? null;
  const share = typeof value === "number" && typeof before === "number" && before !== 0 && main!.kind === other!.kind ? (value - before) / Math.abs(before) : null;
  return (
    <dl className="card-visual">
      <dt>{visual.title || main!.name}</dt>
      <dd className={isNumber(main!.kind) || value === null ? undefined : "card-text"}>{headline(value, main!.kind)}</dd>
      {other && (
        <dd className="card-other">
          {share !== null && <b>{share >= 0 ? "+" : ""}{exact(share, "percent")}</b>} {share !== null ? "against" : other.name} {share !== null ? `${other.name}, ${headline(before, other.kind)}` : headline(before, other.kind)}
        </dd>
      )}
    </dl>
  );
}
