import { ArrowDown, ArrowUp, ChevronRight } from "lucide-react";
import { useState } from "react";
import { exact, isNumber, keyOf, label } from "./format";
import { useReporting } from "./model";
import type { Pick } from "./Charts";
import type { Answer, Kind, Sort, Visual, Wire } from "./types";

interface Props {
  visual: Visual;
  answer: Answer;
  pick: Pick | null;
  onPick: (pick: Pick) => void;
  onSort: (sort: Sort) => void;
}

function Head({ name, number, by, index, sort, onSort }: { name: string; number: boolean; by: Sort["by"]; index: number; sort: Sort | null; onSort: (sort: Sort) => void }) {
  const here = sort?.by === by && sort.index === index;
  return (
    <th className={number ? "number" : undefined} aria-sort={here ? (sort.down ? "descending" : "ascending") : undefined}>
      <button type="button" onClick={() => onSort({ by, index, down: here ? !sort.down : by === "value" })}>
        {name}
        {here && (sort.down ? <ArrowDown size={14} aria-hidden /> : <ArrowUp size={14} aria-hidden />)}
      </button>
    </th>
  );
}

function group(value: Wire, kind: Kind) {
  return value === null || value === "" ? <span className="blank">–</span> : label(value, kind);
}

function More({ answer }: { answer: Answer }) {
  return answer.more > 0 ? <p className="hint table-more">{answer.more.toLocaleString()} more rows. Add a filter, or export to see all of them.</p> : null;
}

export function TableVisual({ visual, answer, pick, onPick, onSort }: Props) {
  const { fields } = useReporting();
  if (!answer.keys.length) return <p className="visual-say">Nothing to show for these filters.</p>;
  const bars = visual.options.bars === true;
  // Two fields of the same name, such as the name of a person and of a credential, say which table they are from.
  const nameOf = (one: Answer["groups"][number]) => (answer.groups.some((other) => other !== one && other.name === one.name) ? `${fields.get(one.field)?.table ?? ""}: ${one.name}` : one.name);
  const largest = answer.values.map((_, place) => Math.max(...answer.cells.map((row) => Math.abs(Number(row[0]?.[place]) || 0)), 1e-9));
  return (
    <div className="grid-scroll">
      <table className="grid-table">
        <thead>
          <tr>
            {answer.groups.map((one, place) => (
              <Head key={one.field} name={nameOf(one)} number={false} by="group" index={place} sort={visual.sort} onSort={onSort} />
            ))}
            {answer.values.map((value, place) => (
              <Head key={place} name={value.name} number={isNumber(value.kind)} by="value" index={place} sort={visual.sort} onSort={onSort} />
            ))}
          </tr>
        </thead>
        <tbody>
          {answer.keys.map((key, row) => {
            const first = key[0] ?? null;
            const chosen = pick?.place !== undefined && pick.place === first;
            return (
              <tr key={row} className={pick?.place !== undefined && !chosen ? "faint" : chosen ? "chosen" : undefined} onClick={() => key.length && onPick({ place: first })}>
                {key.map((value, place) => (
                  <td key={place}>{group(value, answer.groups[place]!.kind)}</td>
                ))}
                {answer.values.map((value, place) => {
                  const cell = answer.cells[row]![0]![place] ?? null;
                  return (
                    <td key={`v${place}`} className={isNumber(value.kind) ? "number" : undefined}
                      style={bars && typeof cell === "number" ? { backgroundImage: `linear-gradient(var(--bar), var(--bar))`, backgroundSize: `${(Math.abs(cell) / largest[place]!) * 100}% 70%`, backgroundRepeat: "no-repeat", backgroundPosition: "right center" } : undefined}>
                      {exact(cell, value.kind)}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
        {answer.total && answer.values.length > 0 && visual.options.totals !== false && answer.groups.length > 0 && (
          <tfoot>
            <tr>
              {answer.groups.map((one, place) => <td key={one.field}>{place === 0 ? "Total" : ""}</td>)}
              {answer.values.map((value, place) => <td key={place} className={isNumber(value.kind) ? "number" : undefined}>{exact(answer.total![place] ?? null, value.kind)}</td>)}
            </tr>
          </tfoot>
        )}
      </table>
      <More answer={answer} />
    </div>
  );
}

interface Row {
  key: Wire[];
  depth: number;
  cells: Wire[][];
  total: Wire[] | null;
  opens: boolean;
}

/** Rows inside rows, with a total for each, and columns from the values of a field. */
export function MatrixVisual({ visual, answer, pick, onPick, onSort }: Props) {
  // Rows that were opened, or closed when they all start open.
  const [turned, setTurned] = useState<Set<string>>(new Set());
  if (!answer.keys.length) return <p className="visual-say">Nothing to show for these filters.</p>;
  const startsClosed = visual.options.closed === true;
  const name = (key: Wire[]) => key.map(keyOf).join("\u0001");
  const isOpen = (key: Wire[]) => turned.has(name(key)) === startsClosed;
  const above = new Map((answer.subtotals ?? []).map((one) => [name(one.key), one]));
  const depth = answer.groups.length;
  const rows: Row[] = [];
  const seen = new Set<string>();
  answer.keys.forEach((key, place) => {
    for (let level = 1; level < depth; level++) {
      const upper = key.slice(0, level);
      if (Array.from({ length: level - 1 }, (_, one) => key.slice(0, one + 1)).some((one) => !isOpen(one))) return;
      if (seen.has(name(upper))) continue;
      seen.add(name(upper));
      const found = above.get(name(upper));
      rows.push({ key: upper, depth: level - 1, cells: found?.cells ?? [], total: found?.total ?? null, opens: true });
    }
    if (Array.from({ length: Math.max(depth - 1, 0) }, (_, one) => key.slice(0, one + 1)).some((one) => !isOpen(one))) return;
    rows.push({ key, depth: Math.max(depth - 1, 0), cells: answer.cells[place] ?? [], total: answer.row_totals?.[place] ?? null, opens: false });
  });
  const heads: { text: string; head: Wire; other: boolean }[] = answer.series
    ? answer.heads.map((head) => ({ text: label(head, answer.series!.kind), head, other: false }))
    : [{ text: "", head: null, other: false }];
  const several = answer.values.length > 1;
  const totals = visual.options.totals !== false;
  const side = !!answer.series && !!answer.row_totals && totals;
  const cells = (row: Wire[][], bold = "") =>
    heads.flatMap((_, place) => answer.values.map((value, at) => (
      <td key={`${place}-${at}`} className={isNumber(value.kind) ? `number ${bold}` : bold || undefined}>{exact(row[place]?.[at] ?? null, value.kind)}</td>
    )));
  function turn(key: Wire[]) {
    setTurned((before) => {
      const after = new Set(before);
      if (!after.delete(name(key))) after.add(name(key));
      return after;
    });
  }
  return (
    <div className="grid-scroll">
      <table className="grid-table matrix">
        <thead>
          <tr>
            <Head name={answer.groups.map((one) => one.name).join(" / ") || "Total"} number={false} by="group" index={0} sort={visual.sort} onSort={onSort} />
            {answer.series
              ? heads.map((head, place) => <th key={place} className="number" colSpan={answer.values.length}>{head.text}</th>)
              : answer.values.map((value, place) => <Head key={place} name={value.name} number by="value" index={place} sort={visual.sort} onSort={onSort} />)}
            {side && <th className="number total-side" colSpan={answer.values.length}>Total</th>}
          </tr>
          {answer.series && several && (
            <tr>
              <th />
              {[...heads, ...(side ? [null] : [])].flatMap((_, place) => answer.values.map((value, at) => <th key={`${place}-${at}`} className="number">{value.name}</th>))}
            </tr>
          )}
        </thead>
        <tbody>
          {rows.map((row) => {
            const first = row.key[0] ?? null;
            const faint = pick?.place !== undefined && pick.place !== first;
            return (
              <tr key={`${row.depth}${name(row.key)}`} className={`${row.opens ? "upper" : ""} ${faint ? "faint" : ""}`}>
                <td style={{ paddingLeft: 10 + row.depth * 18 }}>
                  {row.opens ? (
                    <button type="button" className="opener" aria-expanded={isOpen(row.key)} onClick={() => turn(row.key)}>
                      <ChevronRight size={14} aria-hidden />
                      {group(row.key.at(-1) ?? null, answer.groups[row.depth]!.kind)}
                    </button>
                  ) : row.key.length ? (
                    <span className={depth > 1 ? "leaf" : "leaf pickable"} onClick={() => depth === 1 && onPick({ place: first })}>{group(row.key.at(-1) ?? null, answer.groups[row.depth]!.kind)}</span>
                  ) : "Total"}
                </td>
                {cells(row.cells)}
                {side && answer.values.map((value, at) => <td key={`t${at}`} className="number total-side">{exact(row.total?.[at] ?? null, value.kind)}</td>)}
              </tr>
            );
          })}
        </tbody>
        {totals && answer.total && depth > 0 && (
          <tfoot>
            <tr>
              <td>Total</td>
              {cells(answer.series ? (answer.head_totals ?? []) : [answer.total])}
              {side && answer.values.map((value, at) => <td key={`t${at}`} className="number total-side">{exact(answer.total![at] ?? null, value.kind)}</td>)}
            </tr>
          </tfoot>
        )}
      </table>
      <More answer={answer} />
    </div>
  );
}

/** Any answer as a plain table, which is how a chart shows its numbers. */
export function PlainTable({ answer }: { answer: Answer }) {
  const names = answer.series
    ? answer.heads.flatMap((head) => answer.values.map((value) => ({ text: `${label(head, answer.series!.kind)}${answer.values.length > 1 ? `, ${value.name}` : ""}`, kind: value.kind })))
    : answer.values.map((value) => ({ text: value.name, kind: value.kind }));
  return (
    <div className="grid-scroll">
      <table className="grid-table">
        <thead>
          <tr>
            {answer.groups.map((one) => <th key={one.field}>{one.name}</th>)}
            {names.map((one, place) => <th key={place} className="number">{one.text}</th>)}
          </tr>
        </thead>
        <tbody>
          {answer.keys.map((key, row) => (
            <tr key={row}>
              {key.map((value, place) => <td key={place}>{group(value, answer.groups[place]!.kind)}</td>)}
              {answer.cells[row]!.flat().map((value, place) => <td key={`v${place}`} className="number">{exact(value, names[place]?.kind ?? "number")}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
