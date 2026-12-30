import { useState, type ReactNode } from "react";
import { exact, isNumber, label, short, time } from "./format";
import { barShape, fit, isDrawable, plotOf, ticksOf, useColors, widthOf, type Plot } from "./plot";
import { useSize } from "./model";
import type { Answer, Visual, Wire } from "./types";

/** What is picked in a chart: a place along it, a color, or both. */
export interface Pick {
  place?: Wire;
  head?: Wire;
}

interface Props {
  visual: Visual;
  answer: Answer;
  pick: Pick | null;
  onPick: (pick: Pick) => void;
  /** Goes into a place, to see what it is made of. */
  onDown?: (place: Wire) => void;
}

const TICK = 12;

function isPicked(pick: Pick | null, place?: Wire, head?: Wire): boolean {
  if (!pick) return true;
  return (pick.place === undefined || pick.place === place) && (pick.head === undefined || head === undefined || pick.head === head);
}

/** Columns, bars, lines and areas, with a legend, an axis that starts at zero for bars, and every number on hover. */
export function Chart(props: Props) {
  const { visual, answer, pick, onPick } = props;
  const { frame, width, height } = useSize<HTMLDivElement>();
  const plot = plotOf(answer);
  const colors = useColors(plot.lines);
  if (!isDrawable(answer)) return <p className="visual-say">A chart needs numbers. Use a table for texts and dates.</p>;
  if (!plot.lines.length || !answer.keys.length) return <p className="visual-say">Nothing to show for these filters.</p>;
  const room = { ...props, plot, colors, width, height };
  const sideways = visual.kind === "bar" || visual.kind === "stacked-bar";
  return (
    <div className="chart-box">
      {plot.lines.length > 1 && visual.options.legend !== false && (
        <ul className="legend">
          {plot.lines.map((line, place) => (
            <li key={place}>
              {line.head !== undefined && !line.isOther ? (
                <button type="button" aria-pressed={pick?.head === line.head && pick?.place === undefined} onClick={() => onPick({ head: line.head })}>
                  <i style={{ background: colors[place] }} />
                  {line.name}
                </button>
              ) : (
                <span>
                  <i style={{ background: colors[place] }} />
                  {line.name}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <div ref={frame} className="chart-room">
        {width > 40 && height > 30 && (sideways ? <Bars {...room} /> : visual.kind === "line" || visual.kind === "area" ? <Lines {...room} /> : <Columns {...room} />)}
      </div>
      {plot.mixed && <p className="hint">These numbers are of different kinds, so one of them may look flat. Two charts show them better.</p>}
    </div>
  );
}

interface Room extends Props {
  plot: Plot;
  colors: string[];
  width: number;
  height: number;
}

function reach(plot: Plot, stacked: boolean): [number, number] {
  let low = 0;
  let high = 0;
  for (const place of plot.labels.keys()) {
    let up = 0;
    let down = 0;
    for (const line of plot.lines) {
      const value = line.values[place] ?? 0;
      if (!stacked) {
        low = Math.min(low, value);
        high = Math.max(high, value);
      } else if (value > 0) up += value;
      else down += value;
    }
    low = Math.min(low, down);
    high = Math.max(high, up);
  }
  return [low, high];
}

function describe(plot: Plot, visual: Visual): string {
  return `${visual.title || plot.lines.map((line) => line.name).join(", ")}${plot.placeName && ` by ${plot.placeName}`}. The table view has every number.`;
}

function Tip({ plot, place, colors, x, y, width, only }: { plot: Plot; place: number; colors: string[]; x: number; y: number; width: number; only?: number }) {
  const right = x > width / 2;
  const total = plot.lines.length > 1 && !plot.mixed && plot.kind !== "percent" ? plot.lines.reduce((sum, line) => sum + (line.values[place] ?? 0), 0) : null;
  const full = plot.placeKind === "date" ? plot.labels[place] : label(plot.places[place] ?? null, plot.placeKind);
  return (
    <div className="tip" style={right ? { right: width - x + 12, top: y } : { left: x + 12, top: y }}>
      {plot.placeName && <strong>{full}</strong>}
      {plot.lines.map((line, at) =>
        line.values[place] === null || line.values[place] === undefined ? null : (
          <span key={at} className={only === at ? "tip-here" : undefined}>
            <i style={{ background: colors[at] }} />
            {line.name}
            <b>{exact(line.values[place]!, line.kind)}</b>
          </span>
        ),
      )}
      {total !== null && plot.lines[0]!.head !== undefined && (
        <span className="tip-total">
          Total <b>{exact(total, plot.kind)}</b>
        </span>
      )}
    </div>
  );
}

/** Labels under the chart, turned or left out when there isn't room for all of them. */
const MONTHS = new Set(["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]);

/** The names of months take three letters when there isn't room for more. */
function narrowed(labels: string[], band: number): string[] {
  return labels.every((text) => MONTHS.has(text)) && labels.some((text) => widthOf(text, TICK) + 8 > band) ? labels.map((text) => text.slice(0, 3)) : labels;
}

function under(labels: string[], band: number, height: number): { turned: boolean; every: number; room: number; most: number } {
  const longest = Math.max(...labels.map((text) => widthOf(text, TICK)), 0);
  if (longest + 8 <= band) return { turned: false, every: 1, room: 24, most: band };
  // Dates and other short labels stay level, and only some of them show.
  if (longest <= 64) return { turned: false, every: Math.ceil((longest + 12) / band), room: 24, most: longest };
  const most = Math.min(longest, Math.max(height * 0.32, 40) / Math.sin(0.61));
  return { turned: true, every: Math.max(1, Math.ceil(16 / band)), room: most * Math.sin(0.61) + 18, most };
}

function Columns({ visual, plot, colors, width, height, pick, onPick, onDown }: Room) {
  const [over, setOver] = useState<{ place: number; line?: number } | null>(null);
  const stacked = visual.kind === "stacked-column";
  const count = plot.labels.length;
  const [low, high] = reach(plot, stacked);
  const showsNumbers = visual.options.labels === true;
  const ticks = ticksOf(low, high, Math.max(2, Math.floor(height / 56)), plot.kind === "whole");
  const left = Math.max(...ticks.map((tick) => widthOf(short(tick, plot.kind), TICK))) + 12;
  const full = Math.max(width, left + count * 9 + 8);
  const band = (full - left - 8) / count;
  const labels = narrowed(plot.labels, band);
  const names = under(labels, band, height);
  const top = showsNumbers ? 20 : 8;
  const bottom = height - (plot.placeName ? names.room : 8);
  const y = (value: number) => bottom - ((value - ticks[0]!) / (ticks.at(-1)! - ticks[0]!)) * (bottom - top);
  const slots = stacked ? 1 : plot.lines.length;
  const wide = Math.max(1.5, Math.min(slots === 1 ? 40 : 24, (band * 0.76 - (slots - 1) * 2) / slots));
  const group = slots * wide + (slots - 1) * 2;

  return (
    <div className="chart-scroll" onPointerLeave={() => setOver(null)}>
      <svg width={full} height={height} role="img" aria-label={describe(plot, visual)}>
        {ticks.map((tick) => (
          <g key={tick}>
            <line className={tick === 0 ? "base" : "grid"} x1={left} x2={full - 8} y1={y(tick)} y2={y(tick)} />
            <text x={left - 8} y={y(tick)} dy="0.32em" textAnchor="end">
              {short(tick, plot.kind)}
            </text>
          </g>
        ))}
        {plot.labels.map((text, place) => {
          const start = left + place * band;
          const here = plot.places[place] ?? null;
          let up = 0;
          let down = 0;
          return (
            <g key={place} onPointerEnter={() => setOver({ place })}>
              <rect className={over?.place === place ? "band band-over" : "band"} x={start} y={top} width={band} height={Math.max(bottom - top, 0)}
                onClick={() => plot.placeName && onPick({ place: here })} onDoubleClick={() => onDown?.(here)} />
              {plot.lines.map((line, at) => {
                const value = line.values[place];
                if (!value) return null;
                const from = stacked ? (value > 0 ? up : down) : 0;
                const to = from + value;
                if (stacked && value > 0) up = to;
                else if (stacked) down = to;
                const last = !stacked || !plot.lines.slice(at + 1).some((other) => (other.values[place] ?? 0) * value > 0);
                const x = start + (band - group) / 2 + (stacked ? 0 : at * (wide + 2));
                const edge = Math.min(y(from), y(to));
                const long = Math.abs(y(to) - y(from));
                // The space between parts of a stack is taken from the part that is further out.
                const gap = stacked && from !== 0 && long > 3 ? 2 : 0;
                const head = line.head;
                return (
                  <g key={at}>
                    <path className="mark" d={barShape(x, edge + (value < 0 ? gap : 0), wide, Math.max(long - gap, 0.5), last ? (value > 0 ? "top" : "bottom") : "")}
                      fill={colors[at]} opacity={isPicked(pick, here, head) ? 1 : 0.3} onPointerEnter={() => setOver({ place, line: at })}
                      onClick={() => plot.placeName ? onPick(head !== undefined && !line.isOther ? { place: here, head } : { place: here }) : head !== undefined && !line.isOther && onPick({ head })}
                      onDoubleClick={() => onDown?.(here)} />
                    {showsNumbers && !stacked && band / slots > 34 && (
                      <text className="on-mark" x={x + wide / 2} y={value > 0 ? edge - 6 : edge + long + 14} textAnchor="middle">
                        {short(value, line.kind)}
                      </text>
                    )}
                  </g>
                );
              })}
              {showsNumbers && stacked && band > 34 && up > 0 && (
                <text className="on-mark" x={start + band / 2} y={y(up) - 6} textAnchor="middle">
                  {short(up + down, plot.kind)}
                </text>
              )}
              {plot.placeName && place % names.every === 0 && (
                <text x={start + band / 2} y={bottom + 16} textAnchor={names.turned ? "end" : "middle"}
                  transform={names.turned ? `rotate(-35 ${start + band / 2} ${bottom + 14})` : undefined}>
                  {fit(labels[place] ?? text, names.most)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {over && <Tip plot={plot} place={over.place} only={over.line} colors={colors} x={left + (over.place + 0.5) * band} y={8} width={full} />}
    </div>
  );
}

function Bars({ visual, plot, colors, width, height, pick, onPick, onDown }: Room) {
  const [over, setOver] = useState<{ place: number; line?: number } | null>(null);
  const stacked = visual.kind === "stacked-bar";
  const count = plot.labels.length;
  const slots = stacked ? 1 : plot.lines.length;
  const full = Math.max(height, count * Math.max(26, slots * 13 + 12) + (slots > 1 || stacked ? 26 : 4));
  const showsNumbers = visual.options.labels !== false && (slots === 1 || visual.options.labels === true);
  const hasAxis = !showsNumbers || slots > 1;
  const [low, high] = reach(plot, stacked);
  const longest = Math.max(...plot.labels.map((text) => widthOf(text, 13)));
  const left = plot.placeName ? Math.min(longest + 14, width * 0.4) : 8;
  const ends = plot.labels.map((_, place) => (stacked ? plot.lines.reduce((sum, line) => sum + (line.values[place] ?? 0), 0) : (plot.lines[0]!.values[place] ?? 0)));
  const side = showsNumbers ? Math.max(...ends.map((value) => widthOf(short(value, plot.kind), 12))) + 12 : 14;
  const ticks = hasAxis ? ticksOf(low, high, Math.max(2, Math.floor(width / 110)), plot.kind === "whole") : [low, high === low ? 1 : high];
  const start = left + (low < 0 && showsNumbers ? side : 0);
  const x = (value: number) => start + ((value - ticks[0]!) / (ticks.at(-1)! - ticks[0]!)) * Math.max(width - start - side, 10);
  const bottom = full - (hasAxis ? 24 : 4);
  const band = bottom / count;
  const wide = Math.max(2, Math.min(24, (band * 0.72 - (slots - 1) * 2) / slots));
  const group = slots * wide + (slots - 1) * 2;

  return (
    <div className="chart-scroll" onPointerLeave={() => setOver(null)}>
      <svg width={width} height={full} role="img" aria-label={describe(plot, visual)}>
        {hasAxis && ticks.map((tick) => (
          <g key={tick}>
            <line className="grid" x1={x(tick)} x2={x(tick)} y1={0} y2={bottom} />
            <text x={x(tick)} y={bottom + 16} textAnchor="middle">
              {short(tick, plot.kind)}
            </text>
          </g>
        ))}
        {plot.labels.map((text, place) => {
          const edge = place * band;
          const here = plot.places[place] ?? null;
          let up = 0;
          let down = 0;
          return (
            <g key={place} onPointerEnter={() => setOver({ place })}>
              <rect className={over?.place === place ? "band band-over" : "band"} x={0} y={edge} width={width} height={band}
                onClick={() => plot.placeName && onPick({ place: here })} onDoubleClick={() => onDown?.(here)} />
              {plot.placeName && (
                <text className="bar-name" x={left - 10} y={edge + band / 2} dy="0.34em" textAnchor="end">
                  {fit(text, left - 14, 13)}
                </text>
              )}
              {plot.lines.map((line, at) => {
                const value = line.values[place];
                if (!value) return null;
                const from = stacked ? (value > 0 ? up : down) : 0;
                const to = from + value;
                if (stacked && value > 0) up = to;
                else if (stacked) down = to;
                const last = !stacked || !plot.lines.slice(at + 1).some((other) => (other.values[place] ?? 0) * value > 0);
                const y = edge + (band - group) / 2 + (stacked ? 0 : at * (wide + 2));
                const long = Math.abs(x(to) - x(from));
                const gap = stacked && from !== 0 && long > 3 ? 2 : 0;
                const head = line.head;
                return (
                  <g key={at}>
                    <path className="mark" d={barShape(Math.min(x(from), x(to)) + (value > 0 ? gap : 0), y, Math.max(long - gap, 0.5), wide, last ? (value > 0 ? "right" : "left") : "")}
                      fill={colors[at]} opacity={isPicked(pick, here, head) ? 1 : 0.3} onPointerEnter={() => setOver({ place, line: at })}
                      onClick={() => plot.placeName ? onPick(head !== undefined && !line.isOther ? { place: here, head } : { place: here }) : head !== undefined && !line.isOther && onPick({ head })}
                      onDoubleClick={() => onDown?.(here)} />
                    {showsNumbers && !stacked && (
                      <text className="on-mark" x={value > 0 ? x(to) + 6 : x(to) - 6} y={y + wide / 2} dy="0.34em" textAnchor={value > 0 ? "start" : "end"}>
                        {short(value, line.kind)}
                      </text>
                    )}
                  </g>
                );
              })}
              {showsNumbers && stacked && (
                <text className="on-mark" x={x(up) + 6} y={edge + band / 2} dy="0.34em">
                  {short(up + down, plot.kind)}
                </text>
              )}
            </g>
          );
        })}
        <line className="base" x1={x(0)} x2={x(0)} y1={0} y2={bottom} />
      </svg>
      {over && <Tip plot={plot} place={over.place} only={over.line} colors={colors} x={Math.min(x(Math.max(ends[over.place] ?? 0, 0)), width * 0.6)} y={Math.min(over.place * band + band, full - 40)} width={width} />}
    </div>
  );
}

function Lines({ visual, plot, colors, width, height, pick, onPick, onDown }: Room) {
  const [over, setOver] = useState<number | null>(null);
  const count = plot.labels.length;
  const values = plot.lines.flatMap((line) => line.values.filter((value): value is number => value !== null));
  const least = Math.min(...values);
  const greatest = Math.max(...values);
  // A line doesn't need to start at zero when everything happens far above it. An area does.
  const far = visual.kind === "line" && least > 0 && least > greatest * 0.6;
  const ticks = ticksOf(far ? least : Math.min(least, 0), Math.max(greatest, 0), Math.max(2, Math.floor(height / 56)), plot.kind === "whole");
  const left = Math.max(...ticks.map((tick) => widthOf(short(tick, plot.kind), TICK))) + 12;
  const top = 10;
  const bottom = height - 24;
  const y = (value: number) => bottom - ((value - ticks[0]!) / (ticks.at(-1)! - ticks[0]!)) * (bottom - top);
  const times = plot.placeKind === "date" ? plot.places.map(time) : [];
  const known = times.filter((one) => !Number.isNaN(one));
  const byTime = known.length === count && count > 1 && Math.max(...known) > Math.min(...known);
  const start = left + 10;
  const end = width - 16;
  const x = (place: number) =>
    byTime ? start + ((times[place]! - Math.min(...known)) / (Math.max(...known) - Math.min(...known))) * (end - start)
      : count === 1 ? (start + end) / 2
      : start + (place / (count - 1)) * (end - start);
  const labels = narrowed(plot.labels, (end - start) / Math.max(count - 1, 1));
  const longest = Math.max(...labels.map((text) => widthOf(fit(text, 90), TICK)));
  const every = Math.max(1, Math.ceil((longest + 16) / ((end - start) / Math.max(count - 1, 1))));

  function find(event: { clientX: number; currentTarget: Element }) {
    const at = event.clientX - event.currentTarget.getBoundingClientRect().left;
    let nearest = 0;
    for (let place = 1; place < count; place++) if (Math.abs(x(place) - at) < Math.abs(x(nearest) - at)) nearest = place;
    return nearest;
  }

  return (
    <div className="chart-scroll" onPointerLeave={() => setOver(null)}>
      <svg width={width} height={height} role="img" aria-label={describe(plot, visual)} onPointerMove={(event) => setOver(find(event))}
        onClick={(event) => plot.placeName && onPick({ place: plot.places[find(event)] ?? null })} onDoubleClick={(event) => onDown?.(plot.places[find(event)] ?? null)}>
        <rect className="band" x={0} y={0} width={width} height={height} />
        {ticks.map((tick) => (
          <g key={tick}>
            <line className={tick === 0 ? "base" : "grid"} x1={left} x2={width - 8} y1={y(tick)} y2={y(tick)} />
            <text x={left - 8} y={y(tick)} dy="0.32em" textAnchor="end">
              {short(tick, plot.kind)}
            </text>
          </g>
        ))}
        {labels.map((text, place) => place % every === 0 && (
          <text key={place} x={x(place)} y={bottom + 17} textAnchor={count > 1 && place === 0 && longest > 40 ? "start" : count > 1 && place === count - 1 && longest > 24 ? "end" : "middle"}>
            {fit(text, 90)}
          </text>
        ))}
        {over !== null && <line className="cross" x1={x(over)} x2={x(over)} y1={top} y2={bottom} />}
        {pick?.place !== undefined && plot.places.includes(pick.place) && (
          <line className="cross cross-picked" x1={x(plot.places.indexOf(pick.place))} x2={x(plot.places.indexOf(pick.place))} y1={top} y2={bottom} />
        )}
        {plot.lines.map((line, at) => {
          const runs: number[][] = [];
          let open = false;
          line.values.forEach((value, place) => {
            if (value === null) open = false;
            else if (open) runs.at(-1)!.push(place);
            else {
              runs.push([place]);
              open = true;
            }
          });
          const faint = pick?.head !== undefined && pick.head !== line.head;
          const last = runs.at(-1)?.at(-1);
          return (
            <g key={at} opacity={faint ? 0.25 : 1}>
              {runs.map((run) => {
                const path = run.map((place, step) => `${step ? "L" : "M"}${x(place)},${y(line.values[place]!)}`).join("");
                const floor = y(Math.max(ticks[0]!, Math.min(0, ticks.at(-1)!)));
                return (
                  <g key={run[0]}>
                    {visual.kind === "area" && run.length > 1 && <path d={`${path}L${x(run.at(-1)!)},${floor}L${x(run[0]!)},${floor}z`} fill={colors[at]} opacity={0.12} />}
                    <path className="line" d={path} stroke={colors[at]} />
                    {run.length === 1 && <circle className="dot" cx={x(run[0]!)} cy={y(line.values[run[0]!]!)} r={4} fill={colors[at]} />}
                  </g>
                );
              })}
              {last !== undefined && <circle className="dot" cx={x(last)} cy={y(line.values[last]!)} r={4} fill={colors[at]} />}
              {over !== null && line.values[over] !== null && line.values[over] !== undefined && (
                <circle className="dot" cx={x(over)} cy={y(line.values[over]!)} r={5} fill={colors[at]} />
              )}
              {visual.options.labels === true && line.values.map((value, place) => value !== null && place % every === 0 && (
                <text key={place} className="on-mark" x={x(place)} y={y(value) - 10} textAnchor="middle">
                  {short(value, line.kind)}
                </text>
              ))}
            </g>
          );
        })}
      </svg>
      {over !== null && <Tip plot={plot} place={over} colors={colors} x={x(over)} y={8} width={width} />}
    </div>
  );
}

/** A dot for each combination of the groups, by two numbers, and as large as a third. */
export function Scatter({ visual, answer, pick, onPick }: Props) {
  const { frame, width, height } = useSize<HTMLDivElement>();
  const [over, setOver] = useState<number | null>(null);
  const [across, upward, size] = answer.values;
  const dots = answer.keys.map((key, place) => ({ key, values: answer.cells[place]![0]! })).filter((dot) => typeof dot.values[0] === "number" && typeof dot.values[1] === "number");
  let chart: ReactNode = null;
  if (!across || !upward || !isNumber(across.kind) || !isNumber(upward.kind)) return <p className="visual-say">A scatter chart needs two numbers.</p>;
  if (!dots.length) return <p className="visual-say">Nothing to show for these filters.</p>;
  if (width > 60 && height > 60) {
    const xs = dots.map((dot) => dot.values[0] as number);
    const ys = dots.map((dot) => dot.values[1] as number);
    const acrossTicks = ticksOf(Math.min(...xs, 0), Math.max(...xs, 0), Math.max(2, Math.floor(width / 110)));
    const upTicks = ticksOf(Math.min(...ys, 0), Math.max(...ys, 0), Math.max(2, Math.floor(height / 60)));
    const left = Math.max(...upTicks.map((tick) => widthOf(short(tick, upward.kind)))) + 12;
    const bottom = height - 42;
    const x = (value: number) => left + 6 + ((value - acrossTicks[0]!) / (acrossTicks.at(-1)! - acrossTicks[0]!)) * (width - left - 26);
    const y = (value: number) => bottom - ((value - upTicks[0]!) / (upTicks.at(-1)! - upTicks[0]!)) * (bottom - 30);
    const largest = Math.max(...dots.map((dot) => Math.abs((dot.values[2] as number) ?? 0)), 1e-9);
    const radius = (dot: (typeof dots)[number]) => (size ? 4 + 16 * Math.sqrt(Math.abs((dot.values[2] as number) ?? 0) / largest) : 5);
    const find = (event: { clientX: number; clientY: number; currentTarget: Element }) => {
      const box = event.currentTarget.getBoundingClientRect();
      const [mx, my] = [event.clientX - box.left, event.clientY - box.top];
      const far = dots.map((dot, place) => ({ place, far: Math.hypot(x(xs[place]!) - mx, y(ys[place]!) - my) - radius(dot) }));
      const nearest = far.reduce((best, one) => (one.far < best.far ? one : best));
      return nearest.far < 20 ? nearest.place : null;
    };
    const shown = over === null ? null : dots[over];
    chart = (
      <div className="chart-scroll" onPointerLeave={() => setOver(null)}>
        <svg width={width} height={height} role="img" aria-label={`${visual.title || `${upward.name} by ${across.name}`}. The table view has every number.`}
          onPointerMove={(event) => setOver(find(event))} onClick={(event) => { const place = find(event); if (place !== null) onPick({ place: dots[place]!.key[0] ?? null }); }}>
          <rect className="band" width={width} height={height} />
          {acrossTicks.map((tick) => (
            <g key={tick}>
              <line className={tick === 0 ? "base" : "grid"} x1={x(tick)} x2={x(tick)} y1={24} y2={bottom} />
              <text x={x(tick)} y={bottom + 16} textAnchor="middle">{short(tick, across.kind)}</text>
            </g>
          ))}
          {upTicks.map((tick) => (
            <g key={tick}>
              <line className={tick === 0 ? "base" : "grid"} x1={left} x2={width - 12} y1={y(tick)} y2={y(tick)} />
              <text x={left - 8} y={y(tick)} dy="0.32em" textAnchor="end">{short(tick, upward.kind)}</text>
            </g>
          ))}
          <text className="axis-name" x={left} y={12}>↑ {upward.name}</text>
          <text className="axis-name" x={width - 12} y={height - 6} textAnchor="end">{across.name} →</text>
          {dots.map((dot, place) => (
            <circle key={place} className="dot" cx={x(xs[place]!)} cy={y(ys[place]!)} r={radius(dot) + (over === place ? 1.5 : 0)} fill="var(--s0)"
              opacity={isPicked(pick, dot.key[0] ?? null) ? 0.85 : 0.25} />
          ))}
        </svg>
        {shown && (
          <div className="tip" style={x(shown.values[0] as number) > width / 2 ? { right: width - x(shown.values[0] as number) + 14, top: Math.min(y(shown.values[1] as number), height - 90) } : { left: x(shown.values[0] as number) + 14, top: Math.min(y(shown.values[1] as number), height - 90) }}>
            <strong>{shown.key.map((value, place) => label(value, answer.groups[place]!.kind)).join(", ")}</strong>
            {answer.values.map((value, place) => (
              <span key={place}>{value.name}<b>{exact(shown.values[place] ?? null, value.kind)}</b></span>
            ))}
          </div>
        )}
      </div>
    );
  }
  return <div className="chart-box"><div ref={frame} className="chart-room">{chart}</div></div>;
}

/** One bar cut into parts, and a list with every part's name, size and share. */
export function Share({ answer, pick, onPick }: Props) {
  const plot = plotOf(answer);
  const colors = useColors(plot.lines);
  if (!isDrawable(answer)) return <p className="visual-say">A chart needs numbers.</p>;
  if (!plot.lines.length) return <p className="visual-say">Nothing to show for these filters.</p>;
  const parts = plot.lines.map((line, place) => ({ ...line, value: line.values[0] ?? 0, color: colors[place]! }));
  if (parts.some((part) => part.value < 0)) return <p className="visual-say">Some parts are below zero, so they don't make a whole. Use bars.</p>;
  const total = parts.reduce((sum, part) => sum + part.value, 0);
  if (!answer.series) return <p className="visual-say">Add a field for the parts.</p>;
  const sorted = [...parts].sort((a, b) => Number(a.isOther) - Number(b.isOther) || b.value - a.value);
  return (
    <div className="share">
      <div className="share-bar" aria-hidden="true">
        {sorted.map((part, place) => part.value > 0 && (
          <span key={place} style={{ flexGrow: part.value, background: part.color, opacity: isPicked(pick, undefined, part.head) ? 1 : 0.3 }} title={`${part.name}: ${exact(part.value, plot.kind)}`}
            onClick={() => !part.isOther && onPick({ head: part.head })} />
        ))}
      </div>
      <ul>
        {sorted.map((part, place) => (
          <li key={place}>
            <button type="button" disabled={part.isOther} aria-pressed={pick?.head !== undefined && pick.head === part.head} onClick={() => onPick({ head: part.head })}>
              <i style={{ background: part.color }} />
              <span>{part.name}</span>
              <b>{exact(part.value, plot.kind === "money" && total > 1000 ? "dollars" : plot.kind)}</b>
              <em>{total ? exact(part.value / total, "percent") : "–"}</em>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
