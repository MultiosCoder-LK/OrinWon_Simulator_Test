import { ChevronDown, ChevronRight, Lock } from "lucide-react";
import {
  memo,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ClipboardEvent,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { explain } from "../api";
import { cell, exact, plain } from "./format";
import type { Entry, GridColumn, GridData, GridRow, Model } from "./types";

interface Props {
  data: GridData;
  model: Model;
  /** Whether cells can go back to a base version's number. */
  scenario: boolean;
  onType: (entries: Entry[]) => Promise<unknown>;
}

interface Spot {
  row: number;
  column: number;
}

/** A selection runs from the cell you started at to the one you ended on. */
interface Selection {
  from: Spot;
  to: Spot;
}

const MOST_CELLS = 5000;
const ARROWS: Record<string, [number, number]> = {
  ArrowUp: [-1, 0],
  ArrowDown: [1, 0],
  ArrowLeft: [0, -1],
  ArrowRight: [0, 1],
};

/** An editable table that works like a spreadsheet: arrows, typing, copy and paste. */
export function Grid({ data, model, scenario, onType }: Props) {
  const [folded, setFolded] = useState<ReadonlySet<number>>(new Set());
  const [selection, setSelection] = useState<Selection>({ from: { row: 0, column: 0 }, to: { row: 0, column: 0 } });
  const [editing, setEditing] = useState<string>();
  // What was just typed, shown until the new numbers arrive.
  const [pending, setPending] = useState<{ data: GridData; typed: Map<string, string> }>();
  const [message, setMessage] = useState("");
  const frame = useRef<HTMLDivElement>(null);
  const { columns } = data;

  const rows = useMemo(() => {
    const hidden = new Set<number>();
    return data.rows.filter((row) => {
      if (row.parent !== null && (hidden.has(row.parent) || folded.has(row.parent))) hidden.add(row.id);
      return !hidden.has(row.id);
    });
  }, [data.rows, folded]);

  const clamp = (spot: Spot): Spot => ({
    row: Math.max(0, Math.min(rows.length - 1, spot.row)),
    column: Math.max(0, Math.min(columns.length - 1, spot.column)),
  });
  const at = clamp(selection.from);
  const end = clamp(selection.to);
  const top = Math.min(at.row, end.row);
  const bottom = Math.max(at.row, end.row);
  const left = Math.min(at.column, end.column);
  const right = Math.max(at.column, end.column);
  const row = rows[at.row];
  const typed = pending?.data === data ? pending.typed : undefined;

  useEffect(() => {
    frame.current?.querySelector(`#cell-${end.row}-${end.column}`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [end.row, end.column]);

  function select(from: Spot, to: Spot = from) {
    setSelection({ from: clamp(from), to: clamp(to) });
  }

  function send(entries: { row: GridRow; column: number; typed: string }[]) {
    setMessage("");
    if (!entries.length) return;
    setPending({
      data,
      typed: new Map(entries.map((entry) => [`${entry.row.id} ${entry.column}`, entry.typed])),
    });
    onType(
      entries.map((entry) => ({
        account: entry.row.id,
        months: columns[entry.column]!.months,
        typed: entry.typed,
      })),
    ).catch((error: unknown) => {
      setPending(undefined);
      setMessage(explain(error));
    });
  }

  function startEditing(text: string) {
    setMessage("");
    if (!row || row.locked[at.column]) return;
    select(at);
    setEditing(text);
  }

  function finishEditing(text: string, move: [number, number]) {
    setEditing(undefined);
    frame.current?.focus({ preventScroll: true });
    if (row && text.trim() !== plain(row.values[at.column] ?? null, row.format)) {
      send([{ row, column: at.column, typed: text }]);
    }
    select({ row: at.row + move[0], column: at.column + move[1] });
  }

  /** The chosen cells that can be typed in. */
  function openCells() {
    const found = [];
    for (let y = top; y <= bottom; y++) {
      for (let x = left; x <= right; x++) {
        if (rows[y] && !rows[y].locked[x]) found.push({ row: rows[y], column: x });
      }
    }
    return found;
  }

  function onKeyDown(event: KeyboardEvent) {
    if (editing !== undefined || event.target !== frame.current) return;
    const arrow = ARROWS[event.key];
    const command = event.metaKey || event.ctrlKey;
    if (arrow) {
      const start = event.shiftKey ? end : at;
      const far = command ? 10_000 : 1;
      const next = { row: start.row + arrow[0] * far, column: start.column + arrow[1] * far };
      if (event.shiftKey) select(at, next);
      else select(next);
    } else if (event.key === "Tab") {
      const next = at.column + (event.shiftKey ? -1 : 1);
      // At the end of a row, Tab leaves the grid as it would anywhere else.
      if (next < 0 || next >= columns.length) return;
      select({ row: at.row, column: next });
    } else if (event.key === "Home") {
      select({ row: at.row, column: 0 });
    } else if (event.key === "End") {
      select({ row: at.row, column: columns.length - 1 });
    } else if (event.key === "Enter" || event.key === "F2") {
      if (row) startEditing(plain(row.values[at.column] ?? null, row.format));
    } else if (event.key === "Delete" || event.key === "Backspace") {
      send(openCells().map((found) => ({ ...found, typed: "" })));
    } else if (event.key.length === 1 && !command && !event.altKey) {
      startEditing(event.key === " " ? "" : event.key);
    } else {
      return;
    }
    event.preventDefault();
  }

  function onCopy(event: ClipboardEvent) {
    if (editing !== undefined) return;
    const lines = rows
      .slice(top, bottom + 1)
      .map((line) => line.values.slice(left, right + 1).map((value) => plain(value, line.format)).join("\t"));
    event.clipboardData.setData("text/plain", lines.join("\n"));
    event.preventDefault();
  }

  function onPaste(event: ClipboardEvent) {
    if (editing !== undefined) return;
    event.preventDefault();
    const lines = event.clipboardData.getData("text/plain").replace(/\r?\n$/, "").split(/\r?\n/);
    const block = lines.map((line) => line.split("\t"));
    const single = block.length === 1 && block[0]!.length === 1;
    if (single) return send(openCells().map((found) => ({ ...found, typed: block[0]![0]! })));

    const entries: { row: GridRow; column: number; typed: string }[] = [];
    let skipped = 0;
    block.forEach((line, y) =>
      line.forEach((text, x) => {
        const target = rows[top + y];
        const column = left + x;
        if (!text.trim()) return;
        if (!target || column >= columns.length || target.locked[column]) skipped++;
        // Excel shows zero as a dash in some formats.
        else entries.push({ row: target, column, typed: /^[-–\s$]+$/.test(text) ? "0" : text });
      }),
    );
    if (entries.length > MOST_CELLS) {
      return setMessage(`That's more than ${MOST_CELLS.toLocaleString()} cells. Paste it in smaller parts.`);
    }
    send(entries);
    select({ row: top, column: left }, { row: top + block.length - 1, column: left + block[0]!.length - 1 });
    if (skipped) setMessage(`Skipped ${skipped} pasted ${skipped === 1 ? "value" : "values"}, because those cells can't be typed in.`);
  }

  function spotOf(event: PointerEvent): Spot | undefined {
    const place = (event.target as Element).closest<HTMLElement>("td[data-column]")?.dataset;
    return place && { row: Number(place.row), column: Number(place.column) };
  }

  function onPointerDown(event: PointerEvent) {
    const spot = spotOf(event);
    if (!spot || editing !== undefined || event.button !== 0) return;
    setMessage("");
    if (event.shiftKey) return select(at, spot);
    // A finger has no keyboard to start typing with, so a second tap opens the cell.
    if (event.pointerType === "touch" && spot.row === at.row && spot.column === at.column && row) {
      event.preventDefault();
      return startEditing(plain(row.values[at.column] ?? null, row.format));
    }
    select(spot);
  }

  function onPointerOver(event: PointerEvent) {
    const spot = spotOf(event);
    if (spot && event.buttons === 1 && event.pointerType === "mouse" && editing === undefined) select(at, spot);
  }

  function toggle(id: number) {
    setFolded((before) => {
      const after = new Set(before);
      if (!after.delete(id)) after.add(id);
      return after;
    });
  }

  return (
    <section className="sheet">
      <div className="cell-bar" aria-live="polite">
        {row && <CellBar row={row} column={columns[at.column]!} index={at.column} model={model} scenario={scenario} />}
      </div>
      <p className="error" role="alert">
        {message}
      </p>
      <div
        ref={frame}
        className="sheet-frame"
        role="grid"
        aria-label="Plan"
        aria-rowcount={rows.length + 1}
        aria-activedescendant={`cell-${at.row}-${at.column}`}
        aria-multiselectable="true"
        tabIndex={0}
        onKeyDown={onKeyDown}
        onCopy={onCopy}
        onPaste={onPaste}
        onPointerDown={onPointerDown}
        onPointerOver={onPointerOver}
        onDoubleClick={(event) => {
          if ((event.target as Element).closest("td[data-column]") && row) {
            startEditing(plain(row.values[at.column] ?? null, row.format));
          }
        }}
      >
        <table role="presentation">
          <thead role="rowgroup">
            <tr role="row">
              <th role="columnheader">Account</th>
              {columns.map((column) => (
                <th key={column.label} role="columnheader" className={column.months.length === 12 ? "whole" : undefined}>
                  {column.closed && <Lock size={12} role="img" aria-label="Closed" />}
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody role="rowgroup">
            {rows.map((line, y) => {
              const inside = y >= top && y <= bottom;
              return (
                <Line
                  key={line.id}
                  row={line}
                  index={y}
                  folded={folded.has(line.id)}
                  left={inside ? left : -1}
                  right={inside ? right : -1}
                  active={y === at.row ? at.column : -1}
                  editing={y === at.row ? editing : undefined}
                  typed={typed}
                  onToggle={toggle}
                  onFinish={y === at.row ? finishEditing : undefined}
                  onCancel={() => {
                    setEditing(undefined);
                    frame.current?.focus({ preventScroll: true });
                  }}
                />
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="hint">
        Type a number on any shaded cell, even a total: it's shared out over the lines and months below it.
        You can also type +10%, 1.5k or 2m, and paste from Excel.
      </p>
    </section>
  );
}

interface LineProps {
  row: GridRow;
  index: number;
  folded: boolean;
  left: number;
  right: number;
  active: number;
  editing: string | undefined;
  typed: Map<string, string> | undefined;
  onToggle: (id: number) => void;
  onFinish: ((text: string, move: [number, number]) => void) | undefined;
  onCancel: () => void;
}

function LineName({ row }: { row: GridRow }) {
  return (
    <>
      {row.subtracts && (
        <i className="minus" title="Subtracts from the total above">
          −
        </i>
      )}
      {row.name}
    </>
  );
}

const Line = memo(
  function Line({ row, index, folded, left, right, active, editing, typed, onToggle, onFinish, onCancel }: LineProps) {
    return (
      <tr role="row" className={row.is_total ? `total depth-${Math.min(row.depth, 3)}` : undefined}>
        <th role="rowheader" title={row.name} style={{ paddingLeft: `calc(8px + ${row.depth} * var(--indent))` }}>
          {row.is_total ? (
            <button type="button" tabIndex={-1} aria-expanded={!folded} onClick={() => onToggle(row.id)}>
              {folded ? <ChevronRight size={16} aria-hidden /> : <ChevronDown size={16} aria-hidden />}
              <LineName row={row} />
            </button>
          ) : (
            <span>
              <LineName row={row} />
            </span>
          )}
        </th>
        {row.values.map((value, column) => {
          const waiting = typed?.get(`${row.id} ${column}`);
          const names = [
            !row.locked[column] && "open",
            row.changed[column] && "changed",
            column === row.values.length - 1 && "whole",
            column >= left && column <= right && "chosen",
            column === active && "active",
            waiting !== undefined && "waiting",
          ];
          return (
            <td
              key={column}
              id={`cell-${index}-${column}`}
              role="gridcell"
              aria-selected={column >= left && column <= right}
              aria-readonly={Boolean(row.locked[column])}
              data-row={index}
              data-column={column}
              className={names.filter(Boolean).join(" ") || undefined}
            >
              {column === active && editing !== undefined && onFinish ? (
                <CellInput start={editing} label={row.name} onFinish={onFinish} onCancel={onCancel} />
              ) : (
                waiting || cell(value, row.format)
              )}
            </td>
          );
        })}
      </tr>
    );
  },
  // The handlers of the active row change with the selection, and other rows don't use them.
  (before, after) =>
    before.active < 0 &&
    after.active < 0 &&
    before.row === after.row &&
    before.index === after.index &&
    before.folded === after.folded &&
    before.left === after.left &&
    before.right === after.right &&
    before.typed === after.typed,
);

function CellInput({
  start,
  label,
  onFinish,
  onCancel,
}: {
  start: string;
  label: string;
  onFinish: (text: string, move: [number, number]) => void;
  onCancel: () => void;
}) {
  // Enter, Tab and Escape remove the input, which can also blur it.
  const done = useRef(false);
  function finish(text: string, move: [number, number]) {
    if (done.current) return;
    done.current = true;
    onFinish(text, move);
  }
  return (
    <input
      autoFocus
      aria-label={label}
      inputMode="text"
      autoComplete="off"
      defaultValue={start}
      onBlur={(event) => finish(event.target.value, [0, 0])}
      onKeyDown={(event) => {
        const text = event.currentTarget.value;
        if (event.key === "Enter") finish(text, [event.shiftKey ? -1 : 1, 0]);
        else if (event.key === "Tab") finish(text, [0, event.shiftKey ? -1 : 1]);
        else if (event.key === "Escape") {
          done.current = true;
          onCancel();
        } else return;
        event.preventDefault();
        event.stopPropagation();
      }}
    />
  );
}

interface CellBarProps {
  row: GridRow;
  column: GridColumn;
  index: number;
  model: Model;
  scenario: boolean;
}

/** The chosen cell, its exact number and where that comes from. */
function CellBar({ row, column, index, model, scenario }: CellBarProps) {
  const account = model.accounts.find((known) => known.id === row.id);
  if (!account) return null;
  const isTotal = account.is_total || column.months.length > 1;
  const list = [account.is_total && "lines", column.months.length > 1 && "months"].filter(Boolean).join(" and ");
  const locked = row.locked[index];

  let source;
  if (locked === "closed") source = "Closed month, showing the actual number";
  else if (locked === "rule") source = `= ${account.month_rule || account.total_rule}`;
  else if (locked === "carried") source = "Carried over from the month before. Type the opening amount in January";
  else if (locked === "mixed") source = "Adds and subtracts the lines below it, so change those instead";
  else if (account.carries_from !== null) source = "Typed in. Every later month carries over";
  else if (account.total_rule && isTotal) source = "A rate. Typing here sets it everywhere below";
  else if (isTotal) source = `Adds up its ${list}. Typing here shares the number out over them`;
  else if (row.changed[index] && scenario) source = "Changed in this scenario. Delete brings the original back";
  else source = "Typed in";

  return (
    <>
      <strong>
        {account.name}, {column.label}
      </strong>
      <output>{exact(row.values[index] ?? null, row.format)}</output>
      <span>{source}</span>
    </>
  );
}
